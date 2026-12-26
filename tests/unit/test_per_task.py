# SPDX-License-Identifier: GPL-2.0-or-later
"""The per-task mode: PlaceTask, TaskAgent, the experiment checks and the decision path."""

from __future__ import annotations

import csv
import itertools
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import pytest

from deltasim import runner
from deltasim.agents import Agent, NoOpAgent, TaskAgent
from deltasim.backends.ns3.edge_protocol import EdgeProtocolError, Pause, Send, Wake
from deltasim.config import ConfigError, load_experiment
from deltasim.edge.cosim import EdgeCoSim, TaskDecider
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.schema import ACTIONS, STEPS, SUMMARY, TASKS
from deltasim.runner import TaskDecisions, decide
from deltasim.timing import Delays, ScheduledAgent, SentAction
from deltasim.types import (
    ActionError,
    EdgeView,
    Observation,
    PlaceTask,
    SetPlacement,
    TaskView,
)
from tests.conftest import CONFIGS
from tests.unit.test_cosim import (
    MS,
    Decide,
    EdgeScriptedBackend,
    FakeNs3,
    every_ue_to,
    f,
    finish,
    make_cosim,
    state_rows,
)
from tests.unit.test_edge_config import EDGE, experiment
from tests.unit.test_placement import OBS, Returns
from tests.unit.test_runner import ScriptedBackend


class AlwaysMec(TaskAgent):
    """Sends every task to the host named mec."""

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        return PlaceTask(task.task_id, "mec")


class Fixed(TaskAgent):
    """Sends every task to its ``target`` param (the ns-3 tests use it too)."""

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        return PlaceTask(task.task_id, self.params["target"])


# -- the action and the agent -------------------------------------------------


