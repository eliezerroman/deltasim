# SPDX-License-Identifier: GPL-2.0-or-later
"""The LLM rApp (F3): an rApp of the non-RT RIC that asks an LLM for the policy of every UE.

With ``action: split`` it sets each UE's LTE/NR split (``SetLteSplit``,
scenario A, gate G3.1); with ``action: placement``, where each UE's tasks run
(``SetPlacement``, scenario B). Both ask the same way: the prompt holds one
row per UE, as compact CSV, with the value in force for that UE, and the
answer is a list in the order of the table, which the schema bounds (one
value per UE, each a fraction in [0, 1] or a target) and the agent checks
again. A list cost 46 output tokens where one object per UE cost 122 (the
F3 spike, studies/f3-spike).

The policy in force is what the rApp last sent; before its first action, the
defaults: a fraction of 0.5, ns-3's own split, and the edge's initial target
(``edge.initial_target``, ``device`` unless the experiment says otherwise),
where every task runs before any placement. The rApp sends actions only for the UEs
whose value changes. An invalid answer changes nothing (ADR-0003, decision 7).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from deltasim.agents.base import registry
from deltasim.agents.llm import LlmAgent, Question
from deltasim.config.edge import DEVICE, UE_NODE_PREFIX
from deltasim.types import Action, EdgeView, Observation, SetLteSplit, SetPlacement, UeReport

__all__ = ["LlmRapp", "Policy", "node_table"]

SPLIT, PLACEMENT = "split", "placement"
ACTIONS = (SPLIT, PLACEMENT)
DEFAULTS: dict[str, float | str] = {SPLIT: 0.5, PLACEMENT: DEVICE}
"""The value of a UE before the rApp's first action for it: ns-3's split, and the device."""
KEYS = {SPLIT: "lte_fraction", PLACEMENT: "target"}
"""The key of the answer's list."""


@dataclass(frozen=True)
class Policy:
    """The context of the rApp's question: the step, and the value in force for each UE."""

    k: int
    values: Mapping[int, float | str]


@registry.register("llm-rapp")
class LlmRapp(LlmAgent):
    """Asks an LLM for the split (``action: split``) or the placement (``action: placement``)
    of every UE, and sends the values that change.

    Params:
        model: the model it asks, a name of ``llm.models``.
        prompt: its prompt, a file of ``configs/prompts/``.
        action: ``split`` or ``placement``.

    Prompt fields: ``t_ms``, the observation's time in ms; ``ue_table``, one
    CSV row per UE with its report and its value in force; with
    ``placement``, ``node_table``, one row per node of the edge.
    """

    own_params = ("action",)
    FIELDS: Mapping[str, frozenset[str]] = {
        SPLIT: frozenset({"t_ms", "ue_table"}),
        PLACEMENT: frozenset({"t_ms", "ue_table", "node_table"}),
    }
    prompt_fields = FIELDS[SPLIT] | FIELDS[PLACEMENT]

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        problems = super().check_params(params)
        action = params.get("action")
        if action not in ACTIONS:
            problems.append(f"action: {action!r} must be one of {', '.join(ACTIONS)}")
        return problems

    @classmethod
    def fields_for(cls, params: Mapping[str, Any]) -> frozenset[str]:
        return cls.FIELDS.get(str(params.get("action")), frozenset())

    @classmethod
    def needs_edge(cls, params: Mapping[str, Any]) -> bool:
        return params.get("action") == PLACEMENT

    def __init__(self, name: str, params: Mapping[str, Any], prompt: Any = None) -> None:
        super().__init__(name, params, prompt)
        self.action = str(self.params.get("action", SPLIT))
        self.default = DEFAULTS[self.action]
        self.key = KEYS[self.action]
        self.policy: dict[int, float | str] = {}

    def reset(self, seed: int) -> None:
        super().reset(seed)
        self.policy = {}
        self.default = DEFAULTS[self.action]

    # -- the question -----------------------------------------------------------------

    def context(self, obs: Observation, k: int) -> Policy:
        if self.action == PLACEMENT and obs.edge is not None:
            self.default = obs.edge.initial_target  # the same at every step of a run
        imsis = sorted(set(self.policy) | set(obs.ues))
        return Policy(k, {i: self.policy.get(i, self.default) for i in imsis})

    def question(self, obs: Observation, context: Any) -> Question | None:
        assert isinstance(context, Policy)
        order = tuple(sorted(obs.ues))
        if not order:
            return None
        if self.action == SPLIT:
            fields = {"t_ms": f"{obs.t_ms}", "ue_table": split_table(obs, context, order)}
            item: dict[str, Any] = {"type": "number", "minimum": 0, "maximum": 1}
        else:
            if obs.edge is None:
                return None  # before the edge's first grid pause
            fields = {
                "t_ms": f"{obs.t_ms}",
                "ue_table": placement_table(obs, context, order),
                "node_table": node_table(obs.edge),
            }
            item = {"type": "string", "enum": targets(obs.edge)}
        n = len(order)
        schema = {
            "type": "object",
            "properties": {
                self.key: {"type": "array", "minItems": n, "maxItems": n, "items": item}
            },
            "required": [self.key],
            "additionalProperties": False,
        }
        return self.make_question(f"k-{context.k}", fields, schema, context, order)

    # -- the answer -------------------------------------------------------------------

    def problem(self, question: Question, data: Any) -> str | None:
        values = data.get(self.key) if isinstance(data, dict) else None
        if not isinstance(values, list):
            return f"not the schema: no list '{self.key}'"
        if len(values) != len(question.order):
            return f"{len(values)} values for {len(question.order)} UEs, not one value per UE"
        if self.action == SPLIT:
            for v in values:
                if isinstance(v, bool) or not isinstance(v, int | float) or not 0 <= v <= 1:
                    return f"{v!r} is not a fraction between 0 and 1"
            return None
        allowed = question.schema["properties"][self.key]["items"]["enum"]
        for v in values:
            if v not in allowed:
                return f"target {v!r} is not a node ({', '.join(allowed)})"
        return None

    def read(self, question: Question, data: Any) -> dict[int, float | str]:
        values = data[self.key]
        cast = float if self.action == SPLIT else str
        answered = {imsi: cast(v) for imsi, v in zip(question.order, values, strict=True)}
        return {**self.fallback(question), **answered}

    def fallback(self, question: Question) -> dict[int, float | str]:
        """The policy in force, for every UE of the context and of the question."""
        policy = question.context
        assert isinstance(policy, Policy)
        imsis = sorted(set(policy.values) | set(question.order))
        return {i: policy.values.get(i, self.default) for i in imsis}

    def actions(self, question: Question, outcome: Any) -> Sequence[Action]:
        sent: list[Action] = []
        for imsi in sorted(outcome):
            value = outcome[imsi]
            if value == self.policy.get(imsi, self.default):
                continue
            self.policy[imsi] = value
            if self.action == SPLIT:
                sent.append(SetLteSplit(imsi, float(value)))
            else:
                sent.append(SetPlacement(imsi, str(value)))
        return sent

    def distance(self, a: Any, b: Any) -> float:
        """Split: the mean absolute difference of the fractions; placement: the share
        of UEs with another target. Over the UEs of either outcome."""
        imsis = sorted(set(a) | set(b))
        if not imsis:
            return 0.0
        d = self.default
        if self.action == SPLIT:
            total = sum(abs(float(a.get(i, d)) - float(b.get(i, d))) for i in imsis)
        else:
            total = sum(a.get(i, d) != b.get(i, d) for i in imsis)
        return total / len(imsis)


