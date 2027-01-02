# SPDX-License-Identifier: GPL-2.0-or-later
"""deltasim sweep and deltasim collect on replays: resume, failures, conflicts, the lock, the table.

Each run is a real ``deltasim run`` process (about half a second for a replay);
tests/integration/test_sweep_resume.py stops and kills sweeps in the middle.
"""

from __future__ import annotations

import csv
import fcntl
import json
import os
import signal
from pathlib import Path

import pytest

from deltasim.cli import main
from deltasim.sweep.collect import results_header
from deltasim.sweep.execute import LOCK, LOG, RECORD, run_manifest
from tests.conftest import CONFIGS, REPO
from tests.sweep_agent import write_sweep

FAILS = {"ok": {}, "fails": {"set": {"agents.0.params.fail_at_ms": 1000}}}


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # so that the runs can import tests.sweep_agent


def manifests(sweep_dir: Path) -> dict[str, int]:
    """Each run's folder and when its manifest was written."""
    return {
        str(path.relative_to(sweep_dir).parents[2]): path.stat().st_mtime_ns
        for path in sweep_dir.glob("*/s*/*/*/manifest.json")
    }


def table(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def test_a_sweep_runs_every_point_once_and_then_has_nothing_to_do(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_sweep(tmp_path, labels=("a", "b", "c"))
    sweep_dir = tmp_path / "runs" / "slow"
    assert main(["sweep", str(path), "--jobs", "2"]) == 0
    out = capsys.readouterr().out
    assert "3 runs: 0 already done, 3 to run, 2 at a time" in out
    assert out.count(": ok in ") == 3 and f"deltasim collect {sweep_dir}" in out
    made = manifests(sweep_dir)
    assert sorted(made) == ["label=a/s1", "label=b/s1", "label=c/s1"]
    assert all((sweep_dir / d / LOG).is_file() for d in made)

    record = json.loads((sweep_dir / RECORD).read_text())
    assert [r["dir"] for r in record["runs"]] == sorted(made)
    for run in record["runs"]:
        found = run_manifest(sweep_dir / run["dir"])
        assert found is not None and found[1]["config_sha256"] == run["config_sha256"]
    assert record["factors"] == ["agents.0.params.label"] and record["seeds"] == [1]

    assert main(["sweep", str(path)]) == 0
    assert "3 runs, all done" in capsys.readouterr().out
    assert manifests(sweep_dir) == made


def test_failed_and_unfinished_runs_are_made_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_sweep(tmp_path, variants=FAILS)
    sweep_dir = tmp_path / "runs" / "slow"
    assert main(["sweep", str(path), "--jobs", "4"]) == 1
    out = capsys.readouterr().out
    assert "4 runs in" in out and "2 ok, 2 failed" in out
    assert "failed: fails,label=a/s1 (error: ActionError: agent 'slow' failed at t=1000 ms" in out
    assert "Run the same command to try them again." in out

    made = manifests(sweep_dir)
    # a run cut short: its folder has files of the earlier try, but no manifest
    (cut,) = (sweep_dir / "ok,label=b" / "s1").glob("slow/*/manifest.json")
    cut.unlink()
    (cut.parent / "stray.txt").write_text("from the earlier try")
    assert main(["sweep", str(path), "--jobs", "4"]) == 1
    assert "4 runs: 1 already done, 3 to run" in capsys.readouterr().out
    again = manifests(sweep_dir)
    assert again["ok,label=a/s1"] == made["ok,label=a/s1"]
    assert all(again[d] != made[d] for d in made if d != "ok,label=a/s1")
    assert not (cut.parent / "stray.txt").exists()  # the earlier try was deleted


def test_a_run_whose_folder_cannot_be_prepared_fails_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_sweep(tmp_path)
    blocked = tmp_path / "runs" / "slow" / "label=a" / "s1"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("a file where the run's folder goes")
    assert main(["sweep", str(path)]) == 1
    out = capsys.readouterr().out
    assert "1 ok, 1 failed" in out and "failed: label=a/s1 (could not prepare its folder:" in out


def test_a_changed_sweep_file_stops_the_sweep_before_it_runs_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write_sweep(tmp_path)
    sweep_dir = tmp_path / "runs" / "slow"
    assert main(["sweep", str(path)]) == 0
    made, record = manifests(sweep_dir), (sweep_dir / RECORD).read_text()
    capsys.readouterr()
    write_sweep(tmp_path, wall_ms=1, labels=("a", "b", "c"))
    assert main(["sweep", str(path)]) == 2
    out = capsys.readouterr().out
    assert "2 runs in" in out and "ended ok with another configuration" in out
    assert "  label=a/s1\n  label=b/s1\n" in out and "label=c" not in out
    assert manifests(sweep_dir) == made and (sweep_dir / RECORD).read_text() == record


def test_a_folder_in_use_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_sweep(tmp_path)
    sweep_dir = tmp_path / "runs" / "slow"
    sweep_dir.mkdir(parents=True)
    fd = os.open(sweep_dir / LOCK, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        assert main(["sweep", str(path)]) == 2
    finally:
        os.close(fd)
    assert "is in use by another deltasim sweep" in capsys.readouterr().out
    assert not manifests(sweep_dir) and not (sweep_dir / RECORD).exists()


def test_a_dry_run_lists_the_runs_in_the_order_they_run_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "ns3.yaml"  # no ns-3 is needed to list the runs
    path.write_text(
        f"schema_version: 1\nname: ns3\nexperiment: {CONFIGS / 'experiments' / 'f0-noop.yaml'}\n"
        "factors: {scenario.params.sim_time_s: [1, 2]}\n"
        f"seeds: [2, 1]\noutput: {{root: {tmp_path / 'runs'}}}\n"
    )
    assert main(["sweep", str(path), "--dry-run", "--ns3-path", str(tmp_path / "none")]) == 0
    out = capsys.readouterr().out
    assert "4 runs, 0 done, 4 left to run:\n" in out
    assert "  sim_time_s=1/s2\n  sim_time_s=2/s2\n  sim_time_s=1/s1\n  sim_time_s=2/s1\n" in out
    assert not (tmp_path / "runs").exists()


def test_collect_joins_the_summaries(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write_sweep(tmp_path, variants=FAILS)
    sweep_dir = tmp_path / "runs" / "slow"
    main(["sweep", str(path), "--jobs", "4"])
    capsys.readouterr()
    assert main(["collect", str(sweep_dir)]) == 1  # two runs failed
    assert "4 runs: 2 ok, 2 failed, 0 not run" in capsys.readouterr().out
    rows = table(sweep_dir / "results.csv")
    assert list(rows[0]) == results_header(["agents.0.params.label"])
    assert [(r["point"], r["variant"], r["agents.0.params.label"]) for r in rows] == [
        ("ok,label=a", "ok", "a"),
        ("ok,label=b", "ok", "b"),
        ("fails,label=a", "fails", "a"),
        ("fails,label=b", "fails", "b"),
    ]
    assert [r["status"][:5] for r in rows] == ["ok", "ok", "error", "error"]
    record = json.loads((sweep_dir / RECORD).read_text())
    for row, run in zip(rows, record["runs"], strict=True):
        assert row["seed"] == "1" and row["config_sha256"] == run["config_sha256"]
        assert (sweep_dir / row["run_dir"] / "steps.csv").is_file()
        assert row["run_dir"].startswith(run["dir"] + "/slow/")
        assert row["deltasim_version"] and row["steps"]

    # a run made with another config, and a run not made
    record["runs"][0]["config_sha256"] = "0" * 64
    (sweep_dir / RECORD).write_text(json.dumps(record))
    (sweep_dir / "ok,label=b").rename(tmp_path / "moved")
    out = tmp_path / "table.csv"
    assert main(["collect", str(sweep_dir), "--out", str(out)]) == 1
    text = capsys.readouterr().out
    assert "4 runs: 0 ok, 2 failed, 1 not run, 1 made with an older version" in text
    assert [r["point"] for r in table(out)] == ["fails,label=a", "fails,label=b"]


def test_mistakes_are_found_before_anything_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_sweep(tmp_path)
    for args, message in [
        (["--jobs", "0"], "--jobs must be 1 or more"),
        (["--llm-cache", "record"], "no run of"),
        (["--set", "agents.0.params.label=z"], "is a factor of the sweep"),
        (["--set", "scenario.params.sim_time_s=-1"], "point label=a, seed 1"),
    ]:
        assert main(["sweep", str(path), *args]) == 2, args
        assert message in capsys.readouterr().err
    monkeypatch.delenv("DELTASIM_NS3_PATH", raising=False)
    ns3 = tmp_path / "ns3.yaml"
    ns3.write_text(
        f"schema_version: 1\nname: ns3\nexperiment: {CONFIGS / 'experiments' / 'f0-noop.yaml'}\n"
        f"seeds: [1]\noutput: {{root: {tmp_path / 'runs'}}}\n"
    )
    assert main(["sweep", str(ns3)]) == 2
    assert "no ns-3 tree given" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()
    assert main(["collect", str(tmp_path)]) == 2
    assert "has no sweep.json" in capsys.readouterr().err


def test_a_signal_while_the_runs_are_checked_ends_the_sweep(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def plan(*args: object) -> None:  # as if the signal came while the runs are resolved
        os.kill(os.getpid(), signal.SIGTERM)

    monkeypatch.setattr("deltasim.sweep.spec.plan", plan)
    previous = signal.getsignal(signal.SIGTERM)
    assert main(["sweep", str(write_sweep(tmp_path))]) == 128 + signal.SIGTERM
    assert "Stopped by SIGTERM." in capsys.readouterr().err
    assert signal.getsignal(signal.SIGTERM) == previous
    assert not (tmp_path / "runs").exists()
