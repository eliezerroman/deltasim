# SPDX-License-Identifier: GPL-2.0-or-later
"""Δ of each decision (F3): from the tokens, on a node's queue, with d_obs, per UE.

The co-simulation runs against the scripted ns-3 of test_cosim (uploads take
30 ms, downloads 10 ms, MobileNetV2 tasks at UEs 1 and 2 every 100 ms from
1000 ms). The agents' LLM calls are pushed by the test, as the LLM service
records them, so the expected instants can be worked out by hand.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from deltasim.agents import NoOpAgent, TaskAgent
from deltasim.config.llm import ResolvedLlmProfile
from deltasim.decisions import DecisionCost, Decisions, instance_seed, write_decisions
from deltasim.edge.cosim import EdgeCoSim
from deltasim.edge.loader import load_device_profile
from deltasim.env import EdgeAgenticEnv
from deltasim.llm.service import LlmCall
from deltasim.outputs.schema import DECISIONS, TASKS
from deltasim.runner import TaskDecisions
from deltasim.timing import ScheduledAgent, SentAction
from deltasim.types import (
    Action,
    ActionError,
    Observation,
    PlaceTask,
    SetLteSplit,
    SetPlacement,
    TaskView,
)
from tests.conftest import CONFIGS
from tests.unit.edge_helpers import v
from tests.unit.test_cosim import MS, FakeNs3, make_cosim
from tests.unit.test_runner import ScriptedBackend

MODEL = "models/Qwen3-1.7B-Q4_K_M.gguf"


class Calls:
    """Stands for the LLM service: the calls each agent made, taken by each decision."""

    def __init__(self) -> None:
        self.pending: dict[str, list[LlmCall]] = {}

    def push(self, agent: str, n_in: int, n_out: int, file: str = MODEL, **kw: Any) -> None:
        call = LlmCall("m", file, n_in, n_out, kw.get("hit", True), kw.get("invalid"))
        self.pending.setdefault(agent, []).append(call)

    def take_calls(self, agent: str) -> list[LlmCall]:
        return self.pending.pop(agent, [])

    def at(self, *args: Any) -> None:
        pass


def cost(device: str = "xeon-e5645", **changes: Any) -> DecisionCost:
    """A measured profile: no t_0, 10 000 tokens/s in, 1 000 tokens/s out."""
    profile: dict[str, Any] = {
        "schema_version": 1,
        "name": "fast",
        "type": "llm",
        "mode": "measured",
        "model": {"file": MODEL},
        "device": device,
        "t0_ms": v(0),
        "prefill_tokens_per_s": v(10_000),
        "decode_tokens_per_s": v(1_000),
        **changes,
    }
    dev = load_device_profile(CONFIGS / "profiles" / f"{device}.yaml")
    return DecisionCost(
        ResolvedLlmProfile(profile=profile, device=dev.model_dump(mode="json"), weights_bytes=1)
    )


Plan = Callable[[int], Sequence[Action]]


def run_grid(
    tmp_path: Path,
    plan: Plan,
    calls: Callable[[int, Calls], None],
    *,
    age_ms: float = 0.0,
    runs_on: str | None = "mec",
    profile: DecisionCost | None = None,
) -> tuple[EdgeCoSim, Decisions, list[SentAction], FakeNs3]:
    """A policy agent deciding at every step: ``plan(k)`` its actions, ``calls`` its LLM calls."""
    cosim = make_cosim(tmp_path)
    env = EdgeAgenticEnv(ScriptedBackend(), edge=cosim)
    llm = Calls()
    sent: list[SentAction] = []
    decisions = Decisions(env, sent, llm, 100)  # type: ignore[arg-type]
    agent = ScheduledAgent(NoOpAgent("rapp", {}), cost=profile or cost(), runs_on=runs_on)
    ns3 = FakeNs3(cosim, tmp_path)
    cosim.reset(1)
    for k, _ in ns3.drive():
        decisions.begin("rapp")
        calls(k, llm)
        now = decisions.grid(k, Observation(t_ms=k * 100, kpm={}, age_ms=age_ms), agent, plan(k), 0)
        sent += now
        placements = [x for x in now if isinstance(x.action, SetPlacement)]
        if placements:
            cosim.place(placements)  # as EdgeAgenticEnv.step does
    return cosim, decisions, sent, ns3


def to_mec_then(k: int) -> list[Action]:
    """Every UE's tasks to mec from step 1; at step 10 UE 1's go to the device."""
    if k == 1:
        return [SetPlacement(1, "mec"), SetPlacement(2, "mec")]
    return [SetPlacement(1, "device")] if k == 10 else []


def at_step_10(k: int, llm: Calls) -> None:
    if k == 10:
        llm.push("rapp", 200, 20)  # 20 ms of prefill and 20 ms of decode


def rows(folder: Path, name: str) -> list[dict[str, str]]:
    with (folder / name).open() as fh:
        return list(csv.DictReader(fh))


def ms(row: dict[str, str], column: str) -> float:
    return float(row[column])


# -- a policy agent on a host --------------------------------------------------------


def test_without_d_obs_the_inference_enters_at_t_dec_and_tasks_wait(tmp_path: Path) -> None:
    cosim, decisions, sent, _ = run_grid(tmp_path, to_mec_then, at_step_10)
    d = decisions.rows[9]
    assert (d.k, d.t_dec_ns, d.t_enter_ns, d.start_ns, d.end_ns) == (
        10,
        1005 * MS,
        1005 * MS,
        1005 * MS,
        1045 * MS,
    )
    assert d.cost is not None and (d.cost.prefill_ns, d.cost.decode_ns) == (20 * MS, 20 * MS)
    assert d.decision_ns == 40 * MS
    # The tasks of 1000 ms reach mec at 1030 ms: one takes the free slot, one waits for the job.
    cosim.finish(tmp_path, tmp_path)
    first = [r for r in rows(tmp_path, TASKS.file) if r["arrival_ms"] == "1000.000000"]
    assert sorted(ms(r, "queue_ms") for r in first) == pytest.approx([0, 15])
    # Its SetPlacement takes effect after Δ: UE 1's tasks run on the device from 1100 ms.
    (split,) = [s for s in sent if s.decision_id == d.decision_id]
    assert split.delays.decision_ms == 40 and split.action.delay_ms == 40
    applied = cosim.applied_actions()[split.action_id]
    assert (applied.t_dec_ns, applied.t_apply_ns) == (1005 * MS, 1045 * MS)
    targets = {r["arrival_ms"]: r["target"] for r in rows(tmp_path, TASKS.file) if r["imsi"] == "1"}
    assert (targets["1000.000000"], targets["1100.000000"]) == ("mec", "device")


def test_a_decision_without_calls_takes_no_time_and_no_slot(tmp_path: Path) -> None:
    cosim, decisions, sent, _ = run_grid(tmp_path, to_mec_then, at_step_10)
    others = [d for d in decisions.rows if d.k != 10]
    assert {d.decision_ns for d in others} == {0}
    assert all(d.cost is not None and d.cost.exec_ns == 0 for d in others)
    assert [s.delays.decision_ms for s in sent if s.k == 1] == [0, 0]
    jobs = cosim.sim.nodes["mec"].inferences
    assert [(j.job_id, j.start_ns, j.end_ns) for j in jobs] == [(10, 1005 * MS, 1045 * MS)]


def test_with_d_obs_a_task_that_arrives_meanwhile_goes_first(tmp_path: Path) -> None:
    """d_obs = 30 ms: the inference enters at 1035 ms, after the tasks took both slots at 1030."""
    cosim, decisions, sent, ns3 = run_grid(tmp_path, to_mec_then, at_step_10, age_ms=30)
    d = decisions.rows[9]
    exec_ns = cosim.sim.nodes["mec"].cost(cosim.models.task_classes["mobilenetv2-224"]).exec_ns
    assert d.t_enter_ns == 1035 * MS
    assert d.start_ns == 1030 * MS + exec_ns  # behind both tasks
    assert d.end_ns == d.start_ns + 40 * MS
    assert d.decision_ns == d.end_ns - 1035 * MS
    assert 1035 * MS in {p.t_ns for p in ns3.pauses if p.reason == "wake"}
    cosim.finish(tmp_path, tmp_path)
    first = [r for r in rows(tmp_path, TASKS.file) if r["arrival_ms"] == "1000.000000"]
    assert [ms(r, "queue_ms") for r in first] == [0, 0]  # the job did not hold them back
    # Sent from the pause at 1035 ms; its delay still counts from t_dec.
    (split,) = [s for s in sent if s.decision_id == d.decision_id]
    assert split.delays.observation_ms == 30
    assert split.delays.decision_ms == pytest.approx(d.decision_ns / MS)
    applied = cosim.applied_actions()[split.action_id]
    assert applied.t_dec_ns == 1005 * MS
    assert applied.t_apply_ns == 1005 * MS + 30 * MS + d.decision_ns
    # The SetPlacements of step 1 were sent at 135 ms too, with Δ = 0.
    assert [s.delays.decision_ms for s in sent if s.k == 1] == [0, 0]


def test_without_runs_on_there_is_no_queue(tmp_path: Path) -> None:
    cosim, decisions, _, _ = run_grid(tmp_path, to_mec_then, at_step_10, runs_on=None, age_ms=30)
    d = decisions.rows[9]
    assert (d.node, d.start_ns, d.decision_ns) == (None, 1035 * MS, 40 * MS)
    assert cosim.sim.nodes["mec"].inferences == []
    assert d.row()["energy_j"] == f"{68.45 * 0.040:.9g}"  # p_i of the profile's device x Δ_inf


def test_a_split_decided_late_on_a_node_stops_the_episode(tmp_path: Path) -> None:
    with pytest.raises(ActionError, match=r"returned SetLteSplit\(.*\), but it runs on 'mec' and"):
        run_grid(tmp_path, lambda k: [SetLteSplit(1, 0.5)], at_step_10, age_ms=10)
    # without d_obs it is sent at the grid pause, as always
    (tmp_path / "2").mkdir()
    _, _, sent, _ = run_grid(tmp_path / "2", lambda k: [SetLteSplit(1, 0.5)], at_step_10)
    assert len(sent) == 19


def test_an_overlap_stops_the_episode(tmp_path: Path) -> None:
    def slow(k: int, llm: Calls) -> None:
        if k in (10, 11):
            llm.push("rapp", 100, 200)  # 210 ms: still deciding at the next step

    message = (
        "agent 'rapp' is still deciding (decision 10, at step 10 (t=1005 ms), until t=1215 ms) "
        "when its decision at step 11 (t=1105 ms) starts, at t=1105 ms. An agent busy when its "
        "next decision starts is not modelled yet (ADR-0003, decision 2)"
    )
    with pytest.raises(ActionError, match=re.escape(message)):
        run_grid(tmp_path, lambda k: [], slow)


def test_a_call_to_another_model_stops_the_episode(tmp_path: Path) -> None:
    def other(k: int, llm: Calls) -> None:
        llm.push("rapp", 10, 1, file="models/Qwen3-8B-Q4_K_M.gguf")

    with pytest.raises(
        ActionError,
        match=r"agent 'rapp' at step 1 \(t=105 ms\) asked model 'm' "
        r"\(models/Qwen3-8B-Q4_K_M.gguf\), but its LLM profile 'fast' is for "
        r"models/Qwen3-1.7B-Q4_K_M.gguf",
    ):
        run_grid(tmp_path, lambda k: [], other)


def test_a_decision_whose_observation_comes_after_the_end_sends_nothing(tmp_path: Path) -> None:
    _, decisions, sent, _ = run_grid(
        tmp_path, lambda k: [SetPlacement(1, "mec")], at_step_10, age_ms=150
    )
    late = [d for d in decisions.rows if d.t_enter_ns >= 2000 * MS]
    assert [d.k for d in late] == [19]  # 1905 + 150 ms
    assert late[0].status == "episode_ended" and late[0].end_ns is None
    assert late[0].row()["decision_ms"] == "" and late[0].actions == 0
    assert {s.k for s in sent} == set(range(1, 19))


def test_invalid_answers_and_calls_outside_the_fit_are_marked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def calls(k: int, llm: Calls) -> None:
        if k in (3, 5):
            llm.push("rapp", 10, 1, invalid="length", hit=False)

    profile = cost(fitted_n_in=[100, 500], fitted_n_out=[5, 50])
    _, decisions, _, _ = run_grid(tmp_path, lambda k: [], calls, profile=profile)
    marked = {d.k: d.row() for d in decisions.rows if d.outside_fit}
    assert sorted(marked) == [3, 5]
    assert marked[3]["status"] == "invalid" and marked[3]["reason"] == "call 1: length"
    assert (marked[3]["cache_hits"], marked[3]["cache_misses"]) == (0, 1)
    err = capsys.readouterr().err
    assert err.count("outside the range its LLM profile 'fast' was fitted on") == 1
    assert "(100-500 tokens in and 5-50 tokens out)" in err
    assert decisions.outside_fit == 2


def test_decisions_csv_has_a_row_per_decision(tmp_path: Path) -> None:
    _, decisions, _, _ = run_grid(tmp_path, to_mec_then, at_step_10)
    write_decisions(decisions.rows, tmp_path / DECISIONS.file)
    table = rows(tmp_path, DECISIONS.file)
    assert list(table[0]) == DECISIONS.header
    assert [int(r["decision_id"]) for r in table] == list(range(1, 20))
    r = table[9]
    assert (r["node"], r["t_dec_ms"], r["t_enter_ms"], r["start_ms"], r["end_ms"]) == (
        "mec",
        "1005.000000",
        "1005.000000",
        "1005.000000",
        "1045.000000",
    )
    assert (r["queue_ms"], r["t0_ms"], r["prefill_ms"], r["decode_ms"], r["decision_ms"]) == (
        "0.000000",
        "0.000000",
        "20.000000",
        "20.000000",
        "40.000000",
    )
    assert (r["calls"], r["n_in"], r["n_out"], r["actions"], r["status"]) == (
        "1",
        "200",
        "20",
        "1",
        "ok",
    )
    assert r["obs_age_ms"] == "45.000000"  # the reports of 1000 ms, at the end (1045 ms)
    assert decisions.summary() == {"decisions": 19, "decision_mean_ms": round(40 / 19, 6)}


# -- per task ---------------------------------------------------------------------


class Local(TaskAgent):
    """Runs every task where it arose; asks the LLM once per task (pushed by the test)."""

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        self.params["llm"].push(self.name, 100, 5)  # 10 ms + 5 ms
        self.params["seen"].append((id(self), task.imsi))
        return PlaceTask(task.task_id, self.params.get("target", "device"))


def run_per_task(
    tmp_path: Path, runs_on: str, *, age_ms: float = 0.0, target: str = "device"
) -> tuple[EdgeCoSim, Decisions, list[tuple[int, int]]]:
    cosim = make_cosim(tmp_path)
    env = EdgeAgenticEnv(ScriptedBackend(), edge=cosim)
    llm, seen = Calls(), []
    sent: list[SentAction] = []
    decisions = Decisions(env, sent, llm, 100)  # type: ignore[arg-type]
    params = {"llm": llm, "seen": seen, "target": target}
    device = runs_on == "device"
    scheduled = ScheduledAgent(
        Local("ue-agent", params),
        cost=cost("jetson-nano-tensorrt", power_w=v(4.0)) if device else cost(),
        runs_on=runs_on,
        instances={i: Local("ue-agent", params) for i in (1, 2)} if device else {},
    )
    tasks = TaskDecisions(env, scheduled, sent, llm, decisions)  # type: ignore[arg-type]
    tasks.observe(1, Observation(t_ms=900, kpm={}, age_ms=age_ms))
    cosim.decide_per_task(tasks)
    FakeNs3(cosim, tmp_path).run()
    outcome = cosim.finish(tmp_path, tmp_path)
    assert outcome.problems == []
    return cosim, decisions, seen


def test_on_the_device_each_ue_has_its_instance_and_its_queue(tmp_path: Path) -> None:
    cosim, decisions, seen = run_per_task(tmp_path, "device")
    by_instance: dict[int, set[int]] = {}
    for instance, imsi in seen:
        by_instance.setdefault(instance, set()).add(imsi)
    assert sorted(by_instance.values(), key=min) == [{1}, {2}]  # one instance per UE
    for d in decisions.rows:
        assert d.node == f"ue-{d.imsi}"
        assert (d.t_enter_ns, d.decision_ns) == (d.t_dec_ns, 15 * MS)
    jobs = cosim.sim.nodes["ue-1"].inferences
    assert len(jobs) == 10 and jobs[0].incremental_energy_j == pytest.approx((4.0 - 1.391) * 0.015)
    # Each task leaves when its decision ends and runs on its UE, after the inference.
    for r in rows(tmp_path, TASKS.file):
        assert (ms(r, "decision_ms"), ms(r, "queue_ms")) == pytest.approx((15, 0))
    state = [r for r in rows(tmp_path, "edge_state.csv") if r["node"] == "ue-1"]
    # the last row is at 1905 ms, 5 ms into the last of the ten jobs (1900-1915 ms)
    expected = (9 * 0.015 + 0.005) * (4.0 - 1.391)
    assert float(state[-1]["inference_energy_j"]) == pytest.approx(expected)


def test_on_the_device_with_d_obs_the_inference_enters_late(tmp_path: Path) -> None:
    _, decisions, _ = run_per_task(tmp_path, "device", age_ms=10)
    for d in decisions.rows:
        assert d.t_enter_ns == d.t_dec_ns + 10 * MS
        assert d.start_ns == d.t_enter_ns and d.decision_ns == 15 * MS
    for r in rows(tmp_path, TASKS.file):
        assert ms(r, "leave_ms") == pytest.approx(ms(r, "arrival_ms") + 25)  # d_obs + Δ
        assert r["status"] == "ok"


def test_one_agent_on_a_host_is_busy_when_two_tasks_arrive_together(tmp_path: Path) -> None:
    with pytest.raises(ActionError, match=r"agent 'ue-agent' is still deciding .* for task 0"):
        run_per_task(tmp_path, "mec", target="mec")


def test_instances_have_their_own_seeds() -> None:
    seeds = {instance_seed(1, "ue-agent", imsi) for imsi in range(1, 51)}
    assert len(seeds) == 50 and all(0 <= s < 2**31 for s in seeds)
    assert instance_seed(1, "ue-agent", 3) == instance_seed(1, "ue-agent", 3)
    assert instance_seed(2, "ue-agent", 3) != instance_seed(1, "ue-agent", 3)
