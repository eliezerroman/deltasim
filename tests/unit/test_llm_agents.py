# SPDX-License-Identifier: GPL-2.0-or-later
"""The LLM agents (F3, PR 6): the rApp's two actions and the device agent.

Their questions, the second check of an answer, the outcome after the
fallback, the actions and the distance between two outcomes. The answers
come from the fake server's function, without HTTP, through the same
LlmAnswer the LLM service builds.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from deltasim.agents.llm import NO_THINKING, AsksLlm, Question
from deltasim.agents.llm_device import LlmDevice
from deltasim.agents.llm_rapp import LlmRapp, Policy, node_table
from deltasim.config.prompt import ResolvedPrompt
from deltasim.degradations.base import derive_seed
from deltasim.llm import LlmAnswer
from deltasim.llm.answer import Check
from deltasim.llm.service import build_request
from deltasim.types import (
    EdgeView,
    LteMetrics,
    NodeView,
    NrMetrics,
    Observation,
    PdcpMetrics,
    SetLteSplit,
    SetPlacement,
    TaskView,
    UeReport,
)
from tests.llm_server import answer_for

PROMPT = ResolvedPrompt(
    name="p",
    sha256="0" * 64,
    system="sys",
    user="{t_ms} {ue_table}",
    max_tokens=64,
    sampling={"temperature": 0.7},
)


class FakeLlm:
    """Stands for AgentLlm: answers as the fake server does and records each request."""

    def __init__(self, step: int = 1, content: str | None = None) -> None:
        self.step = step
        self.content = content
        self.requests: list[dict[str, Any]] = []

    @property
    def logged_at(self) -> tuple[int, float, int | None]:
        return (self.step, 0.0, None)

    def chat(
        self,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        seed: int,
        max_tokens: int,
        schema: Mapping[str, Any] | None = None,
        sampling: Mapping[str, Any] | None = None,
        extra: Mapping[str, Any] | None = None,
        check: Check | None = None,
    ) -> LlmAnswer:
        body = build_request(
            model,
            messages,
            seed=seed,
            max_tokens=max_tokens,
            schema=schema,
            sampling=sampling,
            extra=extra,
        )
        self.requests.append(body)
        response = answer_for(body)
        if self.content is not None:
            response["choices"][0]["message"]["content"] = self.content
        return LlmAnswer.from_response(
            model, "k", response, json_expected=schema is not None, from_cache=True, check=check
        )


def ue(imsi: int, sinr: float = 20.0) -> UeReport:
    return UeReport(
        imsi=imsi,
        t_ms=100,
        nr=NrMetrics(sinr_db=sinr, buffer_bytes=1500),
        lte=LteMetrics(sinr_db=sinr - 5),
        pdcp=PdcpMetrics(tx_mbps=12.345, lte_packets=10, nr_packets=30, delay_ms=4.5),
    )


def node(name: str, kind: str = "host", **kw: Any) -> NodeView:
    values: dict[str, Any] = {
        "slots": 2,
        "busy_slots": 1,
        "queued": 0,
        "backlog_ms": 0.0,
        "exec_ms": {"job": 12.0},
    }
    values.update(kw)
    return NodeView(name=name, kind=kind, **values)  # type: ignore[arg-type]


EDGE = EdgeView(
    t_ms=205.0,
    nodes={
        "ue-2": node("ue-2", "ue", slots=1, busy_slots=0, exec_ms={"job": 80.0}, soc=0.9),
        "ue-1": node("ue-1", "ue", slots=1, busy_slots=1, queued=2, backlog_ms=40.0),
        "mec": node("mec"),
        "cloud": node("cloud", backlog_ms=3.25),
    },
)


def obs(*imsis: int, t_ms: int = 200, edge: EdgeView | None = None) -> Observation:
    return Observation(t_ms=t_ms, kpm={}, ues={i: ue(i) for i in imsis}, edge=edge)


def rapp(action: str = "split", llm: FakeLlm | None = None, seed: int = 7) -> LlmRapp:
    agent = LlmRapp("rapp", {"model": "m", "prompt": "p", "action": action}, PROMPT)
    agent.reset(seed)
    agent.use_llm(llm or FakeLlm())  # type: ignore[arg-type]
    return agent


# -- params ------------------------------------------------------------------------------


def test_the_params_of_an_llm_agent_are_checked() -> None:
    assert LlmRapp.check_params({"model": "m", "prompt": "rapp-split", "action": "split"}) == []
    problems = LlmRapp.check_params({"model": "", "prompt": "Not A Slug", "x": 1})
    assert problems == [
        "x: unknown; expected model, prompt, action",
        "model: '' must be the name of a model of llm.models",
        "prompt: 'Not A Slug' must name a file of configs/prompts/, e.g. rapp-split",
        "action: None must be one of split, placement",
    ]
    assert LlmDevice.check_params({"model": "m", "prompt": "device", "action": "split"}) == [
        "action: unknown; expected model, prompt"
    ]


def test_each_action_has_its_fields_and_only_placement_needs_the_edge() -> None:
    split = {"action": "split"}
    placement = {"action": "placement"}
    assert LlmRapp.fields_for(split) == {"t_ms", "ue_table"}
    assert LlmRapp.fields_for(placement) == {"t_ms", "ue_table", "node_table"}
    assert (LlmRapp.needs_edge(split), LlmRapp.needs_edge(placement)) == (False, True)


# -- the rApp's split ----------------------------------------------------------------------


def test_the_split_question_is_a_table_of_the_ues_and_a_bounded_list() -> None:
    agent = rapp()
    q = agent.question(obs(2, 1), agent.context(obs(2, 1), 3))
    assert q is not None
    assert q.order == (1, 2) and q.key == "k-3"
    assert q.fields["t_ms"] == "200"
    assert q.fields["ue_table"].splitlines() == [
        "imsi,nr_sinr_db,nr_buffer_bytes,lte_sinr_db,pdcp_mbps,pdcp_delay_ms,"
        "lte_packets,nr_packets,lte_fraction",
        "1,20.0,1500,15.0,12.35,4.50,10,30,0.50",
        "2,20.0,1500,15.0,12.35,4.50,10,30,0.50",
    ]
    array = q.schema["properties"]["lte_fraction"]
    assert (array["minItems"], array["maxItems"]) == (2, 2)
    assert array["items"] == {"type": "number", "minimum": 0, "maximum": 1}
    assert q.schema["required"] == ["lte_fraction"]


def test_nothing_is_asked_without_ues() -> None:
    agent = rapp()
    assert agent.question(obs(), agent.context(obs(), 1)) is None
    assert agent.decide(obs()) == [] and agent.asked is None


def test_the_seed_comes_from_the_step_not_from_a_count_of_decisions() -> None:
    agent = rapp(seed=7)
    q3 = agent.question(obs(1), agent.context(obs(1), 3))
    assert q3 is not None
    assert q3.seed == derive_seed(7, "rapp/k-3") % (1 << 31)
    agent.question(obs(1), agent.context(obs(1), 4))  # another decision in between
    again = agent.question(obs(1), agent.context(obs(1), 3))
    assert again is not None and again.seed == q3.seed
    other = rapp(seed=8).question(obs(1), Policy(3, {}))
    assert other is not None and other.seed != q3.seed


def test_a_decision_asks_with_the_prompt_and_without_thinking() -> None:
    llm = FakeLlm(step=5)
    agent = rapp(llm=llm)
    agent.decide(obs(1, 2))
    (body,) = llm.requests
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["messages"][1]["content"].startswith("200 imsi,nr_sinr_db")
    assert body["max_tokens"] == 64 and body["temperature"] == 0.7
    assert body["chat_template_kwargs"] == NO_THINKING["chat_template_kwargs"]
    assert body["seed"] == agent.seed_for("k-5")
    assert agent.asked is not None and agent.asked.question.key == "k-5"


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        ({"lte_fraction": [0.2, 0.8]}, None),
        ({"lte_fraction": [0, 1]}, None),
        ({"lte_fraction": [0.2]}, "1 values for 2 UEs, not one value per UE"),
        ({"lte_fraction": [0.2, 1.5]}, "1.5 is not a fraction between 0 and 1"),
        ({"lte_fraction": [0.2, True]}, "True is not a fraction between 0 and 1"),
        ({"lte_fraction": "0.2"}, "not the schema: no list 'lte_fraction'"),
        ([0.2, 0.8], "not the schema: no list 'lte_fraction'"),
    ],
)
def test_a_split_answer_is_checked_again(data: Any, problem: str | None) -> None:
    agent = rapp()
    q = agent.question(obs(1, 2), Policy(1, {}))
    assert q is not None
    assert agent.problem(q, data) == problem


def test_the_rapp_sends_only_the_splits_that_change() -> None:
    agent = rapp()
    q = agent.question(obs(1, 2, 3), agent.context(obs(1, 2, 3), 1))
    assert q is not None
    outcome = agent.read(q, {"lte_fraction": [0.5, 0.2, 1.0]})
    assert outcome == {1: 0.5, 2: 0.2, 3: 1.0}
    assert agent.actions(q, outcome) == [SetLteSplit(2, 0.2), SetLteSplit(3, 1.0)]
    assert agent.policy == {2: 0.2, 3: 1.0}
    # The next question shows the policy in force, and the same answer sends nothing.
    q2 = agent.question(obs(1, 2, 3), agent.context(obs(1, 2, 3), 2))
    assert q2 is not None
    assert [r.split(",")[-1] for r in q2.fields["ue_table"].splitlines()[1:]] == [
        "0.50",
        "0.20",
        "1.00",
    ]
    assert agent.actions(q2, agent.read(q2, {"lte_fraction": [0.5, 0.2, 1.0]})) == []


def test_an_invalid_answer_keeps_the_policy_in_force() -> None:
    agent = rapp(llm=FakeLlm(content='{"lte_fraction": [0.1]}'))
    agent.policy = {1: 0.3}
    assert agent.decide(obs(1, 2)) == []
    assert agent.asked is not None
    assert agent.asked.answer.invalid == "1 values for 2 UEs, not one value per UE"
    assert agent.asked.outcome == {1: 0.3, 2: 0.5}  # the fallback: what is in force


def test_the_split_distance_is_the_mean_absolute_difference() -> None:
    agent = rapp()
    assert agent.distance({1: 0.5, 2: 0.2}, {1: 0.5, 2: 0.2}) == 0
    assert agent.distance({1: 0.5, 2: 0.2}, {1: 0.0, 2: 0.4}) == pytest.approx(0.35)
    assert agent.distance({1: 0.5}, {1: 0.5, 2: 0.0}) == pytest.approx(0.25)  # 2: 0.5 in force


# -- the rApp's placement ------------------------------------------------------------------


def test_the_placement_question_has_the_ues_the_nodes_and_the_targets() -> None:
    agent = rapp("placement")
    o = obs(1, 2, edge=EDGE)
    q = agent.question(o, agent.context(o, 2))
    assert q is not None
    assert q.fields["ue_table"].splitlines() == [
        "imsi,node,nr_sinr_db,lte_sinr_db,pdcp_mbps,target",
        "1,ue-1,20.0,15.0,12.35,device",
        "2,ue-2,20.0,15.0,12.35,device",
    ]
    assert q.fields["node_table"] == node_table(EDGE)
    assert node_table(EDGE).splitlines() == [
        "node,slots,busy,queued,wait_ms,exec_ms_job,soc,available",
        "ue-1,1,1,2,40.0,12.0,,yes",
        "ue-2,1,0,0,0.0,80.0,0.90,yes",
        "cloud,2,1,0,3.2,12.0,,yes",
        "mec,2,1,0,0.0,12.0,,yes",
    ]
    items = q.schema["properties"]["target"]["items"]
    assert items == {"type": "string", "enum": ["device", "cloud", "mec"]}
    assert agent.problem(q, {"target": ["mec", "gpu"]}) == (
        "target 'gpu' is not a node (device, cloud, mec)"
    )
    outcome = agent.read(q, {"target": ["mec", "device"]})
    assert agent.actions(q, outcome) == [SetPlacement(1, "mec")]
    assert agent.distance({1: "mec", 2: "device"}, {1: "mec", 2: "cloud"}) == 0.5


def test_before_its_first_action_the_policy_is_the_edge_initial_target() -> None:
    agent = rapp("placement")
    edge = EdgeView(t_ms=EDGE.t_ms, nodes=EDGE.nodes, initial_target="mec")
    o = obs(1, 2, edge=edge)
    q = agent.question(o, agent.context(o, 2))
    assert q is not None
    assert [row.rsplit(",", 1)[1] for row in q.fields["ue_table"].splitlines()[1:]] == [
        "mec",
        "mec",
    ]
    # keeping a UE where it is sends nothing; moving it to the device does
    assert agent.actions(q, agent.read(q, {"target": ["mec", "device"]})) == [
        SetPlacement(2, "device")
    ]
    assert agent.fallback(q) == {1: "mec", 2: "mec"}


def test_placement_asks_nothing_before_the_edge() -> None:
    agent = rapp("placement")
    assert agent.question(obs(1), Policy(1, {})) is None


# -- the device agent ----------------------------------------------------------------------

TASK = TaskView(
    task_id=17,
    imsi=1,
    task_class="job",
    d_in_bytes=150_528,
    d_out_bytes=4_000,
    deadline_ms=None,
    arrival_ms=205.0,
)


def device(llm: FakeLlm | None = None) -> LlmDevice:
    prompt = PROMPT.model_copy(update={"user": "{task_id} {node_table}"})
    agent = LlmDevice("dev", {"model": "m", "prompt": "device"}, prompt)
    agent.reset(3)
    agent.use_llm(llm or FakeLlm())  # type: ignore[arg-type]
    return agent


def test_the_device_question_has_the_task_its_radio_and_its_targets() -> None:
    agent = device()
    q = agent.question(obs(1, edge=EDGE), TASK)
    assert q.key == "task-17" and q.seed == derive_seed(3, "dev/task-17") % (1 << 31)
    assert {k: q.fields[k] for k in ("t_ms", "task_id", "deadline", "nr_sinr_db", "pdcp_mbps")} == {
        "t_ms": "205",
        "task_id": "17",
        "deadline": "none",
        "nr_sinr_db": "20.0",
        "pdcp_mbps": "12.35",
    }
    assert q.fields["node_table"].splitlines() == [
        "node,slots,busy,queued,wait_ms,exec_ms",
        "device,1,1,2,40.0,12.0",
        "cloud,2,1,0,3.2,12.0",
        "mec,2,1,0,0.0,12.0",
    ]
    assert q.schema["properties"]["target"]["enum"] == ["device", "cloud", "mec"]
    before = agent.question(obs(edge=EDGE), TASK)  # no report of the UE yet
    assert before.fields["nr_sinr_db"] == "unknown"


def test_the_device_agent_places_the_task_or_falls_back_to_the_device() -> None:
    agent = device()
    placed = agent.decide_task(TASK, obs(1, edge=EDGE))
    assert placed.task_id == 17 and placed.target in ("device", "cloud", "mec")
    assert agent.asked is not None and agent.asked.outcome == placed.target
    wrong = device(FakeLlm(content='{"target": "gpu"}'))
    assert wrong.decide_task(TASK, obs(1, edge=EDGE)).target == "device"
    assert wrong.asked is not None
    assert wrong.asked.answer.invalid == "target 'gpu' is not a node (device, cloud, mec)"
    assert agent.distance("mec", "mec") == 0 and agent.distance("mec", "device") == 1


def test_an_agent_without_its_prompt_cannot_ask() -> None:
    agent = LlmDevice("dev", {"model": "m", "prompt": "device"})
    agent.use_llm(FakeLlm())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="has no prompt"):
        agent.decide_task(TASK, obs(1, edge=EDGE))


def test_a_question_must_fill_every_field() -> None:
    agent = rapp()
    with pytest.raises(ValueError, match="did not fill the fields ue_table"):
        agent.make_question("k-1", {"t_ms": "1"}, {}, None)


def test_the_two_bases_decide_in_their_own_mode() -> None:
    assert LlmRapp.decision_mode == "policy" and LlmDevice.decision_mode == "per_task"
    assert issubclass(LlmRapp, AsksLlm) and issubclass(LlmDevice, AsksLlm)
    assert Question("k-1", {}, {}, 1, None).order == ()
