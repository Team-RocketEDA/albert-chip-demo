#!/usr/bin/env python3
"""Run one albert-chip-demo tile through rocket-engine's LibreLane adapter.

No handrolled chaining: the engine's LibrelaneFlowAdapter stages the
RTL, makes ONE `librelane <config> --run-tag <tag> --pdk sky130A
--overwrite` call, and judges the D11-D27 gates from machine files.

Usage: run_tile.py TILE [TAG]
  TILE      synth dir name under src/synth (e.g. lm_head, mac_array)
  TAG       run variant (default v1_2d); outputs land in out/<TAG>/

Env: RE_ROOT overrides the rocket-engine checkout (default: repo/../rocket-engine).
     PDK_ROOT overrides the ciel PDK root (default: ~/.local/share/pdk).
"""

import datetime
import filecmp
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import threading
from pathlib import Path

TILE = sys.argv[1]
TAG = sys.argv[2] if len(sys.argv) > 2 else "v1_2d"

ALBERT = Path(__file__).resolve().parents[2]
ENGINE = Path(os.environ.get("RE_ROOT", str(ALBERT.parent / "rocket-engine")))
try:
    # PyPI / installed package first (see pyproject.toml).
    from rocket_engine.adapters.digital_flow import LibrelaneFlowAdapter
except ImportError:  # sister checkout without install
    sys.path.insert(0, str(ENGINE / "src"))
    from adapters.digital_flow import LibrelaneFlowAdapter

tile_dir = ALBERT / "src" / "synth" / TILE
cfg = json.loads((tile_dir / "config.json").read_text())
sources = [str(ALBERT / f) for f in cfg["VERILOG_FILES"]]

bins = sorted(
    glob.glob(
        str(
            ENGINE
            / ".tools/librelane-3.0.17/squashfs-root/nix/store/*-python3.13-librelane-3.0.17/bin"
        )
    )
)
if not bins:
    sys.exit("librelane devshell not provisioned under rocket-engine/.tools")

workdir = tile_dir / "out" / TAG
workdir.mkdir(parents=True, exist_ok=True)
_T0 = datetime.datetime.now(datetime.timezone.utc).isoformat()

# Checkpoint (Step 3): skip the flow when outputs already match these
# exact inputs. Hash covers comment-stripped sources + canonical config,
# so comment-only edits never invalidate a green GDS (same normalization
# assumption as check_synth_nomem.sh: no // inside string literals).
# Legacy outputs without input.hash rebuild exactly once, then checkpoint.
def _stripped(p):
    kept = []
    for _ln in Path(p).read_text().splitlines():
        _ln = _ln.split("//", 1)[0]
        if _ln.strip():
            kept.append(_ln.rstrip())
    return "\n".join(kept) + "\n"

_hd = hashlib.sha256()
_hd.update(json.dumps(cfg, sort_keys=True).encode())
for _sf in sorted(sources):
    _hd.update(_stripped(_sf).encode())
INPUT_HASH = _hd.hexdigest()
if any(workdir.rglob("*.gds")) and (workdir / "input.hash").is_file() \
        and (workdir / "input.hash").read_text().strip() == INPUT_HASH:
    print(f"=== GDS {TILE} [{TAG}] DONE — skip (inputs unchanged) ===")
    raise SystemExit(0)

# Forward only the proven waveform-generator set. In particular STA_CORNERS
# (9 corners) and SYNTH_STRATEGY are NOT forwarded: multi-corner STA and
# area-first synthesis multiply runtime versus the default flow.
_FORWARDED_KEYS = (
    "LIB",
    "STD_CELL_LIBRARY",
    "SYNTH_CORNER",
    "DEFAULT_CORNER",
    "DIE_AREA",
    "FP_SIZING",
)
extra = {k: cfg[k] for k in _FORWARDED_KEYS if k in cfg}
# CWD-independent weight paths: every `define MAC "src/...|weights/..."
# in the staged sources gets an absolute-path -D, because LibreLane
# steps run with CWD=step dir (not the repo root). RTL defaults stay
# repo-root-relative for sim/hand flows.
defines = []
seen_macros = set()
for src_file in sources:
    text = Path(src_file).read_text()
    for macro, rel in re.findall(r"`define\s+(\w+)\s+\"((?:src|weights)/[^\"]+)\"", text):
        if macro not in seen_macros:
            seen_macros.add(macro)
            target = ALBERT / rel
            if target.is_file():
                defines.append(f'{macro}="{target}"')
