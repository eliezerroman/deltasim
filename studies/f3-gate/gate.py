# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G3: the four LLM experiments, recorded against the servers and replayed without them.

Runs each of the four experiments of ADR-0003 (decision 9) on seeds 1, 2 and 3,
one run per seed: f3-llm-rapp-split (scenario A, 60 s), f3-b-rapp-cloud,
f3-b-rapp-mec and f3-b-device (scenario B, 120 s). `record` asks the LLM
servers and writes the answers to one cache per experiment; `replay` runs the
same twelve from the cache, with no server reachable (G3.2).

    docker compose -f docker/compose.yaml --profile llm up -d --wait llm-agent llm-shadow
    uv run python studies/f3-gate/gate.py record --jobs 2
    docker compose -f docker/compose.yaml --profile llm down
    uv run python studies/f3-gate/gate.py replay --jobs 3
    uv run python studies/f3-gate/analyze.py

Each run goes through the deltasim service of docker/compose.yaml, which has
ns-3 (set DELTASIM_IMAGE=deltasim:local to use an image built from this
tree), into runs/f3-gate/<mode>/<experiment>-s<seed>/. It can be stopped and
started again: a run that ended ok is not run again. When recording, the
seeds of one experiment run one after the other, since they append to the
same cache; the experiments run side by side, up to --jobs. Record writes
data/cache/llm/<experiment>.jsonl, never a .gz; replay reads the cache the
experiment names (llm.cache), unless --cache-dir is given. A rehearsal keeps
apart from the gate with its own folders:

    uv run python studies/f3-gate/gate.py record --sim-time 20 --seeds 1 \
        --out runs/f3-gate-rehearsal --cache-dir data/cache/f3-gate-rehearsal
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COMPOSE = [
    "docker", "compose", "-f", str(REPO / "docker" / "compose.yaml"),
    "run", "--rm", "-T", "deltasim",
]  # fmt: skip
EXPERIMENTS = {  # name: simulated seconds, None for the file's own (scenario B: 120 s)
    "f3-llm-rapp-split": 60.0,
    "f3-b-rapp-cloud": None,
    "f3-b-rapp-mec": None,
    "f3-b-device": None,
}
SEEDS = (1, 2, 3)
MODES = ("record", "replay")
CACHE_DIR = "data/cache/llm"


@dataclass(frozen=True)
class Run:
    """One experiment on one seed, in one mode."""

    experiment: str
    seed: int
    mode: str

    @property
    def name(self) -> str:
        return f"{self.experiment}-s{self.seed}"

    def command(self, args: argparse.Namespace) -> list[str]:
        """The deltasim run, with paths relative to the repository (/work in the service)."""
        sets = [f"seeds=[{self.seed}]"]
        seconds = args.sim_time if args.sim_time is not None else EXPERIMENTS[self.experiment]
        if seconds is not None:
            sets.append(f"scenario.params.sim_time_s={seconds:g}")
        cache_dir = args.cache_dir or (CACHE_DIR if self.mode == "record" else None)
        if cache_dir is not None:
            sets.append(f"llm.cache={cache_dir}/{self.experiment}.jsonl")
        command = ["deltasim", "run", f"configs/experiments/{self.experiment}.yaml"]
        for item in sets:
            command += ["--set", item]
        out = args.out.resolve().relative_to(REPO) / self.mode / self.name
        command += ["--llm-cache", self.mode, "--output-root", str(out)]
        return command if not args.local else [sys.executable, "-m", "deltasim", *command[1:]]


def finished(run_dir: Path) -> bool:
    for manifest in run_dir.glob("*/*/manifest.json"):  # <experiment>/<run>/
        if json.loads(manifest.read_text()).get("status") == "ok":
            return True
    return False


def execute(command: list[str], run_dir: Path, local: bool) -> str:
    """Run one deltasim run; its last line of output, with the error if it failed."""
    shutil.rmtree(run_dir, ignore_errors=True)  # a run that did not end ok
    run_dir.mkdir(parents=True)
    full = command if local else [*COMPOSE, *command]
    done = subprocess.run(full, cwd=REPO, capture_output=True, text=True, check=False)
    out = [line for line in done.stdout.strip().splitlines() if "Container" not in line]
    last = (out or ["(no output)"])[-1]
    if done.returncode != 0:
        last += " | " + " ".join(done.stderr.strip().splitlines()[-2:])
    return last


def chain(runs: list[Run], args: argparse.Namespace, start: float) -> list[tuple[Run, str]]:
    """The runs of one experiment, one after the other (they share a cache when recording)."""
    lines = []
    for run in runs:
        run_dir = args.out / run.mode / run.name
        line = execute(run.command(args), run_dir, args.local)
        minutes = (time.monotonic() - start) / 60
        print(f"[{minutes:6.1f} min] {run.mode} {run.name}: {line}", flush=True)
        lines.append((run, line))
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f3-gate", help="under runs/")
    parser.add_argument("--jobs", type=int, default=2, help="runs at the same time")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--experiments", nargs="+", default=list(EXPERIMENTS), choices=EXPERIMENTS)
    parser.add_argument(
        "--sim-time", type=float, metavar="S", help="simulated seconds of every run (a rehearsal)"
    )
    parser.add_argument(
        "--cache-dir",
        metavar="DIR",
        help=f"the caches, DIR/<experiment>.jsonl, under data/cache/ (record: {CACHE_DIR} by "
        "default; replay: the experiment's llm.cache)",
    )
    parser.add_argument(
        "--local", action="store_true", help="run deltasim here, not in the container (needs ns-3)"
    )
    parser.add_argument("--dry-run", action="store_true", help="list the runs and stop")
    args = parser.parse_args()
    args.out = args.out.resolve()
    if not args.local and not args.out.is_relative_to(REPO / "runs"):
        parser.error("--out must be under runs/, the folder the container mounts")
    if args.cache_dir and not args.local and not args.cache_dir.startswith("data/cache/"):
        parser.error("--cache-dir must be under data/cache/, the folder the container writes")

    grid = [Run(e, s, args.mode) for e in args.experiments for s in args.seeds]
    todo = [r for r in grid if not finished(args.out / r.mode / r.name)]
    print(f"{len(grid)} runs, {len(grid) - len(todo)} already done, {len(todo)} to run")
    if args.dry_run:
        for run in todo:
            print(" ".join(run.command(args)))
        return 0
    if args.mode == "record":
        (REPO / (args.cache_dir or CACHE_DIR)).mkdir(parents=True, exist_ok=True)
    groups = (
        [[r for r in todo if r.experiment == e] for e in args.experiments]
        if args.mode == "record"
        else [[r] for r in todo]
    )
    start = time.monotonic()
    failed = 0
    os.environ.setdefault("DELTASIM_UID", str(os.getuid()))
    os.environ.setdefault("DELTASIM_GID", str(os.getgid()))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(chain, group, args, start) for group in groups if group]
        for future in as_completed(futures):
            failed += sum(not line.endswith(": ok") for _, line in future.result())
    print(f"{failed} failed" if failed else f"all {len(todo)} runs ok")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
