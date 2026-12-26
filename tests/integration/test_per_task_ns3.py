# SPDX-License-Identifier: GPL-2.0-or-later
"""The per-task mode in ns-3 (F2, PR 4), through the runner, as `deltasim run` runs it.

Functional checks only, on the example experiments shortened to 3 s: an agent
that answers every task at once does exactly what the same fixed placement
does, down to ns-3's KPM files; a decision chain of 35 ms holds every task on
its UE for 35 ms, plus its wait for the agent if the agent is still deciding an
earlier task (ADR-0003, decision 2); and greedy-latency runs an episode, every
task accounted for.
Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, SUMMARY, TASKS
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS
from tests.integration.test_edge_cosim import SHORT, ns3_folder, read

pytestmark = pytest.mark.ns3

FIXED = CONFIGS / "experiments" / "f2-fixed-placement.yaml"
GREEDY = CONFIGS / "experiments" / "f2-greedy-latency.yaml"
NEW_COLUMNS = ("action_id", "leave_ms", "decision_ms")


@pytest.fixture(scope="module")
def configs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repository's configs, plus an agent that sends every task to its target."""
    folder = tmp_path_factory.mktemp("configs") / "configs"
    shutil.copytree(CONFIGS, folder)
    (folder / "agents" / "per-task.yaml").write_text(
        "schema_version: 1\nname: per-task\nkind: tests.unit.test_per_task:Fixed\n"
        "params: {target: mec}\n"
    )
    return folder


def run(
    tmp_path: Path, ns3_path: Path, configs: Path, experiment: Path, overrides: list[str]
) -> Path:
    resolved = load_experiment(experiment, SHORT + overrides, configs_dir=configs)
    return run_experiment(resolved, ns3_path=ns3_path, output_root=tmp_path)


def ok(run_dir: Path) -> dict[str, str]:
    (summary,) = read(run_dir / SUMMARY.file)
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert summary["status"] == "ok", episode["error"]
    return summary


def without(rows: list[dict[str, str]], columns: tuple[str, ...]) -> list[dict[str, str]]:
    return [{c: v for c, v in r.items() if c not in columns} for r in rows]


def test_answering_each_task_at_once_is_the_fixed_placement(
    tmp_path: Path, ns3_path: Path, configs: Path
) -> None:
    fixed = run(tmp_path / "fixed", ns3_path, configs, FIXED, [])
    per_task = run(tmp_path / "per-task", ns3_path, configs, FIXED, ["agents=[{ref: per-task}]"])
    a, b = ok(fixed), ok(per_task)
    assert a["kpm_sha256"] == b["kpm_sha256"]
    tasks_a = read(fixed / "seed-0001" / TASKS.file)
    tasks_b = read(per_task / "seed-0001" / TASKS.file)
    assert without(tasks_a, NEW_COLUMNS) == without(tasks_b, NEW_COLUMNS)
    assert {t["decision_ms"] for t in tasks_b} == {"0.000000"}
    assert (ns3_folder(fixed) / "edge_transfers.csv").read_text() == (
        ns3_folder(per_task) / "edge_transfers.csv"
    ).read_text()
    actions = read(per_task / "seed-0001" / ACTIONS.file)
    assert [(x["type"], x["task_id"]) for x in actions] == [
        ("PlaceTask", t["task_id"]) for t in tasks_b
    ]


@pytest.mark.parametrize("target", ["mec", "device"])
def test_the_decision_chain_holds_each_task_on_its_ue(
    tmp_path: Path, ns3_path: Path, configs: Path, target: str
) -> None:
    run_dir = run(
        tmp_path,
        ns3_path,
        configs,
        FIXED,
        [
            f"agents=[{{ref: per-task, decision_ms: 5, params: {{target: {target}}}}}]",
            "degradations=[{ref: obs-delay, params: {delay_ms: 10}}, "
            "{ref: action-delay, params: {delay_ms: 20}}]",
        ],
    )
    ok(run_dir)
    tasks = read(run_dir / "seed-0001" / TASKS.file)
    actions = {a["action_id"]: a for a in read(run_dir / "seed-0001" / ACTIONS.file)}
    assert tasks and {t["target"] for t in tasks} == {target}
    for t in tasks:
        a = actions[t["action_id"]]
        assert (a["obs_delay_ms"], a["decision_ms"], a["action_delay_ms"]) == ("10", "5", "20")
        # One agent for every UE: a task that reaches it while it decides another waits.
        wait = float(a["agent_wait_ms"])
        assert wait == pytest.approx(float(t["agent_wait_ms"]), abs=1e-6)
        assert float(a["delay_ms"]) == pytest.approx(35 + wait, abs=1e-6)
        if t["leave_ms"] == "":
            assert a["status"] == "episode_ended" and t["status"] == "unfinished"
            continue
        leave = float(t["arrival_ms"]) + wait + 35
        assert float(t["leave_ms"]) == pytest.approx(leave, abs=1e-6)
        assert float(t["decision_ms"]) == pytest.approx(35, abs=1e-6)
        assert a["t_applied_ms"] == t["leave_ms"] and a["status"] == "applied"
        if t["start_ms"]:
            assert float(t["start_ms"]) >= float(t["leave_ms"])
        if t["status"] == "ok":
            parts = ["agent_wait_ms", "decision_ms", "queue_ms", "exec_ms"]
            if target != "device":
                parts += ["upload_ms", "download_ms"]
            total = sum(float(t[c]) for c in parts)
            assert total == pytest.approx(float(t["latency_ms"]), abs=1e-6)
    # One decision at a time: the agent takes a task at least 5 ms after the one before.
    taken = sorted(float(t["arrival_ms"]) + 10 + float(t["agent_wait_ms"]) for t in tasks)
    assert all(b - a >= 5 - 1e-6 for a, b in itertools.pairwise(taken))
    if target != "device":
        ups = {
            r["task_id"]: r
            for r in read(ns3_folder(run_dir) / "edge_transfers.csv")
            if r["direction"] == "up"
        }
        for t in tasks:
            if t["leave_ms"]:
                assert int(ups[t["task_id"]]["t_start_ns"]) == round(float(t["leave_ms"]) * 1e6)


def test_greedy_latency_runs_an_episode(tmp_path: Path, ns3_path: Path, configs: Path) -> None:
    run_dir = run(tmp_path, ns3_path, configs, GREEDY, [])
    summary = ok(run_dir)
    tasks = read(run_dir / "seed-0001" / TASKS.file)
    actions = read(run_dir / "seed-0001" / ACTIONS.file)
    assert len(tasks) == int(summary["tasks"]) > 0
    assert sorted(a["task_id"] for a in actions) == sorted(t["task_id"] for t in tasks)
    assert {a["type"] for a in actions} == {"PlaceTask"}
    assert {t["target"] for t in tasks} <= {"device", "mec", "cloud"}
    # Before any transfer, a host looks faster than the UE's 193 ms (initial rate 50 Mbit/s):
    # the first task of every UE goes to a host.
    first: dict[str, dict[str, str]] = {}
    for t in tasks:
        first.setdefault(t["imsi"], t)
    assert all(t["target"] != "device" for t in first.values())
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert episode["task_decisions"] == len(tasks)
