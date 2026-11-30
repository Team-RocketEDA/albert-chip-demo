#!/bin/sh
set -eu
cd "$1"
make_cmd=$2
python=$3
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
for projection in gate up; do
    "$python" weights/bake/pack.py --in "weights/bake/layer0_${projection}_proj_pt.hex" \
        --rows 1536 --cols 576 --wide 32 --out "$scratch/$projection.hex"
done
"$python" - "$scratch" <<'PY'
from pathlib import Path
import sys

scratch = Path(sys.argv[1])
source = Path("src/generated/layer0_etched.v").read_text()
anchor = "    .WD_FILE("
if source.count(anchor) != 1:
    raise SystemExit("Could not locate the generated layer-0 FFN bindings")
source = source.replace(
    anchor,
    f'    .WG_WIDE_FILE("{scratch}/gate.hex"),\n'
    f'    .WU_WIDE_FILE("{scratch}/up.hex"),\n' + anchor,
)
(scratch / "layer0_etched.v").write_text(source)
PY
"$make_cmd" -C src/sim_verilator l0check VL_JOBS=1 \
    "L0_WRAPPER=$scratch/layer0_etched.v" "L0_OBJ=$scratch/obj"
