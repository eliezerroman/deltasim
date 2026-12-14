# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario A calibration: run fixed LTE/NR splits under several loads.

Runs configs/experiments/f1-fixed-split.yaml once per point of a grid
(UEs x packet interval x LTE fraction x seed), several at a time. It can be
stopped and started again: a point whose run ended ok is not run again.

    uv run python studies/f1-calibration/sweep.py --jobs 4
    uv run python studies/f1-calibration/analyze.py

Each point gets its own folder, runs/f1-calibration/<point>/, with the usual
run directory inside. ns-3 is single-threaded: use at most one job per core.
"""

from __future__ import annotations

import argparse
import itertools
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXPERIMENT = REPO / "configs" / "experiments" / "f1-fixed-split.yaml"
DELTASIM = [sys.executable, "-m", "deltasim"]


def point_id(ues: int, interval_us: int, fraction: float, seed: int) -> str:
    return f"ues{ues:02d}-int{interval_us:04d}-lte{round(fraction * 100):03d}-s{seed}"


def finished(point_dir: Path) -> bool:
    for manifest in point_dir.glob("*/*/manifest.json"):
        if json.loads(manifest.read_text()).get("status") == "ok":
            return True
    return False


def run_point(out: Path, sim_time_s: float, point: tuple[int, int, float, int]) -> str:
    ues, interval_us, fraction, seed = point
    point_dir = out / point_id(*point)
    shutil.rmtree(point_dir, ignore_errors=True)  # a run that did not end ok
    command = [
        *DELTASIM,
        "run",
        str(EXPERIMENT),
        "--set",
        f"scenario.params.ues={ues}",
        "--set",
        f"scenario.params.udp_interval_us={interval_us}",
        "--set",
        f"scenario.params.sim_time_s={sim_time_s}",
        "--set",
        f"agents.0.params.lte_fraction={fraction}",
        "--set",
        f"seeds=[{seed}]",
        "--output-root",
        str(point_dir),
    ]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    last = (done.stdout.strip().splitlines() or ["(no output)"])[-1]
    if done.returncode != 0:
        last += " | " + " ".join(done.stderr.strip().splitlines()[-2:])
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f1-calibration")
    parser.add_argument("--jobs", type=int, default=4, help="runs at the same time")
    parser.add_argument("--ues", type=int, nargs="+", default=[6])
    parser.add_argument(
        "--intervals", type=int, nargs="+", default=[1000, 800, 667, 571, 500], metavar="US"
    )
    parser.add_argument(
        "--fractions", type=float, nargs="+", default=[0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 1.0]
    )
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--sim-time", type=float, default=10.0, metavar="S")
    parser.add_argument("--dry-run", action="store_true", help="list the points and stop")
    args = parser.parse_args()

    grid = list(itertools.product(args.ues, args.intervals, args.fractions, args.seeds))
    todo = [p for p in grid if not finished(args.out / point_id(*p))]
    print(f"{len(grid)} points, {len(grid) - len(todo)} already done, {len(todo)} to run")
    if args.dry_run:
        for p in todo:
            print(point_id(*p))
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    failed = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(run_point, args.out, args.sim_time, p): p for p in todo}
        for n, future in enumerate(as_completed(futures), 1):
            line = future.result()
            failed += not line.endswith(": ok")
            minutes = (time.monotonic() - start) / 60
            print(f"[{n}/{len(todo)} {minutes:5.1f} min] {point_id(*futures[future])}: {line}")
            sys.stdout.flush()
    print(f"{failed} failed" if failed else "all points ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
