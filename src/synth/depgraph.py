#!/usr/bin/env python3
"""depgraph.py — resolve a tile target into bottom-up build order.

Each tile config may declare "REQUIRES": ["producer", ...], meaning the
producer's hardened views must exist before this tile runs (run_tile.py
already fails fast when a listed EXTRA_* view is absent; this script
ensures the producer runs first instead).

Usage: depgraph.py <seed...> — prints the seed expanded so every
dependency precedes its consumer, duplicates removed, seed order
otherwise preserved. Unknown tiles or unknown deps fail with a message.
Cycles fail with the cycle path.

Seed order is the curated build order (see RUN_ORDER.md); the resolver
only guarantees deps-first, never reorders independent tiles.
"""

import json
import sys
from pathlib import Path

ALBERT = Path(__file__).resolve().parents[2]


def load_graph():
    graph = {}
    for cfg_path in sorted((ALBERT / "src" / "synth").glob("*/config.json")):
        try:
            cfg = json.loads(cfg_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        name = cfg.get("DESIGN_NAME")
        if not name:
            continue
        reqs = cfg.get("REQUIRES", [])
        if not isinstance(reqs, list) or not all(isinstance(r, str) for r in reqs):
            print(f"depgraph: bad REQUIRES in {cfg_path}", file=sys.stderr)
            sys.exit(2)
        graph[name] = reqs
    return graph


def expand(graph, seeds):
    order, seen, stack = [], set(), []

    def visit(node):
        if node in seen:
            return
        if node not in graph:
            print(f"depgraph: unknown tile '{node}'", file=sys.stderr)
            sys.exit(2)
        if node in stack:
            print(f"depgraph: cycle: {' -> '.join(stack + [node])}", file=sys.stderr)
            sys.exit(2)
        stack.append(node)
        for dep in graph[node]:
            if dep not in graph:
                print(f"depgraph: '{node}' requires unknown tile '{dep}'", file=sys.stderr)
                sys.exit(2)
            visit(dep)
        stack.pop()
        seen.add(node)
        order.append(node)

    for seed in seeds:
        visit(seed)
    return order


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: depgraph.py <seed...>", file=sys.stderr)
        sys.exit(2)
    print(" ".join(expand(load_graph(), sys.argv[1:])))
