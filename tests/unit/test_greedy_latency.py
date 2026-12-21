# SPDX-License-Identifier: GPL-2.0-or-later
"""greedy-latency: Minimum Completion Time with EWMA estimates of the network."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import pytest

from deltasim import runner
from deltasim.agents import GreedyLatency, registry
from deltasim.cli import main
from deltasim.config import load_experiment
from deltasim.outputs.schema import TASKS
from deltasim.types import EdgeView, NodeView, Observation, PlaceTask, TaskResult, TaskView
from tests.conftest import CONFIGS
from tests.unit.test_cosim import EdgeScriptedBackend
from tests.unit.test_edge_config import EDGE, experiment

CLS = "mobilenetv2-224"
D_IN, D_OUT = 150_528, 4_000  # MobileNetV2: an 8-bit RGB image in, 1000 float32 scores out
UP_MS_AT_50 = 8 * D_IN / 50_000  # 24.08 ms at the initial 50 Mbit/s
DOWN_MS_AT_50 = 8 * D_OUT / 50_000


def node(name: str, exec_ms: float, backlog_ms: float = 0.0, available: bool = True) -> NodeView:
    kind = "ue" if name.startswith("ue-") else "host"
    return NodeView(name, kind, 1, 0, 0, backlog_ms, {CLS: exec_ms}, None, available)  # type: ignore[arg-type]


def view(
    ue_exec: float = 193.0,
    ue_backlog: float = 0.0,
    hosts: dict[str, NodeView] | None = None,
    finished: tuple[TaskResult, ...] = (),
    ue_available: bool = True,
) -> EdgeView:
    nodes = {"ue-1": node("ue-1", ue_exec, ue_backlog, ue_available)}
    nodes.update(hosts if hosts is not None else {"mec": node("mec", 20.83)})
    return EdgeView(t_ms=1_000.0, nodes=nodes, finished=finished)


def task(task_id: int = 0) -> TaskView:
    return TaskView(task_id, 1, CLS, D_IN, D_OUT, None, 1_000.0)


def place(agent: GreedyLatency, edge: EdgeView, task_id: int = 0) -> str:
    answer = agent.decide_task(task(task_id), Observation(t_ms=900, kpm={}, edge=edge))
    assert isinstance(answer, PlaceTask) and answer.task_id == task_id
    return answer.target


def agent(**params: Any) -> GreedyLatency:
    assert not GreedyLatency.check_params(params)
    return GreedyLatency("greedy-latency", params)


def test_it_is_registered_and_decides_per_task() -> None:
    assert registry.get("greedy-latency") is GreedyLatency
    assert GreedyLatency.decision_mode == "per_task"


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"rate": 1}, "rate: unknown; expected initial_rate_mbps, alpha"),
        ({"initial_rate_mbps": 0}, "initial_rate_mbps: 0 must be a finite number > 0"),
        ({"initial_rate_mbps": True}, "initial_rate_mbps: True must be a finite number > 0"),
        ({"alpha": 0}, r"alpha: 0 must be a number in \(0, 1\]"),
        ({"alpha": 1.5}, r"alpha: 1.5 must be a number in \(0, 1\]"),
    ],
)
def test_params_are_checked(params: dict[str, Any], message: str) -> None:
    problems = GreedyLatency.check_params(params)
    assert len(problems) == 1
    assert re.search(message, problems[0])


def test_the_completion_times_it_compares() -> None:
    a = agent()
    edge = view(ue_backlog=10.0, hosts={"mec": node("mec", 20.83, backlog_ms=5.0)})
    assert a.completion_ms(task(), edge, "device") == pytest.approx(10.0 + 193.0)
    # The host's queue drains while the task uploads: max(upload, backlog).
    assert a.completion_ms(task(), edge, "mec") == pytest.approx(
        UP_MS_AT_50 + 20.83 + DOWN_MS_AT_50
    )
    busy = view(hosts={"mec": node("mec", 20.83, backlog_ms=150.0)})
    assert a.completion_ms(task(), busy, "mec") == pytest.approx(150.0 + 20.83 + DOWN_MS_AT_50)


def test_it_picks_the_smallest_completion_time() -> None:
    a = agent()
    assert place(a, view(ue_exec=193.0)) == "mec"  # 45.6 ms against 193 ms
    assert place(a, view(ue_exec=23.7)) == "device"  # a fast UE keeps its tasks
    slow_host = {"mec": node("mec", 20.83, backlog_ms=500.0)}
    assert place(a, view(ue_exec=193.0, hosts=slow_host)) == "device"


def test_ties_go_to_the_device_then_to_the_hosts_in_name_order() -> None:
    a = agent()
    host_ms = UP_MS_AT_50 + 20.83 + DOWN_MS_AT_50
    assert place(a, view(ue_exec=host_ms)) == "device"
    twins = {"mec": node("mec", 20.83), "cloud": node("cloud", 20.83)}
    assert place(a, view(hosts=twins)) == "cloud"


def test_a_node_that_is_not_available_is_never_chosen() -> None:
    a = agent()
    assert place(a, view(ue_exec=1_000.0, hosts={"mec": node("mec", 1.0, available=False)})) == (
        "device"
    )
    assert place(a, view(ue_exec=1.0, ue_available=False)) == "mec"


def finished(task_id: int, upload_ms: float, download_ms: float, **kw: Any) -> TaskResult:
    fields: dict[str, Any] = {
        "task_id": task_id,
        "imsi": 1,
        "task_class": CLS,
        "target": "mec",
        "status": "ok",
        "t_ms": 1_000.0,
        "upload_ms": upload_ms,
        "download_ms": download_ms,
        **kw,
    }
    return TaskResult(**fields)


def test_the_rates_are_an_ewma_of_the_ues_own_transfers() -> None:
    a = agent(alpha=0.5)
    place(a, view(), task_id=0)
    place(a, view(), task_id=1)
    assert a.rate(1, "mec", "up") == 50_000  # the initial rate, in bit/ms
    first = view(finished=(finished(0, upload_ms=400.0, download_ms=10.0),))
    place(a, first, task_id=2)
    assert a.rate(1, "mec", "up") == pytest.approx(8 * D_IN / 400)  # the first replaces it
    assert a.rate(1, "mec", "down") == pytest.approx(8 * D_OUT / 10)
    # The same task seen again (in the next snapshot) counts once.
    again = view(finished=(finished(0, 400.0, 10.0), finished(1, 200.0, 10.0)))
    a.decide(Observation(t_ms=1_000, kpm={}, edge=again))
    assert a.rate(1, "mec", "up") == pytest.approx(0.5 * 8 * D_IN / 200 + 0.5 * 8 * D_IN / 400)
    assert a.rate(2, "mec", "up") == 50_000  # another UE's estimate is its own
    assert a.rate(1, "cloud", "up") == 50_000


def test_only_ok_remote_tasks_it_placed_teach_it() -> None:
    a = agent()
    for i in range(3):
        place(a, view(), task_id=i)
    edge = view(
        finished=(
            finished(0, 400.0, 10.0, target="device"),
            finished(1, 400.0, 10.0, status="refused"),
            finished(9, 400.0, 10.0),  # not one of its tasks
        )
    )
    a.decide(Observation(t_ms=1_000, kpm={}, edge=edge))
    assert a.rates == {}


def test_a_slow_network_learned_moves_the_tasks_back_to_the_device() -> None:
    a = agent()
    assert place(a, view(), task_id=0) == "mec"
    slow = view(finished=(finished(0, upload_ms=600.0, download_ms=10.0),))
    assert place(a, slow, task_id=1) == "device"


def test_reset_forgets_the_episode() -> None:
    a = agent()
    place(a, view(), task_id=0)
    place(a, view(finished=(finished(0, 400.0, 10.0),)), task_id=1)
    assert a.rates
    a.reset(2)
    assert a.rates == {} and a.rate(1, "mec", "up") == 50_000


def test_it_runs_an_episode_against_the_scripted_ns3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: EdgeScriptedBackend(pause_handler),
    )
    section = {
        **EDGE,
        "ue_profile": "raspberry-pi-4-fp32",
        "tasks": [
            {
                "task_class": CLS,
                "arrival": {"kind": "periodic", "rate_hz": 10},
                "ues": [1, 2],
            }
        ],
    }
    path = experiment(tmp_path, section, agents=[{"ref": "greedy-latency"}])
    run_dir = runner.run_experiment(
        load_experiment(path, configs_dir=CONFIGS), output_root=tmp_path / "runs"
    )
    with (run_dir / "seed-0001" / TASKS.file).open() as fh:
        tasks = list(csv.DictReader(fh))
    assert {t["status"] for t in tasks} == {"ok"}
    # The scripted network takes 30 ms up and 10 ms down: a host beats 193 ms on the UE.
    assert {t["target"] for t in tasks} == {"cloud", "mec"}
    assert max(float(t["latency_ms"]) for t in tasks) < 193


def test_validate_says_who_decides_per_task(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(CONFIGS / "experiments" / "f2-greedy-latency.yaml")]) == 0
    out = capsys.readouterr().out
    assert "agent greedy-latency: decides where each task runs, at its arrival" in out
    assert main(["validate", str(CONFIGS / "experiments" / "f2-fixed-placement.yaml")]) == 0
    assert "decides where each task runs" not in capsys.readouterr().out
