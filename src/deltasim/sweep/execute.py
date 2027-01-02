# SPDX-License-Identifier: GPL-2.0-or-later
"""Run a sweep: each run in a folder of its own, several at a time, resumed after a crash.

Each run is a ``deltasim run`` process writing to ``<sweep>/<point>/s<seed>/``,
its output in ``log.txt`` there. A run counts as done when its manifest says
``ok`` and its config hash is the one the sweep file now gives it
(:func:`run_state`); any other folder of a run is deleted and the run made
again. A run that ended ok with another config hash means the sweep file (or
an experiment it names) changed since, and stops the sweep before anything
runs: mixing the two in one table would be wrong without a word.

Runs go seed by seed, so a sweep stopped halfway has every point on its
first seeds. ``SIGINT`` and ``SIGTERM`` stop the runs and end the sweep; the
same command resumes it. Inside the container the sweep is process 1, which
the kernel spares from any signal it does not handle, so both are handled
here. The sweep holds a lock on its folder, and so do the runs it started:
if only the sweep is killed, a new sweep on the folder refuses to start
until those runs end, and the ones that end ok count.
"""

from __future__ import annotations

import contextlib
import csv
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import Any, Literal

from deltasim.sweep.spec import PlannedRun, SweepError, count

LOCK = ".lock"
RECORD = "sweep.json"
LOG = "log.txt"
GRACE_S = 10.0
"""How long the runs have to end after SIGTERM before they are killed."""

RunState = Literal["done", "todo", "conflict"]


def default_jobs() -> int:
    """The CPUs this process may run on (a container's limit included)."""
    return len(os.sched_getaffinity(0))


def run_manifest(run_dir: Path) -> tuple[Path, dict[str, Any]] | None:
    """The manifest of the run in ``run_dir`` (``<experiment>/<run>/manifest.json``), or None."""
    manifests = sorted(run_dir.glob("*/*/manifest.json"))
    if not manifests:
        return None
    try:
        return manifests[-1], json.loads(manifests[-1].read_text())
    except (OSError, ValueError):
        return None


def run_state(run_dir: Path, planned: PlannedRun) -> RunState:
    """done: ended ok with this config; conflict: ended ok with another; todo: anything else."""
    found = run_manifest(run_dir)
    if found is None or found[1].get("status") != "ok":
        return "todo"
    return "done" if found[1].get("config_sha256") == planned.config_sha256 else "conflict"


def in_seed_order(planned: Sequence[PlannedRun]) -> list[PlannedRun]:
    """Every point on the first seed, then on the second, and so on."""
    seeds = {seed: i for i, seed in enumerate(dict.fromkeys(p.run.seed for p in planned))}
    return sorted(planned, key=lambda p: seeds[p.run.seed])


def write_record(sweep_dir: Path, record: dict[str, Any]) -> None:
    """sweep.json, replaced in one step so that a crash never leaves half of it."""
    tmp = sweep_dir / f".{RECORD}.tmp"
    tmp.write_text(json.dumps(record, indent=2) + "\n")
    os.replace(tmp, sweep_dir / RECORD)


