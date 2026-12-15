# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G1, part 2: the heuristic xApp against fixed splits, as its observations degrade.

Runs, on the same seeds (paired):

- configs/experiments/f1-fixed-split.yaml once per baseline split (by default
  the 50/50 split of the gate and all-LTE, the best fixed split at the default
  load), without degradations: a fixed split never reads the observation;
- configs/experiments/f1-sinr-threshold.yaml without degradations, and once
  per level of each degradation: obs-noise on the NR SINR the xApp reads
  (sigma in dB) and obs-delay (d_obs in ms). Level 0 is the run without
  degradations.

    uv run python studies/f1-gate/sweep.py --jobs 4
    uv run python studies/f1-gate/analyze.py

Each point gets its own folder, runs/f1-gate/<point>/, with the usual run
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
EXPERIMENTS = REPO / "configs" / "experiments"
DELTASIM = [sys.executable, "-m", "deltasim"]


# degradation -> (name in point folders, how a level goes into its params)
DEGRADATIONS = {
    "obs-noise": ("noise", "{{field: nr.sinr_db, sigma: {level}}}"),
    "obs-delay": ("delay", "{{delay_ms: {level}}}"),
}


@dataclass(frozen=True)
class Point:
    """One run: a fixed split (``fraction``) or the xApp (``degradation`` at ``level``)."""

    seed: int
    interval_us: int
    fraction: float | None = None
    degradation: str | None = None  # None with a fraction; "" for the xApp alone
    level: float = 0.0

    @property
    def name(self) -> str:
        if self.degradation is None:
            what = f"fixed-lte{round((self.fraction or 0.0) * 100):03d}"
        elif not self.degradation:
            what = "xapp-clean"
        else:
            what = f"xapp-{DEGRADATIONS[self.degradation][0]}{self.level:g}"
        return f"{what}-int{self.interval_us:04d}-s{self.seed}"

    def command(self, out: Path, sim_time_s: float, xapp: list[str]) -> list[str]:
        sets = [
            f"scenario.params.udp_interval_us={self.interval_us}",
            f"scenario.params.sim_time_s={sim_time_s}",
            f"seeds=[{self.seed}]",
        ]
        if self.degradation is None:
            experiment = "f1-fixed-split.yaml"
            sets.append(f"agents.0.params.lte_fraction={self.fraction}")
        else:
            experiment = "f1-sinr-threshold.yaml"
            if self.degradation:
                params = DEGRADATIONS[self.degradation][1].format(level=self.level)
                sets.append(f"degradations=[{{ref: {self.degradation}, params: {params}}}]")
            sets += [f"agents.0.params.{item}" for item in xapp]
        command = [*DELTASIM, "run", str(EXPERIMENTS / experiment)]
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
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f1-gate")
    parser.add_argument("--jobs", type=int, default=4, help="runs at the same time")
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    parser.add_argument(
        "--noise",
        type=float,
        nargs="*",
        default=[3.0, 6.0, 12.0],
        metavar="DB",
        help="levels of obs-noise on the NR SINR the xApp reads (sigma, dB)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        nargs="*",
        default=[300.0, 1000.0, 3000.0],
        metavar="MS",
        help="levels of obs-delay (d_obs, ms)",
    )
    parser.add_argument(
        "--baselines",
        type=float,
        nargs="+",
        default=[0.5, 1.0],
        metavar="LTE",
        help="fixed LTE shares; the first is the gate's baseline",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=1000,
        metavar="US",
        help="packet interval per UE (load); 1000 is scenario A's default, 61 Mb/s",
    )
    parser.add_argument(
        "--xapp",
        nargs="*",
        default=[],
        metavar="PARAM=VALUE",
        help="xApp parameters, e.g. threshold_db=17 (docs/reference/agents.md)",
    )
    parser.add_argument("--sim-time", type=float, default=10.0, metavar="S")
    parser.add_argument("--dry-run", action="store_true", help="list the points and stop")
    args = parser.parse_args()

    grid = [Point(s, args.interval, fraction=f) for f in args.baselines for s in args.seeds]
    grid += [Point(s, args.interval, degradation="") for s in args.seeds]
    for degradation, levels in (("obs-noise", args.noise), ("obs-delay", args.delay)):
        grid += [
            Point(s, args.interval, degradation=degradation, level=x)
            for x in levels
            if x > 0
            for s in args.seeds
        ]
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
                run_point, p.command(args.out, args.sim_time, args.xapp), args.out / p.name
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
