# Bottom-up hermetic build plan

Goal: one driver builds the whole chip bottom-up on LibreLane — fast
(via hardened-macro reuse), checkpointed (resume without redo), hermetic
(same inputs, same outputs) — with no our-side timeout killing runs.

Scope: build sequencing + timeout removal + checkpoint/manifest
plumbing. Out of scope: actual P&R runs (user's), PDK-B migration,
custom viaROM/ReRAM macros, talking-tokens work.

## Step 1 — Remove the our-side timeout

Change `LibrelaneFlowAdapter` so no deadline is the default: an unset
`timeout_s` means LibreLane runs until it finishes or the user kills
it. Keep the knob: `run_tile.py` forwards an optional per-tile
`TIMEOUT_S` from the tile config only when present. Verify the
`None` path through `_run`/`proc.wait` before committing (no silent
fallback to 3600, no unhandled exception).

Acceptance: (1) adapter source shows no scheduled kill when
`timeout_s` is unset; (2) a tile config with `TIMEOUT_S` is still
honored; (3) `build.sh flow preflight` output unchanged;
(4) Ctrl+C kills the whole flow process group and stops the
sequence (no orphaned LibreLane);
(5) zero progress past STALL_KILL_S kills the tree with exit 124
and a manifest record (slow-but-advancing runs never trip it).

## Step 2 — One bottom-up sequence in the driver

`./build.sh gds all` runs a fixed order, one tile at a time:
mac_array → views-promotion check → ffn_tile (macro pilot) →
attention_core, inproj_tile, outproj_tile, rmsnorm_stage →
lm_head → embed_top → layer0..29_etched → stitch.
Each step declares producer views; `run_tile.py` asserts them
in milliseconds before launching (already built for EXTRA_*).
A step never starts without its inputs on disk.

Acceptance: (1) single command builds all in dependency order;
(2) deleting a producer view fails the consumer step immediately
with the producer named; (3) order matches RUN_ORDER.

## Step 3 — Checkpoint and resume without redo

Keep `.gds`-presence skip. Add config-hash invalidation: hash
VERILOG_FILES + config.json per tile, store beside outputs, rerun
only on change. Views promotion is idempotent (copy-if-different).
A rerun after `clean <block>` rebuilds exactly that subtree.

Acceptance: (1) second `gds all` with no changes runs zero tiles;
(2) touching one tile's RTL rebuilds only it + nothing upstream;
(3) `clean ffn_tile` + rerun restores its GDS byte-identical
(modulo tool nondeterminism, recorded in manifest).

## Step 4 — Hermeticity manifest per run

Each tile run writes `out/<TAG>/manifest.json`: librelane version,
PDK root + variant, SCL, RUN_TAG, config hash, input file hashes,
UTC start/end. Preflight (`flow preflight`) stays the cheap gate
before any heavy run. PDK stays `manual_pdk` (read-only provisioned
root, no downloads).

Acceptance: (1) every completed tile dir contains a manifest;
(2) two runs with identical manifests are comparable file-by-file;
(3) a PDK change is visible as a manifest diff, not a mystery.

## Step 5 — Static gate as a blocking sequence step

`check_synth_nomem.sh` (all configs) runs before the first heavy
tile and blocks the sequence on FAIL. Already green; wire it in
as step zero of `gds all`, not tribal knowledge.

Acceptance: (1) `gds all` refuses to launch P&R with a NOMEM
FAIL present; (2) the failure names the file, as today.

## Step 6 — Pilot validation (user run)

`ffn_tile` with macro attachment is the first consumer run:
proves boxed MAC + LEF/GDS/LIB placement, STA across the macro
boundary, and the fail-fast view check. Success unlocks rollout
to attention/inproj/outproj/lm_head configs.

Acceptance: (1) ffn GDS produced with macros placed (not flat);
(2) D22 timing judged on real macro delays; (3) rollout list
recorded in RUN_ORDER.

## Step 7 — Rollout to full chip

Flip remaining consumer configs, run layers sequentially,
then `./build.sh stitch`. Update RUN_ORDER + README results
table (single global clock = slowest closed tile).

Acceptance: (1) all 32 block GDS present in `tiles/`;
(2) stitched `mobilellm-125m.gds` produced; (3) README table
shows one clock, measured per-tile close periods, and provenance
manifests.
