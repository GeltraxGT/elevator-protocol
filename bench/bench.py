#!/usr/bin/env python3
"""Benchmark: every pattern x every policy, >=5 seeds -> bench/results.json.

Refuses (exit 2) if the real core (elevator.core) is missing; never fabricates
numbers. Stdlib only. See SPEC.md section 8 for the measurement rules.
"""
import argparse
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PATTERNS = ("up_peak", "down_peak", "interfloor", "lunch", "sparse", "burst")
POLICIES = ("fifo", "nearest", "scan", "destination", "zoned")
# Per-run metric keys averaged across seeds into each cell.
CELL_METRICS = (
    "mean_wait", "p95_wait", "max_wait", "mean_journey", "p95_journey",
    "stops", "distance", "makespan", "jain_wait", "completed",
)


class CoreMissing(Exception):
    """The real simulation core is not available; refuse, never fabricate."""


def load_core():
    """Import elevator.core and verify the contract API, or raise CoreMissing."""
    try:
        from elevator import core
    except ImportError as exc:
        raise CoreMissing(f"elevator core not available ({exc})") from exc
    for name in ("generate", "simulate", "PATTERNS", "POLICIES"):
        if not hasattr(core, name):
            raise CoreMissing(f"elevator.core is missing required API: {name}")
    return core


def run_benchmark(core, seeds, requests=120, floors=20, cars=3, capacity=8):
    """Run all patterns x policies x seeds; return the results dict.

    `core` is injected so aggregation can be unit-tested with a stub; the CLI
    path always passes the real core from load_core().
    """
    patterns = tuple(core.PATTERNS)
    policies = tuple(core.POLICIES)
    cells = []
    for pattern in patterns:
        # Identical traffic per policy: generate once per (pattern, seed).
        traffic = {seed: core.generate(pattern, seed, requests, floors)
                   for seed in seeds}
        for policy in policies:
            runs = [core.simulate(traffic[seed], policy, floors=floors,
                                  cars=cars, capacity=capacity)
                    for seed in seeds]
            cell = {"pattern": pattern, "policy": policy,
                    "seeds": list(seeds), "runs": len(runs)}
            for key in CELL_METRICS:
                cell[key] = statistics.fmean(float(run[key]) for run in runs)
            # The single worst wait seen in any seed, alongside the mean of
            # per-run maxima in max_wait above: starvation must not average away.
            cell["worst_max_wait"] = max(int(run["max_wait"]) for run in runs)
            cells.append(cell)
    return {
        "generated_by": "bench/bench.py (real elevator core)",
        "config": {
            "seeds": list(seeds), "requests": requests, "floors": floors,
            "cars": cars, "capacity": capacity,
            "patterns": list(patterns), "policies": list(policies),
        },
        "cells": cells,
    }


def parse_seeds(text):
    """'1,2,3,4,5' -> [1,2,3,4,5]; raises ValueError on bad input."""
    seeds = [int(part) for part in text.split(",") if part.strip()]
    if len(seeds) != len(set(seeds)):
        raise ValueError("seeds must be distinct")
    return seeds


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description="Run all patterns x policies over >=5 seeds and write "
                    "bench/results.json. Refuses (exit 2) without the real core.")
    parser.add_argument("--seeds", default="1,2,3,4,5",
                        help="comma-separated seeds, at least 5 (default 1,2,3,4,5)")
    parser.add_argument("--requests", type=int, default=120)
    parser.add_argument("--floors", type=int, default=20)
    parser.add_argument("--cars", type=int, default=3)
    parser.add_argument("--capacity", type=int, default=8)
    parser.add_argument("--out", default=str(ROOT / "bench" / "results.json"),
                        help="output path (default bench/results.json)")
    args = parser.parse_args(argv)

    try:
        seeds = parse_seeds(args.seeds)
    except ValueError as exc:
        print(f"error: bad --seeds: {exc}", file=sys.stderr)
        return 2
    if len(seeds) < 5:
        print("error: at least 5 seeds are required (SPEC.md section 8); "
              f"got {len(seeds)}", file=sys.stderr)
        return 2
    if args.requests <= 0 or args.floors < 2 or args.cars <= 0 or args.capacity <= 0:
        print("error: --requests/--cars/--capacity must be > 0 and --floors >= 2",
              file=sys.stderr)
        return 2

    try:
        core = load_core()
    except CoreMissing as exc:
        print(f"refusing to benchmark: {exc}. "
              "No results written; numbers are never fabricated.",
              file=sys.stderr)
        return 2

    try:
        results = run_benchmark(core, seeds, requests=args.requests,
                                floors=args.floors, cars=args.cars,
                                capacity=args.capacity)
    except Exception as exc:  # core raised mid-run: runtime error, no partial file
        print(f"error: benchmark failed: {exc}", file=sys.stderr)
        return 1

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"wrote {out} ({len(results['cells'])} cells: "
          f"{len(results['config']['patterns'])} patterns x "
          f"{len(results['config']['policies'])} policies x {len(seeds)} seeds)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
