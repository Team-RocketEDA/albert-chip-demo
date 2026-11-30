# AGENTS.md — albert-chip-demo (MobileLLM-125M, 100% digital RTL, sky130A)

Vibe-coded AI chip: MobileLLM-125M mapped 1-to-1 to Verilog, one tile at a
time through LibreLane Classic (`sky130_fd_sc_hd`), stitched in `tiles/`.
`mobilellm_top` is simulation-only — silicon comes from stitched block GDS,
never a flat run (OOM kills on 31GB). `./build.sh` is the one driver.

Map: [README.md](README.md) (test/verify, benchmarks, status, roadmap),
`architecture/` (contracts), `src/synth/RUN_ORDER.md` (tile order),
[tiles/README.md](tiles/README.md) (assembly).

## Rules
- GDS: `./build.sh gds [block|all]`, ONE AT A TIME, resumable
  (`clean [block|all]` wipes `out/<TAG>/` first). Keep outputs at
  `src/synth/<block>/out/<TAG>/design/runs/<TAG>/final/gds/`; commit goldens
  to `tiles/` + `renders/` only.
- `$readmemh` is sim-only, never tapeout. Synth gets metaprogrammed literals
  from `weights/bake/emit_literals.py` (hex → `src/generated/*_lit.v`, same
  addr/dout interface; prove with a row-compare probe, e.g. LIT_EQUIV).
- The synth-memory gate (`src/scripts/check_synth_nomem.sh`) is textual BY
  DESIGN — it greps configs' VERILOG_FILES and never elaborates, because the
  `memory` pass itself is the OOM. Every `$readmemh` in a synth cone must be
  literals or a guarded box.
- Never iverilog/vvp (hook-enforced: `.claude/hookify.never-iverilog.local.md`).
  Sim proof is Verilator benches (`make -C src/sim_verilator ...`); structure
  proof is yosys `read_verilog + hierarchy` only, exactly ONE heavy
  elaboration at a time, never beside another build. Full synth/P&R is the
  user's run. `run_stitch.sh` is iverilog-based — retired for agent use until
  a Verilator stitch equivalent exists.
- Fixed constants are wires, not boxes: the metaprogram emits the numbers at
  the use site ("8'hX over here"), synthesis ties them, the etch drills the
  pads. No mux forest, no ROM module, no liberty stub.
- Dynamic memory ⇒ PDK SRAM macro + a small controller. Registers ⇒ flops.
  Big bank ⇒ SRAM macro. Baked constants ⇒ via-ROM etch at stitch.
- Synth blackboxes only what silicon provides elsewhere (SRAM macros, giant
  addressed arrays if literals ever choke). P&R needs their LEF.
- Literal modules must NOT carry `keep_hierarchy`: the kept box itself counts
  as an unmapped instance at the checker. Flattening preserves hierarchical
  net names, so `keep` on the row bus alone holds the etch pads.
- Literal select shape is decoder + AND-OR (`==`, `&`, `|`), never variable
  part-select (`$shiftx` hangs techmap) or case-over-constants (infers
  `$mem`). After opt the constants sit INLINE on the kept nets
  (`krow_*`/`dout_kept` bit-strings in the JSON) — the etch script sniffs
  those, not tie cells. Proved solo per-module in ~0.1 s, never whole-cone.
- Every memory file carries `(* blackbox *)` under `` `ifdef __librelane__ ``
  (see Lessons). Sim/stitch/netlist/Verilator must never define that macro.
- Clock: `CLOCK_PERIOD` in `config.json` is currently IGNORED (not
  forwarded) — every tile runs the adapter default 10ns. One chip = one
  clock: change it once globally, never per tile.

## Locked architecture (grill — in progress; tie-cell decision Final, rest Draft)
- First run uses synthesis tie cells (`sky130_fd_sc_hd__conb_1`, ~3.75 µm²,
  rail-powered HI/LO) as the constant vehicle. No hand-rolled via taps yet —
  custom via-drill etch is BACKLOG. The `keep` nets stay: they cost little
  and keep the drill map available when the backlog lands.
- Frozen 1-to-1 model copy. Folded engine, counters, muxes, row-selects all
  stay. No unrolling, no controller deletions, no arch churn without a new
  explicit decision. Selection logic is not the enemy; flop/SRAM weights are.
- Literals for every baked table, no exceptions (tiny gamma/trig/exp
  included). Uniform etch story beats per-table gate savings.
- Selection lives with the folder; arrays are flat wires; no controller
  blocks between storage and consumer.
- Weights are never flip-flops or SRAM cells. Etch puts ties at wire ends;
  the interface shape (addr/dout, muxes) is free.
- Every synth blackbox also needs a liberty stub (checker + STA want cell
  identity): generate with `src/synth/gen_rom_lib.py`, pin widths matching
  the synthesized params, and list it in that tile's `blackbox_models`.

## Lessons
- LibreLane `blackbox_models` with `.v` files is NOT a true blackbox: its
  pyosys helper reads them `read_verilog -lib` with only `keep_hierarchy`
  (only `.lib` files get `-setattr blackbox`). Inferred memories inside
  still hit pass 100 `MEMORY_MAP` — 9.4M muxes, OOM, dead run. The
  `(* blackbox *)` guard above is the fix; verify with
  `yosys ... -D__librelane__ ...; hierarchy -top <tile>; proc; write_json`
  (`attributes.blackbox == 1`), then run the `memory` pass — it must finish
  in seconds mapping only tiny regs.

## Blackbox policy (distil into a skill later)
Razor: blackbox what silicon provides elsewhere; synthesize what this tile is.
Constants are not boxes — they are wires (see Rules). The box is for things
with a body elsewhere: PDK SRAM macros, foreign hard IP, and addressed
arrays too big for literals (none proven yet — the guards on the four memory
files are provisional until the literal emitter lands).
Mechanism: `.v` in `blackbox_models` alone blackboxes nothing — the
`(* blackbox *)` attribute under `` `ifdef __librelane__ `` is what makes
it real. The file stays in `VERILOG_FILES`; sim/stitch/netlist/Verilator
never define the macro, so their bodies are untouched. A synth box also needs
a liberty stub (`gen_rom_lib.py`, widths matching the synthesized params).

Blackbox (with case):
- `sram_1r1w.v` / `regfile_dp.v` in layer tiles — dynamic banks; P&R macro
  (LEF) provided, never gates.
- Any foreign/hard IP with no synthesizable body.
- A giant addressed array, if literals ever choke on it (unproven).

Never blackbox (with case):
- Baked constants (`lm_head` weights — literals landed, box path deleted;
  `embed_lut`, RoPE, norms next) — metaprogram them as literal wires; there
  is no module in synth at all.
- The tile's own logic: `mac_array` dots, `seq_fsm`, `fifo_sync`, argmax —
  boxing them tapes out an empty chip.
- Sim/stitch/netlist flows: TBs probe bodies (`$readmemh` is sim-only);
  the JSON render uses its own `-lib` + `keep` mechanism, not this guard.
- Small regs/flops (`xbuf`, `logits`, skid buffers) — they map cleanly;
  boxing them erases the design.
- Smell test: boxing something because synth is slow (not because silicon
  lives elsewhere) means the tile is too big — split it, don't box it.
