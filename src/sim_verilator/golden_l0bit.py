#!/usr/bin/env python3
"""Compare a layer-0 Verilator frame with the one-token fixed-point reference."""
import argparse
import json
import math
from pathlib import Path

H, KV, FF = 576, 192, 1536
BAKE = Path(__file__).resolve().parents[2] / "weights" / "bake"


def signed_hex(path, bits, count):
    words = path.read_text().split()
    if len(words) != count:
        raise ValueError(f"{path}: expected {count} words, got {len(words)}")
    values = [int(word, 16) for word in words]
    if any(not 0 <= value < 2**bits for value in values):
        raise ValueError(f"{path}: expected unsigned {bits}-bit hex words")
    return [value if value < 2**(bits - 1) else value - 2**bits for value in values]


def clip(value, bits=8):
    return min(2**(bits - 1) - 1, max(-2**(bits - 1), value))


def round_shift(value, shift):
    magnitude = (abs(value) + 2**(shift - 1)) >> shift
    return magnitude if value >= 0 else -magnitude


def norm(row, gamma, shift):
    # Q8.8 squared sum with epsilon, normalized mantissa in [0.5, 1).
    lanes = [value * 256 for value in row]
    energy = sum(value * value for value in lanes) + 377
    exponent = energy.bit_length() - 1
    mantissa = (energy << 29) >> exponent
    # Four fixed-point Newton iterations seeded at the bin midpoint.
    midpoint = (33 + 2 * ((mantissa >> 25) & 15)) / 64
    reciprocal = round(2**30 / math.sqrt(midpoint))
    for _ in range(4):
        square = (reciprocal**2 + 2**30) >> 30
        correction = 3 * 2**30 - ((mantissa * square + 2**30) >> 30)
        reciprocal = (reciprocal * correction + 2**30) >> 31
    denominator = (reciprocal + 32768) >> 16
    normalized = []
    for value, gain in zip(lanes, gamma):
        product = value * denominator * 3
        if exponent % 2:
            unit = round_shift(product, 3 + (exponent + 1) // 2)
        else:
            product = round_shift(product * round(math.sqrt(2) * 2**30), 30)
            unit = round_shift(product, 4 + exponent // 2)
        normalized.append(clip(clip(round_shift(clip(unit, 16) * gain, 8), 16) >> shift))
    return normalized


def project(layer, row, tensor, size, multiplier, shift, bits=8):
    width = len(row)
    weights = signed_hex(BAKE / f"layer{layer}_{tensor}_proj_pt.hex", 8, width * size)
    return [
        clip((sum(x * w for x, w in zip(row, weights[i:i + width])) * multiplier) >> shift, bits)
        for i in range(0, len(weights), width)
    ]


def silu(code):
    def endpoint(k):
        return round(k / (1 + math.exp(-k / 4096)))

    base = (code // 64) * 64
    start, end = endpoint(base), endpoint(base + 64)
    return start + ((end - start) * (code - base) + 32) // 64


def reference(row, layer, scale):
    gamma1 = signed_hex(BAKE / f"layer{layer}_input_layernorm_q88.hex", 16, H)
    gamma2 = signed_hex(BAKE / f"layer{layer}_post_attention_layernorm_q88.hex", 16, H)
    row = [clip((value * scale["RS_MUL"]) >> scale["RS_SH"]) for value in row]
    shift = scale["YQ_SHIFT"]
    values = project(layer, norm(row, gamma1, shift), "v", KV, scale["SC_QKVM"], scale["SC_QKVSH"])
    # One causal key has softmax weight 1. Each KV head feeds three query heads.
    attention = [values[head * 64 + lane] for head in (0, 0, 0, 1, 1, 1, 2, 2, 2)
                 for lane in range(64)]
    projected = project(layer, attention, "o", H, scale["SC_OM"], scale["SC_OSH"])
    residual = [clip(x + y) for x, y in zip(row, projected)]
    normalized = norm(residual, gamma2, shift)
    gate = project(layer, normalized, "gate", FF, scale["G_MUL"], scale["G_SH"], 16)
    up = project(layer, normalized, "up", FF, scale["U_MUL"], scale["U_SH"], 16)
    hidden = [clip((silu(g) * u * scale["P_MUL"]) >> scale["P_SH"]) for g, u in zip(gate, up)]
    down = project(layer, hidden, "down", H, scale["RQ_MUL"], scale["RQ_SH"])
    return [clip(x + y) for x, y in zip(residual, down)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("token_id", type=int)
    parser.add_argument("actual", type=Path)
    parser.add_argument("--layers", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    if not 0 <= args.token_id < 32000:
        parser.error("token ID must be in [0, 32000)")
    with (BAKE / "embed_full_pt.hex").open() as table:
        for _ in range(args.token_id * H):
            next(table)
        row = [int(next(table), 16) for _ in range(H)]
    expected = [x if x < 128 else x - 256 for x in row]
    scales = json.loads((BAKE / "scales_cal.json").read_text())["layers"]
    for layer in range(args.layers):
        expected = reference(expected, layer, scales[layer])
    observed = signed_hex(args.actual, 8, H)
    differences = [(i, e, a) for i, (e, a) in enumerate(zip(expected, observed)) if e != a]
    if differences:
        lane, want, got = differences[0]
        parser.exit(1, f"FAIL: {len(differences)}/{H} lanes differ; first lane {lane}: expected {want}, got {got}\n")
    print(f"PASS: token {args.token_id}, all {H} lanes match")


if __name__ == "__main__":
    main()