# ------------------------------------------------------------------ tables


def num(value: float | None, digits: int = 1) -> str:
    """A number for a CSV cell; empty when unknown."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return ""
    return f"{value:.{digits}f}"


# The tables leave out the LTE SINR, which this build of ns-O-RAN never
# measures (docs/reference/observation.md): a column that is always empty
# only costs tokens. The observation keeps the field.
SPLIT_HEADER = (
    "imsi,nr_sinr_db,nr_buffer_bytes,pdcp_mbps,pdcp_delay_ms,lte_packets,nr_packets,lte_fraction"
)


def split_table(obs: Observation, policy: Policy, order: Sequence[int]) -> str:
    """One row per UE: its report over the last period and its LTE fraction in force."""
    lines = [SPLIT_HEADER]
    for imsi in order:
        ue: UeReport = obs.ues[imsi]
        fraction = float(policy.values.get(imsi, DEFAULTS[SPLIT]))
        lines.append(
            ",".join(
                [
                    str(imsi),
                    num(ue.nr.sinr_db),
                    num(ue.nr.buffer_bytes, 0),
                    num(ue.pdcp.tx_mbps, 2),
                    num(ue.pdcp.delay_ms, 2),
                    num(ue.pdcp.lte_packets, 0),
                    num(ue.pdcp.nr_packets, 0),
                    f"{fraction:.2f}",
                ]
            )
        )
    return "\n".join(lines)


PLACEMENT_HEADER = "imsi,node,nr_sinr_db,pdcp_mbps,target"


def placement_table(obs: Observation, policy: Policy, order: Sequence[int]) -> str:
    """One row per UE: its node, its radio over the last period and its target in force."""
    lines = [PLACEMENT_HEADER]
    for imsi in order:
        ue = obs.ues[imsi]
        target = str(policy.values.get(imsi, obs.edge.initial_target if obs.edge else DEVICE))
        lines.append(
            ",".join(
                [
                    str(imsi),
                    f"{UE_NODE_PREFIX}{imsi}",
                    num(ue.nr.sinr_db),
                    num(ue.pdcp.tx_mbps, 2),
                    target,
                ]
            )
        )
    return "\n".join(lines)


def node_table(edge: EdgeView) -> str:
    """One row per node of the edge, the UEs' first: slots, load, wait and execution times.

    ``exec_ms_<class>`` is the execution time of a task of that class on the
    node; ``soc`` the battery's state of charge (empty without a battery);
    ``available`` whether the node takes tasks.
    """
    classes = sorted({c for node in edge.nodes.values() for c in node.exec_ms})
    header = ["node", "slots", "busy", "queued", "wait_ms"]
    header += [f"exec_ms_{c}" for c in classes] + ["soc", "available"]
    lines = [",".join(header)]
    nodes = sorted(edge.nodes.values(), key=lambda n: (n.kind != "ue", _node_order(n.name)))
    for node in nodes:
        cells = [node.name, str(node.slots), str(node.busy_slots), str(node.queued)]
        cells.append(num(node.backlog_ms))
        cells += [num(node.exec_ms.get(c)) for c in classes]
        cells += [num(node.soc, 2), "yes" if node.available else "no"]
        lines.append(",".join(cells))
    return "\n".join(lines)


def targets(edge: EdgeView) -> list[str]:
    """``device``, then the hosts in name order."""
    return [DEVICE, *sorted(n.name for n in edge.nodes.values() if n.kind == "host")]


def _node_order(name: str) -> tuple[int, str]:
    """ue-2 before ue-10."""
    suffix = name.removeprefix(UE_NODE_PREFIX)
    return (int(suffix), "") if suffix.isdigit() else (0, name)