# Compile-flag defines (opt-in per tile, e.g. "DEFINES": ["MAC_BOX"]):
# emitted as -DNAME=1. Used for guards Yosys must see, like boxing a
# shared hardened macro only in consumer runs (never in its own top run).
for _d in cfg.get("DEFINES", []):
    defines.append(f"{_d}=1")
if defines:
    extra["VERILOG_DEFINES"] = defines
# Blackbox interfaces, not elaborated macros: LibreLane's json-header step
# turns these files into -lib blackboxes before hierarchy (the same step
# that hung 70min walking the SRAM). Absolute paths, mirroring sources.
extra["blackbox_models"] = [str(ALBERT / f) for f in cfg.get("blackbox_models", [])]
# Hardened-macro reuse (bottom-up): tile configs name stable producer
# views (e.g. src/synth/mac_array/views/...); these forward verbatim
# into the LibreLane flow config, where EXTRA_LEFS/EXTRA_GDS/EXTRA_LIBS
# are first-class (flow.py + odb/klayout/openroad/magic steps).
# Missing views fail HERE in milliseconds — never after a 3600s burn.
for _key in ("EXTRA_LEFS", "EXTRA_GDS", "EXTRA_LIBS"):
    _paths = [str(ALBERT / f) for f in cfg.get(_key, [])]
    for _p in _paths:
        if not Path(_p).is_file():
            sys.exit(f"MACRO VIEWS MISSING: {TILE} lists {_p} — harden the producer first")
    if _paths:
        extra[_key] = _paths
job = {
    "operation": "run_digital_flow",
    "sources": sources,
    "top": TILE,
    **({"timeout_s": cfg["TIMEOUT_S"]} if "TIMEOUT_S" in cfg else {}),
    "clock_port": cfg.get("CLOCK_PORT", "clk"),
    "clock_period": cfg.get("CLOCK_PERIOD", 25),
    "pdk": cfg.get("PDK", "sky130A"),
    "pdk_root": os.environ.get("PDK_ROOT", os.path.expanduser("~/.local/share/pdk")),
    # Proven waveform-generator recipe: manual PDK root (no ciel
    # download, read-only PDK safe) + explicit SCL.
    "manual_pdk": True,
    "scl": "sky130_fd_sc_hd",
    "tag": TAG,
    "config": extra,
    "tool_dir": bins[0],
    "workdir": str(workdir),
}

adapter = LibrelaneFlowAdapter()
# Fail-loud watchdog (no timeouts, ever): the flow runs until done,
# killed, or STALLED. A stall = no new step output and no log growth.
# Warn after STALL_WARN_S (default 1800s); auto-kill after STALL_KILL_S
# (default 7200s, 0 disables) — a slow-but-advancing run never trips
# either, unlike a wall-clock timeout. Ctrl+C remains the manual kill.
# Kill attribution: the watcher SIGINTs the main thread (already blocked
# in the flow call); the handler tells stall-kill (exit 124) apart from
# a user interrupt (exit 130) via _stall_fire.
def _env_float(name, default):
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default
_STALL_AFTER = _env_float("STALL_WARN_S", 1800.0)
_STALL_KILL = _env_float("STALL_KILL_S", 7200.0)
_stop_watch = threading.Event()
_done = threading.Event()
_stall_fire = threading.Event()
_stall_events = []
_stall_since = [None]
def _activity():
    _rundir = workdir / "design" / "runs" / TAG
    if not _rundir.is_dir():
        return None
    _newest = 0.0
    _cands = list(_rundir.iterdir()) + [_rundir / "flow.log"]
    for _p in _cands:
        try:
            _newest = max(_newest, _p.stat().st_mtime)
        except OSError:
            pass
    return _newest
