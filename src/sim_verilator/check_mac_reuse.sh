#!/bin/sh
set -eu

verilator=$(command -v "$1")
cd "$2"
build_dir=$(mktemp -d)
trap 'rm -rf "$build_dir"' EXIT

# Use the same launcher for hierarchical child builds.
MAKEFLAGS="${MAKEFLAGS:-} VM_HIER_VERILATOR=$verilator" \
    "$verilator" --cc --exe --build --hierarchical -j 1 --Mdir "$build_dir" \
    --top-module tb_mac_reuse mac_reuse.vlt tb_mac_reuse.sv \
    "$PWD/tb_mac_reuse.cpp" ../components/mac_array.v

set -- "$build_dir"/Vmac_array*/libmac_array*.a
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
    echo "MAC_REUSE FAIL: expected exactly one compiled MAC library" >&2
    exit 1
fi
echo "MAC_REUSE BUILD: one MAC library"
if "$build_dir/Vtb_mac_reuse" --repeat-bank >"$build_dir/red.log" 2>&1; then
    echo "MAC_REUSE FAIL: repeated bank unexpectedly matched" >&2
    exit 1
fi
grep '^MAC_REUSE mismatch after word .*' "$build_dir/red.log"
"$build_dir/Vtb_mac_reuse"
