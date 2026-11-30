#!/usr/bin/env bash
# check_synth_nomem.sh — STATIC gate, milliseconds, zero elaboration.
# Doctrine: no $readmemh may reach synthesis. For each tile config's
# VERILOG_FILES, preprocess with -D__librelane__ (exactly what synth sees;
# sim-only `else` branches vanish) and fail on any surviving `$readmemh`,
# unless the file carries the `(* blackbox *)` guard (dynamic SRAM/macro
# track — boxes, never synth logic).
# This NEVER elaborates or runs a yosys pass: the memory pass itself is the
# OOM, so the gate is textual by design.
# Usage: bash src/scripts/check_synth_nomem.sh [config...]
# Default: all src/synth/*/config.json.
set -u
CFGS=("$@")
[ $# -eq 0 ] && CFGS=(src/synth/*/config.json)
RE_OSS="${RE_OSS:-$HOME/github/rocketEDA/rocket-engine/.tools/oss-cad-suite/bin}"
IV="$RE_OSS/iverilog"
[ -x "$IV" ] || IV="iverilog"
FAIL=0
for cfg in "${CFGS[@]}"; do
  [ -f "$cfg" ] || continue
  while IFS= read -r f; do
    [ -f "$f" ] || { echo "NOMEM FAIL: $cfg lists missing file $f"; FAIL=1; continue; }
    # strip // comments (none appear inside string literals in this repo);
    # iverilog -E needs a real file (it cannot read stdin), so use a temp copy
    pp="$(mktemp /tmp/synth_nomem_XXXX.v)"
    sed 's://.*::' "$f" > "$pp"
    # NOTE: iverilog -E writes nothing to stdout; the preprocessed text
    # goes to -o. (An earlier revision piped stdout and passed vacuously.)
    "$IV" -E -D__librelane__ -o "$pp.out" "$pp" 2>"$pp.err" || true
    hit="$(grep -c '\$readmemh' "$pp.out" 2>/dev/null || true)"
    if [ "$hit" -gt 0 ]; then
      if grep -q '__librelane__' "$f" && grep -q '(\* blackbox \*)' "$f"; then
        echo "NOMEM OK (boxed): $f"
      else
        echo "NOMEM FAIL: $f exposes \$readmemh to synth with no blackbox guard"
        FAIL=1
      fi
    fi
    rm -f "$pp" "$pp.err" "$pp.out"
  done < <(python3 -c "import json,sys; print('\n'.join(json.load(open('$cfg')).get('VERILOG_FILES',[])))")
done
[ "$FAIL" -eq 0 ] && echo "NOMEM ALL PASS" || { echo "NOMEM: FAILURES PRESENT"; exit 1; }