_last_seen = [None]
def _watch():
    while not _stop_watch.wait(_STALL_AFTER):
        if _done.is_set():
            return
        try:
            _cur = _activity()
        except OSError:
            continue
        if _cur is None:
            continue
        if _last_seen[0] is None:
            _last_seen[0] = _cur
            continue
        _now = datetime.datetime.now(datetime.timezone.utc)
        if _cur > _last_seen[0]:
            _last_seen[0] = _cur
            _stall_since[0] = None
            continue
        if _stall_since[0] is None:
            _stall_since[0] = _now
        _stall_events.append(_now.isoformat())
        _stalled_for = (_now - _stall_since[0]).total_seconds()
        if _STALL_KILL > 0 and _stalled_for >= _STALL_KILL and not _done.is_set():
            _stall_fire.set()
            print(f"STALLED {TILE} [{TAG}]: no flow progress for {_stalled_for:.0f}s — killing the tree", flush=True)
            os.kill(os.getpid(), signal.SIGINT)
            return
        print(f"STALL WARNING {TILE} [{TAG}]: no flow progress for {_stalled_for:.0f}s "
              f"(warn {_STALL_AFTER:.0f}s / kill {_STALL_KILL:.0f}s, 0 disables kill) — run continues; Ctrl+C kills the tree", flush=True)
_watcher = threading.Thread(target=_watch, daemon=True)
_watcher.start()
_stalled = False
_exit = 0
try:
    native = adapter.execute(job)
    _done.set()
except KeyboardInterrupt:
    _done.set()
    if _stall_fire.is_set():
        _stalled = True
        _exit = 124
        print(f"STALLED {TILE} [{TAG}] — tree killed after stall, sequence stops")
    else:
        print(f"INTERRUPTED {TILE} [{TAG}] — flow tree killed, sequence stops")
        raise SystemExit(130)
finally:
    _done.set()
    _stop_watch.set()
parsed = adapter.parse(native)
print(f"exit={native['exit_code']} timed_out={native['timed_out']}")
print(f"run_dir={native['run_dir']}")
print(f"gates total={parsed['total']}")
for v in parsed["violations"]:
    print("VIOL:", v.get("stage"), v.get("code"), str(v.get("message"))[:200])
if _stalled:
    failed = True
    meas = {}
else:
    meas = parsed.get("measurements", {})
    for k in ("gds", "netlist", "drc_total", "lvs_match", "librelane_version"):
        if k in meas:
            print(f"{k}={meas[k]}")
    # Propagate failure: build.sh resume/clean logic keys off our exit code —
    # without this a dead flow still reports DONE and the loop marches on.
    failed = native["exit_code"] != 0 or native["timed_out"]
    _exit = 1 if failed else 0
# Checkpoint + manifest (Steps 3-4). The hash is recorded only on success,
# so a failed run always retries; the manifest records every attempt.
_end = datetime.datetime.now(datetime.timezone.utc).isoformat()
(workdir / "manifest.json").write_text(json.dumps({
    "design": TILE, "tag": TAG,
    "utc_start": _T0, "utc_end": _end,
    "librelane_version": meas.get("librelane_version"),
    "pdk": cfg.get("PDK", "sky130A"),
    "pdk_root": os.environ.get("PDK_ROOT", os.path.expanduser("~/.local/share/pdk")),
    "scl": "sky130_fd_sc_hd",
    "clock_port": cfg.get("CLOCK_PORT", "clk"),
    "clock_period": cfg.get("CLOCK_PERIOD", 25),
    "input_hash": INPUT_HASH,
    "stall_warnings": _stall_events,
    "stalled": _stalled,
    "exit_code": _exit, "timed_out": False if _stalled else native["timed_out"],
    "gds": meas.get("gds"),
}, indent=2) + "\n")
if not failed:
    (workdir / "input.hash").write_text(INPUT_HASH + "\n")
    if TILE == "mac_array":
        # Bottom-up promotion: stable views for consumers (copy-if-different).
        _rd = Path(native["run_dir"])
        _fin = (_rd if _rd.is_absolute() else ALBERT / _rd) / "final"
        _dst = ALBERT / "src" / "synth" / "mac_array" / "views"
        _pairs = [(_fin / "lef" / "mac_array.lef", _dst / "lef" / "mac_array.lef"),
                  (_fin / "gds" / "mac_array.gds", _dst / "gds" / "mac_array.gds")]
        if (_fin / "lib").is_dir():
            for _corner in sorted((_fin / "lib").glob("*")):
                for _lf in sorted(_corner.glob("*.lib")):
                    _pairs.append((_lf, _dst / "timing" / _lf.name))
        for _src, _dd in _pairs:
            if _src.is_file() and not (_dd.is_file() and filecmp.cmp(_src, _dd, shallow=False)):
                shutil.copy2(_src, _dd)
                print(f"views promoted: {_dd.name}")
sys.exit(_exit)
