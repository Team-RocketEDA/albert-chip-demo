# Via-ROM in LibreLane: Issue Study

*Generated: 2026-11-05 | Confidence: Macro modeling High; Yosys lowering High; PnR/PDN/STA Medium; Via-ROM prior art Low–Medium; SYNTH_READ_BLACKBOX_LIB resolution High*

## Executive Summary

A sky130 via-ROM tile only tapes out as a macro if it survives synthesis as a black box, carries PnR/PDN/STA views, and signs off at LVS/DRC. LibreLane consolidates all macro views in one per-macro `MACROS` dict with an automatic synthesis fallback (`vh` → netlist → `.lib` last resort), replacing OpenLane 1's scattered `EXTRA_*` plus `SYNTH_READ_BLACKBOX_LIB` flag — a transition confirmed via OpenLane2 PR #44 history. The default Yosys memory flow otherwise explodes inferred ROM into decoder/register logic, and black-boxed STA can hide combined-interface failures. Prior via-ROM art (Ankhdjet, OpenROM) shows the mask-program idea is viable but leaves no verified SKY130-hardened, DRC-clean compiler or hard area numbers (all single-source, unverified).

## 1. Declaring a macro: OpenLane 1 vs LibreLane

- Fact: OpenLane 1 declared macros via `EXTRA_LEFS` (LEF abstracts for PnR), `EXTRA_LIBS` (Liberty for timing), and `EXTRA_GDS_FILES` (GDS for tape-out. [OpenLane configuration reference](https://openlane.readthedocs.io/en/latest/reference/configuration.html)
- Fact: OpenLane 1 listed black-boxed Verilog in `VERILOG_FILES_BLACKBOX` (implementation ignored in synthesis and OpenSTA); `/// sta-blackbox` skips a file for STA. [OpenLane configuration reference](https://openlane.readthedocs.io/en/latest/reference/configuration.html)
- Fact: OpenLane 1 `SYNTH_READ_BLACKBOX_LIB=1` read the full untrimmed Liberty file as a synthesis blackbox, not used in tech mapping, preserving gate instances from design RTL. [OpenLane configuration reference](https://openlane.readthedocs.io/en/latest/reference/configuration.html)
- Fact: LibreLane/OpenLane2 consolidate macro data in one `MACROS` dict per macro: `gds`/`lef`/`vh`/`nl`/`pnl`/`spice` lists plus `lib`/`spef`/`sdf` dicts keyed by timing-corner wildcards. [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Fact: Each `MACROS` entry must contain at least one `gds` and one `lef` file or the Macro class throws an error. [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Fact: Synthesis model priority is Verilog header (`.vh`) first, then gate-level netlist (`.nl.v`), then powered netlist (`.pnl.v`), with `.lib` as last resort that may fail synthesis checks. [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Fact: Without `.lib` or `.nl.v`+`.spef` views STA runs black-boxed and can hide boundary violations; `STA_MACRO_PRIORITIZE_NL` selects `.nl.v`+`.spef` (true) vs `.lib` (false). [OpenLane2 Using Macros](https://openlane2.readthedocs.io/en/latest/usage/using_macros.html)
- Fact: `Checker.YosysUnmappedCells` errors on unmapped Yosys instances (metric `design__instance_unmapped__count`), gated by `ERROR_ON_UNMAPPED_CELLS` default True. [LibreLane step config vars](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
- Fact: `ERROR_ON_UNMAPPED_CELLS` supersedes `QUIT_ON_UNMAPPED_CELLS` and `CHECK_UNMAPPED_CELLS`; OpenLane 1 defaulted `QUIT_ON_UNMAPPED_CELLS` to 1 (abort on unmapped cells). [LibreLane step config vars](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
- Fact: `ERROR_ON_SYNTH_CHECKS` (ex `QUIT_ON_SYNTH_CHECKS`) quits on combinational loops or undriven wires; OpenLane 1 also covered latches, port-size mismatch, out-of-range errors. [LibreLane step config vars](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
- Fact: Classic flow placed macros via `MACRO_PLACEMENT_CFG` lines (`instance X Y orientation`); LibreLane keeps it only as compat override in `Odb.ManualMacroPlacement`, skipped if `MACROS` is set. [LibreLane step config vars](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
- Fact: Macro power hookup uses `PDN_MACRO_CONNECTIONS` (ex `FP_PDN_MACRO_HOOKS`) as `<instance_rx> <vdd> <gnd> <vdd_pin> <gnd_pin>`; `FP_MACRO_HORIZONTAL`/`VERTICAL_HALO` cut floorplan rows around macros, default 10um. [LibreLane step config vars](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
- Inference: a via-ROM tile must therefore ship at minimum LEF+GDS plus one synthesis view (`.vh`/`.nl.v` preferred over bare `.lib`) and a placement/power entry, or the flow either rejects it (Macro error) or degrades to black-box STA. This inference follows from the above documented requirements.

## 2. Yosys: keeping ROM a macro instead of logic

- Fact: The default `memory` pass lowers memories to address-decoder plus register logic (a mux/decoder forest), not a macro. [Yosys memory docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/memory.html)
- Fact: `memory_map` translates multi-port memory cells to basic cells (DFFs and address decoders), exploding inferred ROM/RAM into gates. [Yosys memory docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/memory.html)
- Fact: Running `memory -nomap` (e.g. `proc;; memory -nomap`) skips the `memory_map` lowering so `$mem` cells survive as-is. [Yosys memory docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/memory.html)
- Fact: `memory_libmap -lib <file>` maps `$mem_v2` cells to HW primitives per a lib file, adding emulation logic; leftovers fall through to `memory_map`. [Yosys memory docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/memory.html)
- Fact: memlib `init any` forwards init contents as an `INIT` parameter to the mapped cell; `prune_rom` excludes a def from sourceless (no-write-port) ROM sources. [Yosys memlib.md](https://raw.githubusercontent.com/YosysHQ/yosys/main/passes/memory/memlib.md)
- Fact: The `blackbox` attribute marks empty stub modules (same ports, no internals) used only to identify cell I/O ports. [Yosys README mirror](https://git.libre-chip.org/mirrors/yosys/raw/commit/eaac5bfbc7faa7144a85590a94d14094899d197f/README)
- Fact: `keep_hierarchy` on cells/modules stops `flatten` from flattening them, but unlike `blackbox` the logic inside is still visible to optimizers. [Yosys README mirror](https://git.libre-chip.org/mirrors/yosys/raw/commit/eaac5bfbc7faa7144a85590a94d14094899d197f/README)
- Fact: `keep` on cells/wires blocks optimizer removal (e.g. hidden-connection cells like IO pads); on a module it equals keep on all instances. [Yosys README mirror](https://git.libre-chip.org/mirrors/yosys/raw/commit/eaac5bfbc7faa7144a85590a94d14094899d197f/README)
- Fact: `opt` removes unused signals/cells and const-folds; `opt_expr` replaces all-constant-input cells with the driven constant. [Yosys opt docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/opt.html)
- Fact: `opt_dff` turns single-bit FFs with constant data input into constant drivers, killing ROM-output registers tied to constants. [Yosys opt docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/opt.html)
- Fact: Hierarchy-aware passes propagate unused/constant/tied signals across module boundaries, so constants leak into blackbox-bound ROM wrappers. [Yosys opt docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/opt.html)
- Fact: `dfflibmap -liberty` and `abc -liberty` map internal FFs/gates to liberty-described target cells for macro flows. [Yosys cell-lib docs](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/cell_libs.html)
- Inference: for a tile flow the ROM wrapper needs `blackbox` (not merely `keep_hierarchy`/`keep`) plus a flow that avoids `memory_map`/`opt_dff` erasing its interface; otherwise the macro silently becomes gates before LibreLane ever sees it.

## 3. PnR, power, timing, and signoff around the macro

- Fact: OpenROAD `set_dont_touch` stops resizer commands from modifying listed instances/nets; `report_dont_touch` audits them. [OpenROAD Gate Resizer README](https://openroad.readthedocs.io/en/latest/main/src/rsz/README.html)
- Fact: `remove_buffers` (advised before `repair_design`) skips buffers tied to dont-touch/fixed cells and port-to-port feedthroughs. [OpenROAD Gate Resizer README](https://openroad.readthedocs.io/en/latest/main/src/rsz/README.html)
- Fact: Without macro-boundary dont-touch, `repair_design` buffers/sizes nets up to black-box pins and `remove_buffers` can strip wanted buffering. [OpenROAD Gate Resizer README](https://openroad.readthedocs.io/en/latest/main/src/rsz/README.html)
- Fact: LibreLane hooks macros to top PDN by hierarchical (default, loses one top metal layer per depth) or ring (full stack, more area) method. [LibreLane PDN guide](https://librelane.readthedocs.io/en/latest/usage/pdn.html)
- Fact: Macro hookup needs `USE_POWER_PINS`-guarded Verilog power pins plus `PDN_MACRO_CONNECTIONS` and `VERILOG_POWER_DEFINE` set. [LibreLane PDN guide](https://librelane.readthedocs.io/en/latest/usage/pdn.html)
- Fact: A sub-macro must be wide enough for upper-layer straps to intersect its top straps or it stays unpowered; `PDN_SKIPTRIM=false` trims stub straps. [LibreLane PDN guide](https://librelane.readthedocs.io/en/latest/usage/pdn.html)
- Fact: Macro power/ground pins must match stdcell library names since `Odb.SetPowerConnections` fails on hierarchy-kept macros. [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Fact: STA on black-boxed macros hides boundary errors: macro and top pass alone yet the combined interface can fail (e.g. hold). [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Fact (single-source, unverified): OpenLane antenna strategy 3 uses OpenROAD FastRoute avoidance during global routing, iterated via `GLB_RT_MAX_DIODE_INS_ITERS`. [OpenLane Hardening Macros](https://armleo-openlane.readthedocs.io/en/latest/docs/source/hardening_macros.html)
- Fact (single-source, unverified): `GRT_REPAIR_ANTENNAS` enables OpenROAD antenna avoidance (default 1); `GRT_ANT_ITERS`/`MARGIN` and `DIODE_ON_PORTS` tune it. [OpenLane master configuration](https://github.com/The-OpenROAD-Project/OpenLane/blob/master/docs/source/reference/configuration.md)
- Fact (single-source, unverified): Antenna checker is chosen by `USE_ARC_ANTENNA_CHECK` (default OpenROAD ARC; magic checker slower, marginally more accurate). [OpenLane Hardening Macros](https://armleo-openlane.readthedocs.io/en/latest/docs/source/hardening_macros.html)
- Fact (single-source, unverified): `MAGIC_EXT_USE_GDS=0` gives cell/block-level (blackbox) LVS from LEF/DEF; `=1` gives device-level LVS from GDS. [OpenLane Hardening Macros](https://armleo-openlane.readthedocs.io/en/latest/docs/source/hardening_macros.html)
- Inference: antenna/LVS bullets carry version risk because they cite only a personal OpenLane fork and archived OpenLane 1, with no corroborating LibreLane/OpenLane2 body in evidence.

## 4. Via-ROM prior art on SKY130

- Fact (single-source, unverified): Ankhdjet is an open-source compiler lowering HuggingFace ternary checkpoints (BitNet b1.58) to a via-mask program of a fixed compute-in-ROM macro on SKY130. [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
- Fact (single-source, unverified): Ankhdjet claims full open-toolchain signoff (KLayout DRC zero, netgen LVS zero, clean timing) twice with two weight matrices where only the mask differs. [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
- Fact (single-source, unverified): Ankhdjet macro was submitted for fabrication on TinyTapeout/ChipFoundry SKY130 shuttle ttsky26c (2026, silicon expected 2027). [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
- Fact (single-source, unverified): Ankhdjet ships per-layer mask programs as the fab handoff plus an array generator that turns a mask program into hardened GDS. [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
- Fact (single-source, unverified): Ankhdjet digital readout (full-swing bitline sampling into standard cells) replaces the analog sense function at one-eighth the area. [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
- Fact (single-source, unverified): OpenROM (Sage Walker 2023 thesis) added a NAND metal-mask ROM compiler to OpenRAM targeting SkyWater 130nm. [FOSSi ECL80](https://fossi-foundation.org/blog/2024-11-12-ecl80)
- Fact (single-source, unverified): OpenROM content flow takes a single-line file containing a hexadecimal string and generates ROM via OpenRAM unit tests with `TECHS=sky130`. [OpenROM resources](https://github.com/polymerizedsage/OpenROM_resources)
- Fact (single-source, unverified): Sylvain Munaut is writing a new SKY130 ROM compiler because OpenROM macros fail DRC and cannot be manufactured; test vehicle `tt_um_rom_test` taped out on TT08. [FOSSi ECL80](https://fossi-foundation.org/blog/2024-11-12-ecl80)
- Fact (single-source, non-transferable): Conventional via-programmable ROMs are less dense and larger than diffusion-programmable ROMs due to unshared contacts/vias and wasted space between M1 pads. [US8106463](https://patents.google.com/patent/US8106463/en)
- Fact (single-source, non-transferable): Via programming happens late in manufacturing so microcode can be upgraded by modifying only via masks; diffusion ROM must be programmed early. [US8106463](https://patents.google.com/patent/US8106463/en)
- Inference: the patent density/late-mask points do not transfer to sky130 area claims (2005 filing, ARM Physical IP, non-SKY130 process), and no evidence gives a hard mask-ROM-bitcell vs 6T-SRAM or via-ROM vs TIEHI/TIELO-synthesis-ROM area number.

## 5. Resolved gap: SYNTH_READ_BLACKBOX_LIB fate

- Fact: the flag was carried from OpenLane 1 into OpenLane 2, not OpenLane-1-only: an inspected OpenLane2 issue #38 body (mohamedleithy, 2023-04-24) shows a reporter setting both `SYNTH_ELABORATE_ONLY` and `SYNTH_READ_BLACKBOX_LIB` to true, closed as completed via PR #44 on 2023-05-07.
- Fact: the inspected librelane #44 body (ohl-bot import of efabless/openlane2 PR #44 by donn, 2023-05-07) states it updated `SYNTH_READ_BLACKBOX_LIB` to read the full `LIB` variable instead of `LIB_SYNTH`, fixing a crash when reading JSON headers, resolving #38 and #40.
- Fact: the current LibreLane Using Macros doc describes only the automatic per-macro synthesis fallback (vh → nl/gl/pnl → lib as last resort) and its Misc Useful Variables section lists only `PDN_MACRO_CONNECTIONS` and halo vars, with no `SYNTH_READ_BLACKBOX_LIB`. [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
- Inference: in current LibreLane there is no user-facing `SYNTH_READ_BLACKBOX_LIB` (or renamed) flag in step_config_vars; tapeout docs saying set it apply to OpenLane 1 flows only. Residual gap: the exact later commit retiring the flag from `Yosys.Synthesis` was not identified.

## Key Takeaways

1. Highest-risk for a sky130 tile flow: losing the ROM as a macro before STA — if Yosys `memory_map`/`opt_dff` explodes it to gates or the flow falls back to bare-`.lib`/black-box STA, the tile can pass macro-alone and top-alone yet fail the combined boundary (e.g. hold) or abort on unmapped-cell/synth checks. Ship LEF+GDS plus `.vh`/`.nl.v`(+`.spef`) and enforce blackbox preservation.
2. Prefer `.vh` first, then `.nl.v`, then `.pnl.v`; use `.lib` only as last resort and set `STA_MACRO_PRIORITIZE_NL` deliberately. [OpenLane2 Using Macros](https://openlane2.readthedocs.io/en/latest/usage/using_macros.html)
3. Add macro-boundary dont-touch before resizer repair; audit with `report_dont_touch`, since unguarded `repair_design`/`remove_buffers` churns up to black-box pins. [OpenROAD Gate Resizer README](https://openroad.readthedocs.io/en/latest/main/src/rsz/README.html)
4. Close the PDN checklist explicitly: `USE_POWER_PINS` guards + `PDN_MACRO_CONNECTIONS` + `VERILOG_POWER_DEFINE`, pin names matching the stdcell library, strap width/trim checked, hierarchical-vs-ring chosen. [LibreLane PDN guide](https://librelane.readthedocs.io/en/latest/usage/pdn.html) [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
5. Do not reuse OpenROM GDS as a hardened reference (single-source DRC-fail claim; Munaut rewrite + `tt_um_rom_test` vehicle only). [FOSSi ECL80](https://fossi-foundation.org/blog/2024-11-12-ecl80) Treat Ankhdjet mask-program + generator pattern as the closer template but unfabricated until 2027 silicon. [arXiv Ankhdjet](https://arxiv.org/html/2608.26206)
6. Stop setting `SYNTH_READ_BLACKBOX_LIB` on LibreLane; it is an OpenLane-1/early-OpenLane2 flag superseded by the `MACROS` fallback (per inspected PR #44 history and current docs). [LibreLane Using Macros](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)

## Sources

1. OpenLane 1 configuration reference — macro/STA/synth flags. [link](https://openlane.readthedocs.io/en/latest/reference/configuration.html)
2. LibreLane Using Macros — MACROS dict, gds+lef rule, synthesis priority, power-pin match. [link](https://librelane.readthedocs.io/en/latest/usage/using_macros.html)
3. OpenLane2 Using Macros — black-box STA risk, STA_MACRO_PRIORITIZE_NL. [link](https://openlane2.readthedocs.io/en/latest/usage/using_macros.html)
4. LibreLane step config vars — unmapped-cell/synth checks, placement compat, PDN/halo vars. [link](https://librelane.readthedocs.io/en/latest/reference/step_config_vars.html)
5. Yosys memory docs — memory/memory_map/-nomap behavior. [link](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/memory.html)
6. Yosys memlib.md — memory_libmap format, init/prune_rom. [link](https://raw.githubusercontent.com/YosysHQ/yosys/main/passes/memory/memlib.md)
7. Yosys README mirror — blackbox/keep_hierarchy/keep semantics. [link](https://git.libre-chip.org/mirrors/yosys/raw/commit/eaac5bfbc7faa7144a85590a94d14094899d197f/README)
8. Yosys opt docs — opt/opt_expr/opt_dff, hierarchy propagation. [link](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/opt.html)
9. Yosys cell-lib docs — dfflibmap/abc -liberty mapping. [link](https://yosyshq.readthedocs.io/projects/yosys/en/stable/using_yosys/synthesis/cell_libs.html)
10. OpenROAD Gate Resizer README — dont-touch/remove_buffers/repair_design. [link](https://openroad.readthedocs.io/en/latest/main/src/rsz/README.html)
11. LibreLane PDN guide — hierarchical vs ring, power pins, strap width/trim. [link](https://librelane.readthedocs.io/en/latest/usage/pdn.html)
12. OpenLane Hardening Macros fork — antenna strategy 3, ARC vs magic, MAGIC_EXT_USE_GDS. [link](https://armleo-openlane.readthedocs.io/en/latest/docs/source/hardening_macros.html)
13. OpenLane master configuration — GRT antenna vars. [link](https://github.com/The-OpenROAD-Project/OpenLane/blob/master/docs/source/reference/configuration.md)
14. Ankhdjet preprint — CiROM via-mask program, signoff/shuttle/readout claims. [link](https://arxiv.org/html/2608.26206)
15. OpenROM resources repo — hex-string content flow, TECHS=sky130. [link](https://github.com/polymerizedsage/OpenROM_resources)
16. FOSSi ECL80 blog — OpenROM NAND ROM, DRC-fail/Munaut rewrite, TT08 vehicle. [link](https://fossi-foundation.org/blog/2024-11-12-ecl80)
17. US8106463 — via vs diffusion density and late-mask programming. [link](https://patents.google.com/patent/US8106463/en)

## Methodology

- 4 parallel researchers (macro modeling, Yosys lowering, PnR/STA/signoff, prior art) + critic + gap follow-up + synthesis, all on web_search/fetch with bodies opened.
- Source count: 17 external URLs plus inspected GitHub bodies (OpenLane2 issue #38, PR #44 import).
- Sub-questions: macro declaration/synthesis views; Yosys lowering-to-macro preservation; resizer/PDN/STA/antenna/LVS around macros; SKY130 via-ROM prior art and density; SYNTH_READ_BLACKBOX_LIB fate.
- Gaps retained (do not treat as verified): exact Yosys `.vh`/`.nl.v`/`.lib`→submodule mapping; liberty-stub syntax from a fetched source; hierarchy auto-blackbox semantics; RSZ/PDN exact variable syntax; SKY130 hard area numbers (mask-ROM vs 6T SRAM; via-ROM vs TIEHI/TIELO ROM); OpenROM thesis numbers; Monsson blog (TLS-blocked); Ankhdjet independent corroboration; exact commit retiring SYNTH_READ_BLACKBOX_LIB.
