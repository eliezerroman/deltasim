# SPDX-License-Identifier: GPL-2.0-or-later
"""A sweep killed or stopped in the middle resumes, and its table is the same as if it had not been.

The sweeps here are processes of their own, killed or stopped while their
runs (replays with an agent that takes wall time, about 1.5 s each) are going;
the runs they left are found by the next sweep. The last test records LLM
answers from several runs at once into one cache and replays them.
"""

from __future__ import annotations

import csv
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from deltasim.cli import main
from deltasim.sweep.execute import LOCK
from tests.conftest import REPO
from tests.integration.test_llm_record_replay import assert_same, write_configs
from tests.llm_server import fake_server
from tests.sweep_agent import write_sweep

LABELS = ("a", "b", "c", "d")
WALL_MS = 50  # 29 decisions in 3 s: about 1.5 s a run


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # so that the runs can import tests.sweep_agent


def start(path: Path, *args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-m", "deltasim", "sweep", str(path), *args],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def lines(sweep: subprocess.Popen[str]) -> Iterator[str]:
    assert sweep.stdout is not None
    for line in sweep.stdout:
        yield line.rstrip("\n")


def lock_held(sweep_dir: Path) -> bool:
    fd = os.open(sweep_dir / LOCK, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def comparable_table(path: Path) -> list[dict[str, str]]:
    """results.csv without wall times and the folders' timestamps."""
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [
        {k: v for k, v in r.items() if not k.startswith("wall") and k != "run_dir"} for r in rows
    ]


def done(sweep_dir: Path) -> dict[Path, int]:
    """The manifests of the runs that ended ok, and when they were written."""
    return {
        p: p.stat().st_mtime_ns
        for p in sweep_dir.glob("*/s*/*/*/manifest.json")
        if json.loads(p.read_text())["status"] == "ok"
    }


def test_a_killed_sweep_resumes_and_gives_the_same_table(tmp_path: Path) -> None:
    labels = (*LABELS, "e", "f")
    path = write_sweep(tmp_path, wall_ms=WALL_MS, labels=labels)
    sweep_dir = tmp_path / "runs" / "slow"
    assert main(["sweep", str(path), "--jobs", "2", "--output-root", str(tmp_path / "ref")]) == 0
    assert main(["collect", str(tmp_path / "ref" / "slow")]) == 0

    sweep = start(path, "--jobs", "2")
    deadline = time.monotonic() + 60
    while len(list(sweep_dir.glob("*/s1/log.txt"))) < 3:  # the second pair of runs started
        assert time.monotonic() < deadline and sweep.poll() is None
        time.sleep(0.02)
    time.sleep(0.3)  # and is going
    sweep.kill()  # as a crash would: its runs are left going
    sweep.wait()
    assert lock_held(sweep_dir)  # by the runs it left
    while lock_held(sweep_dir):
        assert time.monotonic() < deadline, "the runs of the killed sweep did not end"
        time.sleep(0.1)
    before = done(sweep_dir)
    assert 3 <= len(before) <= 4  # the runs it left ended, and count

    assert main(["sweep", str(path), "--jobs", "2"]) == 0
    assert all(done(sweep_dir)[p] == t for p, t in before.items())  # not made again
    assert main(["collect", str(sweep_dir)]) == 0
    assert comparable_table(sweep_dir / "results.csv") == comparable_table(
        tmp_path / "ref" / "slow" / "results.csv"
    )


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_a_stopped_sweep_stops_its_runs_and_resumes(tmp_path: Path, signum: int) -> None:
    path = write_sweep(tmp_path, wall_ms=WALL_MS, labels=LABELS)
    sweep_dir = tmp_path / "runs" / "slow"
    sweep = start(path, "--jobs", "2")
    output = lines(sweep)
    assert "4 to run, 2 at a time" in next(line for line in output if "to run" in line)
    time.sleep(1.0)  # both runs are in the middle
    sweep.send_signal(signum)
    rest = list(output)
    assert sweep.wait(timeout=30) == 128 + signum
    assert any(
        f"Stopped by {signal.Signals(signum).name}" in line
        and "Run the same command to go on" in line
        for line in rest
    ), rest
    assert not lock_held(sweep_dir)  # no run of it is left
    assert len(done(sweep_dir)) < len(LABELS)

    assert main(["sweep", str(path), "--jobs", "2"]) == 0
    assert len(done(sweep_dir)) == len(LABELS)
    assert main(["collect", str(sweep_dir)]) == 0


def test_runs_record_llm_answers_at_once_into_one_cache(tmp_path: Path) -> None:
    with fake_server() as server:
        exp = write_configs(tmp_path, server.url)
        sweep = tmp_path / "llm.yaml"
        sweep.write_text(
            yaml.safe_dump(
                {
                    "schema_version": 1,
                    "name": "llm",
                    "experiment": str(exp),
                    # the same questions in every run, from four runs at once
                    "factors": {
                        "scenario.params.sim_time_s": [2, 3],
                        "agents.0.params.act": [True, False],
                    },
                    "seeds": [1],
                    "output": {"root": str(tmp_path / "record")},
                }
            )
        )
        assert main(["sweep", str(sweep), "--jobs", "4", "--llm-cache", "record"]) == 0
        assert server.chats >= 29
    entries = [json.loads(line) for line in (tmp_path / "cache" / "llm.jsonl").open()]
    keys = [e["key"] for e in entries]
    assert len(keys) == len(set(keys)) == 29  # each question once: 29 in 3 s

    # the cache mode is not part of the config: the recorded runs count in a replay
    assert main(["sweep", str(sweep)]) == 0
    # a replay: no server, every answer from the cache
    assert (
        main(["sweep", str(sweep), "--jobs", "4", "--output-root", str(tmp_path / "replay")]) == 0
    )
    recorded = sorted((tmp_path / "record" / "llm").glob("*/s1/llm-test/*"))
    assert len(recorded) == 4
    for run_dir in recorded:
        point = run_dir.relative_to(tmp_path / "record" / "llm").parts[0]
        (replayed,) = (tmp_path / "replay" / "llm" / point / "s1" / "llm-test").glob("*")
        assert_same(run_dir, replayed)
