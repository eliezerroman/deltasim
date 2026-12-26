# SPDX-License-Identifier: GPL-2.0-or-later
"""The LLM device agent (F3): asks an LLM where each task of its UE runs, at its arrival.

It decides per task (``TaskAgent``), and with ``runs_on: device`` the
experiment gives every UE an instance of its own, whose inferences queue on
the UE with its tasks (ADR-0003, decision 4). The prompt holds the task, the
UE's radio over the last period and one row per node it can send the task
to: its own (``device``) and each host. The answer is ``{"target": ...}``,
which the schema restricts to those nodes and the agent checks again; an
invalid answer runs the task on the device (ADR-0003, decision 7).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from deltasim.agents.base import registry
from deltasim.agents.llm import LlmTaskAgent, Question
from deltasim.agents.llm_rapp import num
from deltasim.config.edge import DEVICE, UE_NODE_PREFIX
from deltasim.types import Observation, TaskView

__all__ = ["LlmDevice"]

NODE_HEADER = "node,slots,busy,queued,wait_ms,exec_ms"


@registry.register("llm-device")
class LlmDevice(LlmTaskAgent):
    """Asks an LLM where each task runs: ``device`` or a host of the edge.

    Params:
        model: the model it asks, a name of ``llm.models``.
        prompt: its prompt, a file of ``configs/prompts/``.

    Prompt fields: ``t_ms`` (the task's arrival, ms), ``task_id``,
    ``task_class``, ``d_in_bytes``, ``d_out_bytes``, ``deadline`` (``<ms> ms``
    or ``none``), the UE's ``nr_sinr_db``, ``lte_sinr_db`` and ``pdcp_mbps``
    (``unknown`` before its first report), and ``node_table``: the UE's own
    node, as ``device``, and the hosts, with their slots, load, wait for a
    free slot and the execution time of this task's class.
    """

    prompt_fields = frozenset(
        {
            "t_ms",
            "task_id",
            "task_class",
            "d_in_bytes",
            "d_out_bytes",
            "deadline",
            "nr_sinr_db",
            "lte_sinr_db",
            "pdcp_mbps",
            "node_table",
        }
    )

    def question(self, obs: Observation, context: Any) -> Question:
        task = context
        assert isinstance(task, TaskView)
        edge = obs.edge
        assert edge is not None, "an agent that decides per task always gets obs.edge"
        own = edge.nodes[f"{UE_NODE_PREFIX}{task.imsi}"]
        hosts = sorted((n for n in edge.nodes.values() if n.kind == "host"), key=lambda n: n.name)
        lines = [NODE_HEADER]
        for name, node in ((DEVICE, own), *((h.name, h) for h in hosts)):
            lines.append(
                f"{name},{node.slots},{node.busy_slots},{node.queued},"
                f"{num(node.backlog_ms)},{num(node.exec_ms.get(task.task_class))}"
            )
        ue = obs.ues.get(task.imsi)

        def radio(value: float | None, digits: int = 1) -> str:
            return num(value, digits) or "unknown"

        fields = {
            "t_ms": f"{task.arrival_ms:g}",
            "task_id": str(task.task_id),
            "task_class": task.task_class,
            "d_in_bytes": str(task.d_in_bytes),
            "d_out_bytes": str(task.d_out_bytes),
            "deadline": "none" if task.deadline_ms is None else f"{task.deadline_ms:g} ms",
            "nr_sinr_db": radio(ue.nr.sinr_db if ue else None),
            "lte_sinr_db": radio(ue.lte.sinr_db if ue else None),
            "pdcp_mbps": radio(ue.pdcp.tx_mbps if ue else None, 2),
            "node_table": "\n".join(lines),
        }
        schema = {
            "type": "object",
            "properties": {
                "target": {"type": "string", "enum": [DEVICE, *(h.name for h in hosts)]}
            },
            "required": ["target"],
            "additionalProperties": False,
        }
        return self.make_question(f"task-{task.task_id}", fields, schema, task)

    def problem(self, question: Question, data: Any) -> str | None:
        target = data.get("target") if isinstance(data, Mapping) else None
        allowed = question.schema["properties"]["target"]["enum"]
        if target not in allowed:
            return f"target {target!r} is not a node ({', '.join(allowed)})"
        return None

    def read(self, question: Question, data: Any) -> str:
        return str(data["target"])

    def fallback(self, question: Question) -> str:
        return DEVICE

    def distance(self, a: Any, b: Any) -> float:
        return 0.0 if a == b else 1.0
