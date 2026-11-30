#!/bin/sh
set -eu
verilator=$(command -v "$1")
python=$2
cd "$3"
shift 3
root=$PWD
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

for layer in 0 1; do
    for projection in gate up; do
        "$python" weights/bake/pack.py --in "weights/bake/layer${layer}_${projection}_proj_pt.hex" \
            --rows 1536 --cols 576 --wide 32 --out "$scratch/layer${layer}_${projection}.hex"
    done
done
if [ ! -f weights/bake/layer1_input_layernorm_q88.hex ] ||
   [ ! -f weights/bake/layer1_post_attention_layernorm_q88.hex ]; then
    "$python" weights/bake/emit_norms.py --layers 1
fi
"$python" - "$scratch" <<'PY'
from pathlib import Path
import sys

scratch = Path(sys.argv[1])
for layer in (0, 1):
    name = f"layer{layer}_etched.v"
    source = (Path("src/generated") / name).read_text()
    anchor = '    .WD_FILE('
    if source.count(anchor) != 1:
        raise SystemExit(f"{name}: expected one FFN down binding")
    binding = "".join(
        f'    .W{key}_WIDE_FILE("{scratch}/layer{layer}_{projection}.hex"),\n'
        for key, projection in (("G", "gate"), ("U", "up"))
    )
    (scratch / name).write_text(source.replace(anchor, binding + anchor))
PY

cd src/sim_verilator
MAKEFLAGS="${MAKEFLAGS:-} VM_HIER_VERILATOR=$verilator" \
    "$verilator" --cc --exe --build --hierarchical -j 1 --top-module tb_l0probe \
    --Mdir "$scratch/obj" mac_reuse.vlt tb_layer_chain.sv "$PWD/tb_l0probe.cpp" \
    "$scratch/layer0_etched.v" "$scratch/layer1_etched.v" "$@"
set -- "$scratch"/obj/Vmac_array*/libmac_array*.a
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
    echo "Expected exactly one hierarchical MAC archive" >&2
    exit 1
fi
cd "$root"
"$scratch/obj/Vtb_l0probe" 1 weights/bake/embed_full_pt.hex "$scratch/output.hex"
"$python" src/sim_verilator/golden_l0bit.py --layers 2 1 "$scratch/output.hex"

# Reuse layer 0's gate bank for stage 1 and keep the reference fixed.
cp "$scratch/layer0_gate.hex" "$scratch/layer1_gate.hex"
"$scratch/obj/Vtb_l0probe" 1 weights/bake/embed_full_pt.hex "$scratch/output.hex"
if "$python" src/sim_verilator/golden_l0bit.py --layers 2 1 "$scratch/output.hex" >"$scratch/red.log" 2>&1; then
    echo "Expected a mismatch with a repeated layer-0 gate bank" >&2
    exit 1
fi
grep '^FAIL: .* lanes differ' "$scratch/red.log"
echo "LAYER_CHAIN PASS: bit-exact two-layer chain, one MAC archive, repeated bank rejected"