class FolderLock:
    """An exclusive lock on the sweep's folder, passed on to the runs it starts."""

    def __init__(self, sweep_dir: Path) -> None:
        self.fd = os.open(sweep_dir / LOCK, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            raise SweepError(
                f"{sweep_dir} is in use by another deltasim sweep, or by runs it started that "
                "have not ended; wait for them (or stop them) and run this again"
            ) from None

    def release(self) -> None:
        os.close(self.fd)


@dataclass(frozen=True)
class Outcome:
    planned: PlannedRun
    status: Literal["ok", "failed", "stopped", "not started"]
    wall_s: float
    detail: str = ""


class _Runs:
    """The runs in progress: started, waited for, stopped."""

    def __init__(
        self, sweep_dir: Path, lock: FolderLock, options: Callable[[PlannedRun], list[str]]
    ):
        self.sweep_dir = sweep_dir
        self.lock = lock
        self.options = options
        self.children: dict[int, subprocess.Popen[bytes]] = {}
        # Reentrant: the signal handler runs on the main thread, which may hold it (kill_late).
        self.mutex = threading.RLock()
        self.stop_signal: int | None = None
        self.stop_time = 0.0

    def run(self, planned: PlannedRun) -> Outcome:
        run_dir = self.sweep_dir / planned.run.dir
        command = [sys.executable, "-m", "deltasim", "run", str(planned.run.experiment)]
        for item in planned.run.run_overrides:
            command += ["--set", item]
        command += ["--output-root", str(run_dir), *self.options(planned)]
        with self.mutex:
            if self.stop_signal is not None:
                return Outcome(planned, "not started", 0.0)
            try:
                if run_dir.exists():
                    shutil.rmtree(run_dir)  # what is left of an earlier try
                run_dir.mkdir(parents=True)
                log = (run_dir / LOG).open("wb")
            except OSError as exc:
                return Outcome(planned, "failed", 0.0, f"could not prepare its folder: {exc}")
            start = time.monotonic()
            try:
                child = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,  # a signal to the sweep is not one to its runs
                    pass_fds=(self.lock.fd,),
                )
            except OSError as exc:
                log.close()
                return Outcome(planned, "failed", 0.0, f"could not start: {exc}")
            self.children[child.pid] = child
        with log:
            code = child.wait()
        wall = time.monotonic() - start
        with self.mutex:
            del self.children[child.pid]
            stopped = self.stop_signal is not None
        if code == 0:
            return Outcome(planned, "ok", wall)
        if stopped:
            return Outcome(planned, "stopped", wall)
        return Outcome(planned, "failed", wall, _why(run_dir, code))

    def stop(self, signum: int) -> None:
        """Ask every run to end (SIGTERM to its process group); a second signal kills them."""
        with self.mutex:
            first = self.stop_signal is None
            if first:
                self.stop_signal = signum
                self.stop_time = time.monotonic()
            self._signal_all(signal.SIGTERM if first else signal.SIGKILL)

    def kill_late(self) -> None:
        """Kill the runs that have not ended GRACE_S after the stop."""
        with self.mutex:
            if self.stop_signal is not None and time.monotonic() - self.stop_time > GRACE_S:
                self._signal_all(signal.SIGKILL)

    def _signal_all(self, signum: int) -> None:
        for pid in self.children:
            with contextlib.suppress(ProcessLookupError):  # it has just ended
                os.killpg(pid, signum)


def run_sweep(
    planned: Sequence[PlannedRun],
    sweep_dir: Path,
    record: dict[str, Any],
    *,
    jobs: int,
    options: Callable[[PlannedRun], list[str]],
    dry_run: bool = False,
    say: Callable[[str], None] = print,
) -> int:
    """Run what is left of a sweep; 0 if every run is done, 1 if one failed, 2 if nothing
    could run, 128 + the signal if stopped. ``options`` gives each run's extra options."""
    if dry_run:
        todo = in_seed_order([p for p in planned if run_state(sweep_dir / p.run.dir, p) != "done"])
        say(f"{count(len(planned))}, {len(planned) - len(todo)} done, {len(todo)} left to run:")
        for p in todo:
            say(f"  {p.run.dir}")
        return 0
    sweep_dir.mkdir(parents=True, exist_ok=True)
    try:
        lock = FolderLock(sweep_dir)
    except SweepError as exc:
        say(str(exc))
        return 2
    try:
        return _run(planned, sweep_dir, record, jobs, options, lock, say)
    finally:
        lock.release()


