#!/usr/bin/env python3
"""emit_literals.py — metaprogram baked weights as Verilog literals (ASIC route).

Reads a hex image (one word per line, first line = lowest address, matching
$readmemh into `reg [WB-1:0] mem[0:N-1]`) and emits a generated drop-in
replacement for a ROM wrapper: same addr/dout interface, content as row
localparams plus one flat localparam, selected by variable part-select
(a mux over constants — no memory, no $readmemh, nothing for MEMORY_MAP).

Sim keeps using $readmemh on the same hex; prove equality with a row-compare
probe. Generated file goes to src/generated/ (gitignored); tile configs list
it in VERILOG_FILES.

Usage (bytes, e.g. lm weights):
  python3 weights/bake/emit_literals.py --hex w.hex --rows 16 --cols 576 \
      --name lm_wrom_lit -o src/generated/lm_wrom_lit.v
Usage (16-bit words, e.g. gamma / rope):
  python3 weights/bake/emit_literals.py --hex g.hex --rows 576 --cols 1 \
      --word-bits 16 --name rmsnorm_gamma_lit -o src/generated/rmsnorm_gamma_lit.v
"""
import argparse


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hex", required=True)
    ap.add_argument("--rows", type=int, required=True)
    ap.add_argument("--cols", type=int, required=True,
                    help="words per dout row")
    ap.add_argument("--word-bits", type=int, default=8)
    ap.add_argument("--index-param", action="store_true",
                    help="OBSOLETE: kept for CLI compat; behaves like --flat-bus")
    ap.add_argument("--flat-bus", action="store_true",
                    help="shared-table variant: ONE instance exposes the whole table "
                    "as a flat bus; read sites take constant slices (no per-site "
                    "instances, no $paramod explosion, selects fold to wires)")
    ap.add_argument("--name", required=True)
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()
    wb = a.word_bits

    with open(a.hex) as f:
        lines = [ln.strip() for ln in f if ln.strip()]
    n = a.rows * a.cols
    if len(lines) != n:
        raise SystemExit(f"hex has {len(lines)} words, want {n} ({a.rows}x{a.cols})")
    words = []
    for ln in lines:
        v = int(ln, 16)
        if v >= (1 << wb):
            raise SystemExit(f"value {ln} exceeds {wb} bits")
        words.append(v)
    # word[i] lives at bits [i*wb +: wb]; row r = words[r*cols:(r+1)*cols],
    # first word of the row at the LOW end (matches mem[addr*cols+w] reads).
    rowh = []
    for r in range(a.rows):
        w = words[r * a.cols:(r + 1) * a.cols]
        rowh.append("".join(f"{v:0{wb // 4}x}" for v in reversed(w)))
    roww = a.cols * wb
    rows_txt = "\n".join(
        f"  localparam [H*WB-1:0] WROW_{r} = {roww}'h{h};"
        for r, h in enumerate(rowh)
    )
    concat = ", ".join(f"WROW_{r}" for r in range(a.rows - 1, -1, -1))

    # Decoder + AND-OR tree. Three yosys traps avoided:
    #  - variable part-select infers a $shiftx barrel shifter that techmap
    #    expands level by level (hang on wide rows);
    #  - case-over-constants infers $memrd/$meminit (ROM inference), which
    #    the memory pass would explode exactly like the arrays did;
    #  - a per-site IDX *parameter* forces one $paramod per distinct value
    #    (4096 copies of the table here: 6 GB, 4 min, timeout). IDX is
    #    therefore a PORT tied to a static index; one shared definition,
    #    constant actuals fold per instance instead.
    # Compares, ANDs and ORs map natively via simplemap. kept krow_* wires
    # hold the constant vectors by name (etch pads); the OR tree stays
    # balanced (depth ~log2(rows)) unlike a deep ternary chain.
    flat = a.flat_bus or a.index_param
    if flat:
        # Shared flat bus: whole table out one kept bus, read sites take
        # constant slices (which fold to wires at elaboration). No select
        # logic at all — no $shiftx, no $mem, no per-site instances.
        port_txt = (
            f")(\n"
            f"  (* keep *) output wire [VROWS*H*WB-1:0] dout\n"
            f");\n"
        )
        sel_txt = (
            f"  assign dout = WPARAM;\n"
        )
        iface_note = (
            f"// Shared-table variant: ONE instance exposes the whole table;\n"
            f"// read sites take constant slices (fold to wires). No select\n"
            f"// logic, no per-site instances, nothing for the checker to flag.\n"
        )
    else:
        selname = "addr"
        aw = max(1, (a.rows - 1).bit_length())
        dec_txt = "\n".join(
            f"  assign selrow[{r}] = ({selname} == {aw}'d{r});" for r in range(a.rows)
        )
        pick_txt = "\n".join(
            f"  wire [H*WB-1:0] pick_{r} = krow_{r} & {{{{H*WB}}{{selrow[{r}]}}}};"
            for r in range(a.rows)
        )
        or_txt = " | ".join(f"pick_{r}" for r in range(a.rows))
        krow_txt = "\n".join(
            f"  (* keep *) wire [H*WB-1:0] krow_{r};\n"
            f"  assign krow_{r} = WROW_{r};"
            for r in range(a.rows)
        )
        port_txt = (
            f")(\n"
            f"  input  wire [((VROWS > 1) ? $clog2(VROWS) : 1)-1:0] {selname},\n"
            f"  (* keep *) output wire [H*WB-1:0] dout\n"
            f");\n"
        )
        sel_txt = (
            f"  wire [{a.rows}-1:0] selrow;\n"
            f"{dec_txt}\n"
            f"{krow_txt}\n"
            f"{pick_txt}\n"
            f"  (* keep *) wire [H*WB-1:0] dout_kept;\n"
            f"  assign dout_kept = {or_txt};\n"
        )
        iface_note = (
            f"// Same addr/dout interface as the ROM wrapper it replaces;\n"
            f"// decoder + AND-OR over constants (no $shiftx, no $mem).\n"
        )

    text = (
        f"// GENERATED by weights/bake/emit_literals.py from {a.hex} — do not edit.\n"
        f"// {a.rows}x{a.cols} {wb}-bit words, row 0 at LOW end.\n"
        f"{iface_note}"
        f"// No memory, no $readmemh. keep on the row bus holds the pads by name\n"
        f"// so the etch script can sniff them from the final netlist; without\n"
        f"// it opt/ABC would dissolve the constants into anonymous gates.\n"
        f"// NO keep_hierarchy: the box must flatten and map to gates, or the\n"
        f"// unmapped-cells checker fails it as a non-liberty instance (the box\n"
        f"// itself counts as unmapped). Flattening keeps hierarchical names\n"
        f"// (u_wrom.dout_kept), so the pads stay findable.\n"
        f"module {a.name} #(\n"
        f"  parameter H = {a.cols},\n"
        f"  parameter VROWS = {a.rows},\n"
        f"  parameter WB = {wb}"
        f"{port_txt}"
        f"{rows_txt}\n"
        f"  localparam [VROWS*H*WB-1:0] WPARAM = {{{concat}}};\n"
        f"{sel_txt}"
        f"{'' if flat else '  assign dout = dout_kept;\n'}"
        f"endmodule\n"
    )
    with open(a.output, "w") as f:
        f.write(text)
    print(f"wrote {a.output} ({n} x {wb}b words as literals)")


if __name__ == "__main__":
    main()