def test_place_task_fields() -> None:
    a = PlaceTask(7, "device", delay_ms=12.5)
    assert (a.task_id, a.target, a.delay_ms) == (7, "device", 12.5)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((-1, "mec"), "task_id must be an integer >= 0"),
        ((True, "mec"), "task_id must be an integer >= 0"),
        ((1.0, "mec"), "task_id must be an integer >= 0"),
        ((1, ""), "target must be 'device' or the name of a host"),
        ((1, None), "target must be 'device' or the name of a host"),
    ],
)
def test_place_task_rejects_bad_values(args: tuple[Any, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PlaceTask(*args)


def test_a_task_agent_decides_per_task_and_takes_no_grid_actions() -> None:
    agent = AlwaysMec("always-mec", {})
    assert (Agent.decision_mode, NoOpAgent.decision_mode) == ("policy", "policy")
    assert agent.decision_mode == "per_task"
    assert agent.decide(Observation(t_ms=5, kpm={})) == []
    task = TaskView(3, 2, "mobilenetv2-224", 150_528, 4_000, None, 1_000.0)
    assert agent.decide_task(task, Observation(t_ms=5, kpm={})) == PlaceTask(3, "mec")


def test_a_task_agent_must_decide_tasks() -> None:
    class Incomplete(TaskAgent):
        pass

    with pytest.raises(TypeError, match="decide_task"):
        Incomplete("incomplete", {})  # type: ignore[abstract]


# -- the experiment checks ----------------------------------------------------


def configs_with_task_agents(tmp_path: Path, *names: str) -> Path:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    for name in names:
        (configs / "agents" / f"{name}.yaml").write_text(
            f"schema_version: 1\nname: {name}\nkind: tests.unit.test_per_task:AlwaysMec\n"
        )
    return configs


def test_a_task_agent_with_the_edge_loads(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "always-mec")
    path = experiment(tmp_path, agents=[{"ref": "noop"}, {"ref": "always-mec"}])
    resolved = load_experiment(path, configs_dir=configs)
    assert [a.name for a in resolved.agents] == ["noop", "always-mec"]


def test_a_task_agent_needs_the_edge(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "always-mec")
    path = experiment(tmp_path, edge=None, agents=[{"ref": "always-mec"}])
    with pytest.raises(ConfigError) as info:
        load_experiment(path, configs_dir=configs)
    assert (
        "agents.0: 'always-mec' decides where each task runs (per task), which needs an "
        "edge section" in str(info.value)
    )


def test_at_most_one_agent_decides_per_task(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "mec-a", "mec-b")
    path = experiment(tmp_path, EDGE, agents=[{"ref": "mec-a"}, {"ref": "mec-b"}])
    with pytest.raises(ConfigError) as info:
        load_experiment(path, configs_dir=configs)
    assert "agents.0 ('mec-a'), agents.1 ('mec-b') decide per task; at most one agent may" in str(
        info.value
    )


# -- the edge model, asked per task (FakeNs3 plays ns-3) ------------------------------


def decider(
    target: Callable[[TaskView], str], delay_ms: float = 0.0, seen: list[Any] | None = None
) -> TaskDecider:
    """Answers ``target(task)`` for every task, with ``delay_ms`` as the agent's own delay."""
    ids = itertools.count(1)

    def decide(task: TaskView, view: EdgeView) -> SentAction:
        if seen is not None:
            seen.append((task, view))
        action = PlaceTask(task.task_id, target(task), delay_ms=delay_ms)
        return SentAction(0, "per-task", action, Delays(agent_ms=delay_ms), next(ids))

    return decide


def run_cosim(
    tmp_path: Path,
    decide: TaskDecider | None = None,
    placements: Decide | None = None,
    seed: int = 1,
) -> tuple[EdgeCoSim, FakeNs3, list[dict[str, str]]]:
    tmp_path.mkdir(exist_ok=True)
    cosim = make_cosim(tmp_path)
    cosim.decide_per_task(decide)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(placements, seed=seed)
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    return cosim, ns3, rows


NEW_COLUMNS = ("action_id", "leave_ms", "decision_ms")


@pytest.mark.parametrize("target", ["mec", "device"])
def test_deciding_each_task_at_once_equals_a_fixed_placement(tmp_path: Path, target: str) -> None:
    _, fixed, fixed_rows = run_cosim(tmp_path / "fixed", placements=every_ue_to(target))
    _, per_task, per_task_rows = run_cosim(tmp_path / "per-task", decider(lambda t: target))
    assert per_task.requests == fixed.requests  # the same Send, Return and Wake
    assert len(per_task_rows) == len(fixed_rows) == 20
    for a, b in zip(per_task_rows, fixed_rows, strict=True):
        assert {c: v for c, v in a.items() if c not in NEW_COLUMNS} == {
            c: v for c, v in b.items() if c not in NEW_COLUMNS
        }
        assert (a["leave_ms"], a["decision_ms"]) == (b["arrival_ms"], "0.000000")
        assert (b["leave_ms"], b["decision_ms"]) == (b["arrival_ms"], "0.000000")
    assert [r["action_id"] for r in per_task_rows] == [str(i) for i in range(1, 21)]
    assert {r["action_id"] for r in fixed_rows} <= {"1", "2"}  # the SetPlacement of each UE


def test_a_remote_task_is_sent_when_its_decision_reaches_the_ue(tmp_path: Path) -> None:
    cosim, ns3, rows = run_cosim(tmp_path, decider(lambda t: "mec", delay_ms=35))
    sends = [r for r in ns3.requests if isinstance(r, Send)]
    arrivals = {t.task_id: t.arrival_ns for t in cosim.tasks}
    assert len(sends) == 20
    assert all(s.t_ns == arrivals[s.task_id] + 35 * MS for s in sends)
    for row in ns3.rows:
        if row.direction == "up":
            assert row.start == arrivals[row.task_id] + 35 * MS  # edge_transfers.csv
    idle = cosim.models.ue_profile.idle_power_w.value
    for r in rows:
        assert f(r, "leave_ms") == f(r, "arrival_ms") + 35
        assert f(r, "decision_ms") == 35
        parts = ("decision_ms", "upload_ms", "queue_ms", "exec_ms", "download_ms")
        assert sum(f(r, c) for c in parts) == pytest.approx(f(r, "latency_ms"))
        # The UE waits from the send, not while the decision is on its way.
        assert f(r, "ue_wait_j") == pytest.approx(
            idle * (f(r, "queue_ms") + f(r, "exec_ms")) / 1000
        )
    applied = cosim.applied_actions()
    assert len(applied) == 20
    assert all(a.t_apply_ns - a.t_dec_ns == 35 * MS for a in applied.values())
    assert {a.status for a in applied.values()} == {"applied"}


def test_a_local_task_waits_on_its_ue_until_its_decision_arrives(tmp_path: Path) -> None:
    cosim, ns3, rows = run_cosim(tmp_path, decider(lambda t: "device", delay_ms=35))
    wakes = {r.t_ns for r in ns3.requests if isinstance(r, Wake)}
    leaves = {t.arrival_ns + 35 * MS for t in cosim.tasks}
    assert leaves <= wakes  # ns-3 pauses where each task leaves
    assert not [r for r in ns3.requests if isinstance(r, Send)]
    for r in rows:
        assert r["status"] == "ok"
        assert f(r, "leave_ms") == f(r, "arrival_ms") + 35
        assert f(r, "queue_ms") == f(r, "start_ms") - f(r, "leave_ms") >= 0
        parts = ("decision_ms", "queue_ms", "exec_ms")
        assert sum(f(r, c) for c in parts) == pytest.approx(f(r, "latency_ms"))


def test_a_decision_due_after_the_end_leaves_the_task_on_its_ue(tmp_path: Path) -> None:
    def target(task: TaskView) -> str:
        return "mec" if task.imsi == 1 else "device"

    # The tasks of 1900 ms leave at 2050 ms, after the end (2000 ms).
    cosim, ns3, rows = run_cosim(tmp_path, decider(target, delay_ms=150))
    last = [r for r in rows if r["arrival_ms"] == "1900.000000"]
    assert [r["target"] for r in last] == ["mec", "device"]
    for r in last:
        assert r["status"] == "unfinished"
        assert r["leave_ms"] == r["decision_ms"] == r["start_ms"] == ""
        assert r["ue_total_j"] == r["ue_wait_j"] == r["ue_compute_j"] == ""
    ids = {int(r["task_id"]) for r in last}
    assert not [r for r in ns3.requests if isinstance(r, Send) and r.task_id in ids]
    statuses = {cosim.applied_actions()[int(r["action_id"])].status for r in last}
    assert statuses == {"episode_ended"}
    assert all(cosim.applied_actions()[int(r["action_id"])].t_applied_ns is None for r in last)
    assert {r["status"] for r in rows if f(r, "arrival_ms") < 1800} == {"ok"}


def test_the_agent_sees_the_edge_at_the_arrival(tmp_path: Path) -> None:
    seen: list[tuple[TaskView, EdgeView]] = []
    cosim, _, _ = run_cosim(tmp_path, decider(lambda t: "device", seen=seen))
    assert [t.task_id for t, _ in seen] == list(range(20))  # in task_id order
    cls = cosim.models.task_classes["mobilenetv2-224"]
    for task, view in seen:
        assert view.t_ms == task.arrival_ms
        assert (task.task_class, task.d_in_bytes, task.d_out_bytes, task.deadline_ms) == (
            cls.name,
            cls.d_in_bytes.value,
            cls.d_out_bytes.value,
            None,
        )
    # UE 1's previous task ended 100 ms - 23.7 ms before: its node is idle, nothing waits.
    later = [v for t, v in seen if t.imsi == 1 and t.arrival_ms > 1000]
    assert all(v.ue(1).busy_slots == v.ue(1).queued == 0 for v in later)
    assert all(v.ue(1).backlog_ms == 0 for v in later)


def test_the_same_seed_gives_the_same_decisions(tmp_path: Path) -> None:
    def target(task: TaskView) -> str:
        return ("mec", "cloud", "device")[task.task_id % 3]

    a = run_cosim(tmp_path / "a", decider(target, delay_ms=12.5))
    b = run_cosim(tmp_path / "b", decider(target, delay_ms=12.5))
    assert a[2] == b[2] and a[1].requests == b[1].requests
    assert a[0].applied_actions() == b[0].applied_actions()


def test_a_local_task_that_ns3_never_woke_for_is_a_problem(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    cosim.decide_per_task(decider(lambda t: "device", delay_ms=35))
    cosim.reset(1)
    first = cosim.tasks[0].arrival_ns
    cosim(Pause(1, 105 * MS, "grid", ()))
    cosim(Pause(2, first, "wake", ()))  # task 0 arrives; it is due to leave 35 ms later
    with pytest.raises(EdgeProtocolError, match="task 0 was due to leave its UE at"):
        cosim(Pause(3, first + 50 * MS, "wake", ()))


def test_no_set_placement_with_an_agent_deciding_per_task(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    cosim.decide_per_task(decider(lambda t: "mec"))
    cosim.reset(1)
    cosim(Pause(1, 105 * MS, "grid", ()))
    sent = SentAction(1, "fp", SetPlacement(1, "mec"), Delays(), 1)
    with pytest.raises(ActionError, match=r"agent 'fp' sent SetPlacement.* an agent decides"):
        cosim.place([sent])
    with pytest.raises(ActionError, match="agent 'always-mec' decides where each task runs"):
        decide(Returns("fp", {"actions": [SetPlacement(1, "mec")]}), OBS, 6, cosim, "always-mec")
    with pytest.raises(ActionError, match=r"a PlaceTask is the answer of TaskAgent\.decide_task"):
        decide(Returns("odd", {"actions": [PlaceTask(1, "mec")]}), OBS, 6, cosim)


# -- the runner's side: TaskDecisions ----------------------------------------------------


class Answers(TaskAgent):
    """Answers whatever its ``answer`` param makes of the task."""

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        return self.params["answer"](task)  # type: ignore[no-any-return]


def task_decisions(tmp_path: Path, answer: Callable[[TaskView], Any]) -> TaskDecisions:
    cosim = make_cosim(tmp_path)
    env = EdgeAgenticEnv(ScriptedBackend(), edge=cosim)
    return TaskDecisions(env, ScheduledAgent(Answers("picky", {"answer": answer})), [])


TASK = TaskView(4, 1, "mobilenetv2-224", 150_528, 4_000, None, 1_200.0)


def boom(task: TaskView) -> PlaceTask:
    raise RuntimeError("boom")


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (boom, "agent 'picky' failed for task 4 at t=1200 ms: boom"),
        (
            lambda t: SetPlacement(1, "mec"),
            r"agent 'picky' returned SetPlacement\(.*\) for task 4 at t=1200 ms, which is not "
            r"a PlaceTask",
        ),
        (
            lambda t: PlaceTask(5, "mec"),
            r"for task 4 at t=1200 ms: its task_id is 5, not 4",
        ),
        (
            lambda t: PlaceTask(4, "edge"),
            r"for task 4 at t=1200 ms: target 'edge' is neither 'device' nor a host of "
            r"edge.hosts \(cloud, mec\)",
        ),
    ],
)
def test_a_wrong_answer_names_the_agent_the_task_and_the_instant(
    tmp_path: Path, answer: Callable[[TaskView], Any], message: str
) -> None:
    decisions = task_decisions(tmp_path, answer)
    with pytest.raises(ActionError, match=message):
        decisions(TASK, EdgeView(t_ms=1_200.0, nodes={}))


def test_task_decisions_use_the_newest_observation_and_its_delays(tmp_path: Path) -> None:
    seen: list[Observation] = []

    def answer(task: TaskView) -> PlaceTask:
        return PlaceTask(task.task_id, "mec", delay_ms=2)

    decisions = task_decisions(tmp_path, answer)
    decisions.decision_ms = 5
    decisions.agent.decide_task = lambda task, obs: seen.append(obs) or answer(task)  # type: ignore[method-assign]
    view = EdgeView(t_ms=1_200.0, nodes={})
    first = decisions(TASK, view)  # before any observation: an empty one at t = 0
    decisions.observe(11, Observation(t_ms=1_100, kpm={}, age_ms=10))
    second = decisions(TASK, view)
    assert [(o.t_ms, o.age_ms, o.edge) for o in seen] == [(0, 0.0, view), (1_100, 10, view)]
    assert (first.k, first.action.delay_ms) == (0, 7)
    assert (second.k, second.action.delay_ms, second.delays) == (
        11,
        17,
        Delays(agent_ms=2, observation_ms=10, decision_ms=5, action_ms=0),
    )
    assert [s.action_id for s in decisions.sent] == [1, 2]
    assert (decisions.count, decisions.wall_s > 0) == (2, True)


def test_task_decisions_tell_the_llm_service_which_task_is_decided(tmp_path: Path) -> None:
    from deltasim.llm import CacheMiss

    class Steps:
        def __init__(self) -> None:
            self.at_calls: list[tuple[int, float, int | None]] = []

        def at(self, step: int, t_ms: float, task_id: int | None = None) -> None:
            self.at_calls.append((step, t_ms, task_id))

    def miss(task: TaskView) -> PlaceTask:
        raise CacheMiss("no answer for task 4")

    decisions = task_decisions(tmp_path, lambda t: PlaceTask(t.task_id, "mec"))
    decisions.llm = Steps()  # type: ignore[assignment]
    decisions.observe(11, Observation(t_ms=1_100, kpm={}))
    decisions(TASK, EdgeView(t_ms=1_200.0, nodes={}))
    assert decisions.llm.at_calls == [(11, 1_200.0, 4)]  # type: ignore[attr-defined]
    decisions.agent.params["answer"] = miss
    with pytest.raises(CacheMiss, match="no answer for task 4"):  # not an ActionError
        decisions(TASK, EdgeView(t_ms=1_200.0, nodes={}))


def test_task_decisions_need_a_task_agent(tmp_path: Path) -> None:
    class Odd(NoOpAgent):
        decision_mode = "per_task"

    env = EdgeAgenticEnv(ScriptedBackend(), edge=make_cosim(tmp_path))
    with pytest.raises(TypeError, match="must derive from TaskAgent"):
        TaskDecisions(env, ScheduledAgent(Odd("odd", {})), [])
    with pytest.raises(ValueError, match="needs the edge"):
        TaskDecisions(EdgeAgenticEnv(ScriptedBackend()), ScheduledAgent(AlwaysMec("m", {})), [])


# -- through the runner ------------------------------------------------------------------


class Recorder(TaskAgent):
    """Sends every task to mec and remembers what it saw."""

    seen: ClassVar[list[tuple[TaskView, Observation]]] = []

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        self.seen.append((task, obs))
        return PlaceTask(task.task_id, "mec")


def test_the_runner_runs_an_agent_that_decides_per_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: EdgeScriptedBackend(pause_handler),
    )
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    (configs / "agents" / "recorder.yaml").write_text(
        "schema_version: 1\nname: recorder\nkind: tests.unit.test_per_task:Recorder\n"
    )
    section = {
        **EDGE,
        "tasks": [
            {
                "task_class": "mobilenetv2-224",
                "arrival": {"kind": "periodic", "rate_hz": 10},
                "ues": [1, 2],
            }
        ],
    }
    path = experiment(
        tmp_path,
        section,
        agents=[{"ref": "recorder", "decision_ms": 5}],
        degradations=[
            {"ref": "obs-delay", "params": {"delay_ms": 10}},
            {"ref": "action-delay", "params": {"delay_ms": 20}},
        ],
    )
    Recorder.seen.clear()
    resolved = load_experiment(path, configs_dir=configs)
    run_dir = runner.run_experiment(resolved, output_root=tmp_path / "runs")
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert row["status"] == "ok"
    episode = run_dir / "seed-0001"
    with (episode / ACTIONS.file).open() as fh:
        actions = list(csv.DictReader(fh))
    with (episode / TASKS.file).open() as fh:
        tasks = list(csv.DictReader(fh))
    assert len(actions) == len(tasks) == 20
    waits: dict[str, list[str]] = {}
    for a, t in zip(actions, tasks, strict=True):
        assert (a["type"], a["agent"], a["target"], a["task_id"]) == (
            "PlaceTask",
            "recorder",
            "mec",
            t["task_id"],
        )
        # The tasks of both UEs arrive together: the agent takes the second 5 ms after it
        # reached it, when its decision of the first ends (ADR-0003, decision 2).
        wait = a["agent_wait_ms"]
        waits.setdefault(t["arrival_ms"], []).append(wait)
        assert wait in ("0", "5") and f(t, "agent_wait_ms") == int(wait)
        assert (a["obs_delay_ms"], a["decision_ms"], a["action_delay_ms"]) == ("10", "5", "20")
        assert a["delay_ms"] == str(35 + int(wait))
        assert a["imsi"] == a["t_obs_ms"] == ""
        assert (a["t_dec_ms"], a["status"]) == (t["arrival_ms"], "applied")
        assert a["t_apply_ms"] == a["t_applied_ms"] == t["leave_ms"]
        assert f(t, "decision_ms") == 35 and t["action_id"] == a["action_id"]
        assert f(t, "leave_ms") == f(t, "arrival_ms") + int(wait) + 35
        # Decided on the newest observation: the step of the last grid pause before it.
        assert int(a["k"]) == (int(f(t, "arrival_ms")) - 5) // 100
    with (episode / "ns3" / "edge_transfers.csv").open() as fh:
        ups = {r["task_id"]: r for r in csv.DictReader(fh) if r["direction"] == "up"}
    assert all(int(ups[t["task_id"]]["t_start_ns"]) == f(t, "leave_ms") * MS for t in tasks)
    assert all(w == ["0", "5"] for w in waits.values()) and len(waits) == 10
    assert len(Recorder.seen) == 20
    for task, obs in Recorder.seen:
        assert obs.edge is not None and obs.edge.t_ms == task.arrival_ms
        assert obs.t_ms == (int(task.arrival_ms) - 5) // 100 * 100 and obs.age_ms == 10
    info = json.loads((episode / "episode.json").read_text())
    assert info["task_decisions"] == 20 and info["wall_task_decisions_s"] >= 0
    with (episode / STEPS.file).open() as fh:
        steps = list(csv.DictReader(fh))
    assert all(float(s["wall_backend_s"]) >= 0 for s in steps)


def test_the_runner_stops_at_a_set_placement_beside_a_per_task_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: EdgeScriptedBackend(pause_handler),
    )
    configs = configs_with_task_agents(tmp_path, "always-mec")
    path = experiment(tmp_path, EDGE, agents=[{"ref": "fixed-placement"}, {"ref": "always-mec"}])
    resolved = load_experiment(path, configs_dir=configs)
    run_dir = runner.run_experiment(resolved, output_root=tmp_path / "runs")
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert row["status"].startswith("error: ActionError: agent 'fixed-placement' at t=100 ms")
    info = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert "agent 'always-mec' decides where each task runs" in info["error"]


def test_littles_law_holds_when_tasks_wait_for_their_decision(tmp_path: Path) -> None:
    _, _, tasks = run_cosim(tmp_path, decider(lambda t: "device", delay_ms=35))
    rows = [r for r in state_rows(tmp_path) if r["node"] == "ue-1"]
    t_last = f(rows[-1], "t_ms")
    area, before = 0.0, 0.0
    for r in rows:
        area += f(r, "in_system_mean") * (f(r, "t_ms") - before)
        before = f(r, "t_ms")
    # The node holds a task from when it leaves the wait for its decision.
    spent = sum(
        max(0.0, min(f(t, "end_ms"), t_last) - min(f(t, "leave_ms"), t_last))
        for t in tasks
        if t["imsi"] == "1"
    )
    assert area == pytest.approx(spent) and area > 0