def _run(
    planned: Sequence[PlannedRun],
    sweep_dir: Path,
    record: dict[str, Any],
    jobs: int,
    options: Callable[[PlannedRun], list[str]],
    lock: FolderLock,
    say: Callable[[str], None],
) -> int:
    states = {p.run.dir: run_state(sweep_dir / p.run.dir, p) for p in planned}
    conflicts = [p for p in planned if states[p.run.dir] == "conflict"]
    if conflicts:
        say(
            f"{count(len(conflicts))} in {sweep_dir} ended ok with another configuration: the "
            "sweep file, or an experiment it names, changed since they ran."
        )
        for p in conflicts[:10]:
            say(f"  {p.run.dir}")
        if len(conflicts) > 10:
            say(f"  and {len(conflicts) - 10} more")
        say(
            "Give the sweep another name or --output-root, or delete those folders to run "
            "them again."
        )
        return 2
    write_record(sweep_dir, record)
    todo = in_seed_order([p for p in planned if states[p.run.dir] == "todo"])
    if not todo:
        say(f"{count(len(planned))}, all done. The table: deltasim collect {sweep_dir}")
        return 0
    jobs = max(1, min(jobs, len(todo)))
    say(
        f"{count(len(planned))}: {len(planned) - len(todo)} already done, {len(todo)} to run, "
        f"{jobs} at a time"
    )

    runs = _Runs(sweep_dir, lock, options)

    def handle(signum: int, frame: FrameType | None) -> None:
        runs.stop(signum)

    handlers = {sig: signal.signal(sig, handle) for sig in (signal.SIGINT, signal.SIGTERM)}
    start = time.monotonic()
    outcomes: list[Outcome] = []
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            pending: set[Future[Outcome]] = {pool.submit(runs.run, p) for p in todo}
            while pending:
                finished, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for future in finished:
                    outcome = future.result()
                    outcomes.append(outcome)
                    if outcome.status in ("ok", "failed"):
                        say(_progress(outcome, outcomes, len(todo), jobs, start))
                runs.kill_late()
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)

    minutes = (time.monotonic() - start) / 60
    ok = sum(o.status == "ok" for o in outcomes)
    failed = [o for o in outcomes if o.status == "failed"]
    if runs.stop_signal is not None:
        name = signal.Signals(runs.stop_signal).name
        say(
            f"Stopped by {name} after {minutes:.1f} min: {count(ok)} ended ok, "
            f"{len(todo) - ok} left. Run the same command to go on."
        )
        return 128 + runs.stop_signal
    rate = len(outcomes) / (minutes / 60) if minutes else 0.0
    say(
        f"{count(len(outcomes))} in {minutes:.1f} min, {rate:.0f} per hour with {jobs} at a time: "
        f"{ok} ok, {len(failed)} failed."
    )
    for o in failed:
        say(
            f"  failed: {o.planned.run.dir} ({o.detail}); "
            f"its output: {sweep_dir / o.planned.run.dir / LOG}"
        )
    if failed:
        say("Run the same command to try them again.")
    say(f"The table: deltasim collect {sweep_dir}")
    return 1 if failed else 0


def _why(run_dir: Path, code: int) -> str:
    """The status of the run's failed episode, or else the last line of its output."""
    found = run_manifest(run_dir)
    if found is not None:
        with (
            contextlib.suppress(OSError, ValueError),
            (found[0].parent / "summary.csv").open(newline="") as fh,
        ):
            for row in csv.DictReader(fh):
                if row.get("status") not in ("ok", None):
                    return str(row["status"])
    lines = (run_dir / LOG).read_text(errors="replace").strip().splitlines()
    return f"exit {code}: {lines[-1] if lines else 'no output'}"


def _progress(
    outcome: Outcome, outcomes: list[Outcome], total: int, jobs: int, start: float
) -> str:
    done = [o for o in outcomes if o.status in ("ok", "failed")]
    elapsed = time.monotonic() - start
    line = (
        f"[{elapsed / 60:6.1f} min] {len(done)}/{total} {outcome.planned.run.dir}: "
        f"{outcome.status} in {outcome.wall_s:.1f} s"
    )
    if len(done) < total:
        # every run as long as the mean so far, ``jobs`` at a time
        seconds = sum(o.wall_s for o in done) / len(done) * total / jobs - elapsed
        line += (
            f"; about {round(seconds / 60)} min left"
            if seconds >= 90
            else f"; about {max(1, round(seconds))} s left"
        )
    return line
