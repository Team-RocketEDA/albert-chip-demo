#!/bin/sh
set -eu
verilator=$(command -v "$1")
python=$2
cd "$3"
mode=$4
shift 4
root=$PWD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/weights/bake"
ln -s "$root/src" "$scratch/src"
for layer in 0 1; do
    for projection in gate up; do
        "$python" weights/bake/pack.py --in "weights/bake/layer${layer}_${projection}_proj_pt.hex" \
            --rows 1536 --cols 576 --wide 32 --out "$scratch/weights/bake/layer${layer}_${projection}_proj_w32.hex"
    done
done
if [ ! -f weights/bake/layer1_input_layernorm_q88.hex ] ||
   [ ! -f weights/bake/layer1_post_attention_layernorm_q88.hex ]; then
    "$python" weights/bake/emit_norms.py --layers 1
fi
"$python" - "$scratch" "$mode" <<'PY'
import json
from pathlib import Path
import sys

scratch = Path(sys.argv[1])
bake = Path("weights/bake").resolve()
for image in bake.glob("*.hex"):
    dest = scratch / "weights/bake" / image.name
    if not dest.exists():
        dest.symlink_to(image)
scales = json.loads((bake / "scales_cal.json").read_text())["layers"]
pairs = {
    "SC_QKV": ("SC_QKVM", "SC_QKVSH"),
    "SC_O": ("SC_OM", "SC_OSH"),
    **{key: (f"{key}_MUL", f"{key}_SH") for key in ("G", "U", "P", "RQ", "RS")},
}
lines = [
    "module tb_l0probe(input wire clk, rst_n, x_valid,",
    "    input wire [4607:0] x_row, output wire [4607:0] x_out, output wire y_valid);",
    "  wire [4607:0] middle;",
    "  wire middle_valid;",
    "  reg load_weights = 1'b1;",
    "  always @(posedge clk) load_weights <= 1'b0;",
]
for layer, src, valid, dest, done in (
    (0, "x_row", "x_valid", "middle", "middle_valid"),
    (1, "middle", "middle_valid", "x_out", "y_valid"),
):
    scale = scales[layer]
    lines.extend((
        f"  layer_etched #(.S(1)) stage{layer} (",
        f"    .load_weights(load_weights), .weight_layer(5'd{layer}),",
        f"    .norm_shift(5'd{scale['YQ_SHIFT']}),",
    ))
    for port, (mul, shift) in pairs.items():
        lines.append(f"    .{port}_mul(16'd{scale[mul]}), .{port}_shift(5'd{scale[shift]}),")
    lines.extend((
        "    .clk(clk), .rst_n(rst_n), .x_ready(),",
        f"    .x_in({src}), .x_valid({valid}), .x_out({dest}), .y_valid({done}));",
    ))
if sys.argv[2] == "loop":
    lines = lines[:2] + [
        "  wire [4607:0] decoder_input, decoder_output;",
        "  wire [4:0] layer_index;",
        "  wire decoder_reset_n, decoder_load, decoder_start, decoder_done;",
        "  decoder_loop #(.LAYERS(2)) loop_control (",
        "    .clk(clk), .rst_n(rst_n), .x_in(x_row), .x_valid(x_valid), .x_ready(),",
        "    .y_out(x_out), .y_valid(y_valid), .layer_index(layer_index),",
        "    .decoder_reset_n(decoder_reset_n), .decoder_load(decoder_load),",
        "    .decoder_start(decoder_start), .decoder_input(decoder_input),",
        "    .decoder_done(decoder_done), .decoder_output(decoder_output));",
        "  layer_etched #(.S(1)) decoder (",
        "    .load_weights(decoder_load), .weight_layer(layer_index),",
    ]
    ports = {"norm_shift": ("YQ_SHIFT", 5)}
    for port, (mul, shift) in pairs.items():
        ports[f"{port}_mul"] = (mul, 16)
        ports[f"{port}_shift"] = (shift, 5)
    for port, (key, width) in ports.items():
        lines.append(f"    .{port}(layer_index == 0 ? {width}'d{scales[0][key]} : {width}'d{scales[1][key]}),")
    lines.extend((
        "    .clk(clk), .rst_n(decoder_reset_n), .x_ready(),",
        "    .x_in(decoder_input), .x_valid(decoder_start),",
        "    .x_out(decoder_output), .y_valid(decoder_done));",
    ))
lines.append("endmodule")
(scratch / "tb_l0probe.sv").write_text("\n".join(lines) + "\n")
(scratch / "runtime_layer.vlt").write_text('`verilator_config\nhier_block -module "layer_etched"\n')
PY

cd src/sim_verilator
MAKEFLAGS="${MAKEFLAGS:-} VM_HIER_VERILATOR=$verilator" \
    "$verilator" --cc --exe --build --hierarchical -j 1 --top-module tb_l0probe \
    +define+RTL_RUNTIME_LAYER --Mdir "$scratch/obj" "$scratch/runtime_layer.vlt" \
    "$scratch/tb_l0probe.sv" "$PWD/tb_l0probe.cpp" "$@"
set -- "$scratch"/obj/Vlayer_etched*/liblayer_etched*.a
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
    echo "Expected exactly one hierarchical decoder archive" >&2
    exit 1
fi

cd "$scratch"
"$scratch/obj/Vtb_l0probe" 1 weights/bake/embed_full_pt.hex "$scratch/output.hex"
"$python" "$root/src/sim_verilator/golden_l0bit.py" --layers 2 1 "$scratch/output.hex"
cp weights/bake/layer0_gate_proj_w32.hex weights/bake/layer1_gate_proj_w32.hex
"$scratch/obj/Vtb_l0probe" 1 weights/bake/embed_full_pt.hex "$scratch/output.hex"
if "$python" "$root/src/sim_verilator/golden_l0bit.py" --layers 2 1 "$scratch/output.hex" >red.log 2>&1; then
    echo "Expected a mismatch with a repeated layer-0 gate bank" >&2
    exit 1
fi
grep '^FAIL: .* lanes differ' red.log
if [ "$mode" = loop ]; then
    echo "DECODER_LOOP PASS: one decoder instance ran both layers and rejected a repeated gate bank"
else
    echo "DECODER_REUSE PASS: one decoder archive, two calibrated instances, repeated weight bank rejected"
fi
