# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G2: tasks sent to the MEC host from UEs at three cell radii.

Runs configs/experiments/f2-fixed-placement.yaml (every task to one host, an
agent that never reads the observation) on the same seeds at each half side of
the square where the UEs walk (cell_radius_m): the larger the square, the
farther the UEs walk from the gNB and the lower their SINR. The tasks arrive
at a light load, so that an upload measures the radio rather than a queue of
earlier uploads.

    uv run python studies/f2-gate/sweep.py --jobs 4
    uv run python studies/f2-gate/analyze.py

Each point gets its own folder, runs/f2-gate/<point>/, with the usual run
directory inside. It can be stopped and started again: a point whose run ended
ok is not run again. ns-3 is single-threaded: use at most one job per core.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXPERIMENT = REPO / "configs" / "experiments" / "f2-fixed-placement.yaml"
DELTASIM = [sys.executable, "-m", "deltasim"]


@dataclass(frozen=True)
class Point:
    """One run: one seed at one cell radius."""

    seed: int
    radius_m: float

    @property
    def name(self) -> str:
        return f"r{self.radius_m:04g}-s{self.seed}"

    def command(self, out: Path, sim_time_s: float, rate_hz: float, target: str) -> list[str]:
        sets = [
            f"scenario.params.cell_radius_m={self.radius_m:g}",
            f"scenario.params.sim_time_s={sim_time_s:g}",
            f"edge.tasks.0.arrival.rate_hz={rate_hz:g}",
            f"agents.0.params.target={target}",
            f"seeds=[{self.seed}]",
        ]
        command = [*DELTASIM, "run", str(EXPERIMENT)]
        for item in sets:
            command += ["--set", item]
        return [*command, "--output-root", str(out / self.name)]


def finished(point_dir: Path) -> bool:
    for manifest in point_dir.glob("*/*/manifest.json"):
        if json.loads(manifest.read_text()).get("status") == "ok":
            return True
    return False


def run_point(command: list[str], point_dir: Path) -> str:
    shutil.rmtree(point_dir, ignore_errors=True)  # a run that did not end ok
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    last = (done.stdout.strip().splitlines() or ["(no output)"])[-1]
    if done.returncode != 0:
        last += " | " + " ".join(done.stderr.strip().splitlines()[-2:])
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f2-gate")
    parser.add_argument("--jobs", type=int, default=4, help="runs at the same time")
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    parser.add_argument(
        "--radii",
        type=float,
        nargs="+",
        default=[100.0, 200.0, 400.0],
        metavar="M",
        help="cell_radius_m of scenario A (half side of the square; 200 is its default)",
    )
    parser.add_argument(
        "--rate-hz",
        type=float,
        default=0.5,
        metavar="HZ",
        help="Poisson rate of tasks per UE (the example's is 2)",
    )
    parser.add_argument("--target", default="mec", help="host every task is sent to")
    parser.add_argument("--sim-time", type=float, default=10.0, metavar="S")
    parser.add_argument("--dry-run", action="store_true", help="list the points and stop")
    args = parser.parse_args()

    grid = [Point(s, r) for r in args.radii for s in args.seeds]
    todo = [p for p in grid if not finished(args.out / p.name)]
    print(f"{len(grid)} points, {len(grid) - len(todo)} already done, {len(todo)} to run")
    if args.dry_run:
        for p in todo:
            print(p.name)
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    failed = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(
                run_point,
                p.command(args.out, args.sim_time, args.rate_hz, args.target),
                args.out / p.name,
            ): p
            for p in todo
        }
        for n, future in enumerate(as_completed(futures), 1):
            line = future.result()
            failed += not line.endswith(": ok")
            minutes = (time.monotonic() - start) / 60
            print(f"[{n}/{len(todo)} {minutes:5.1f} min] {futures[future].name}: {line}")
            sys.stdout.flush()
    print(f"{failed} failed" if failed else "all points ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
