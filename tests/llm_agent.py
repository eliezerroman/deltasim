# SPDX-License-Identifier: GPL-2.0-or-later
"""Agents that ask an LLM, for the tests only.

They call ``self.llm`` directly, without a prompt file, and decide in no time
by default (``decision_ms: 0``): the tests of the LLM service, of Δ and of
the busy agent use them. The LLM agents of F3 are in deltasim.agents.llm.

``LlmTestAgent`` asks the fake server of tests/llm_server.py for the LTE
fraction of every UE, one call per decision. Every seventh call the answer is
cut by the token limit, so the fallback (no action, ADR-0003 decision 7) is
exercised too. ``LlmTaskTestAgent`` asks it where each task runs, one call
per task.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents import Agent, TaskAgent
from deltasim.types import Action, Observation, PlaceTask, SetLteSplit, TaskView

FRACTIONS = "0,0.25,0.5,0.75,1"
SCHEMA = {
    "type": "object",
    "properties": {"target": {"type": "string", "enum": FRACTIONS.split(",")}},
    "required": ["target"],
}


class LlmTestAgent(Agent):
    """Params: ``model``, the name in ``llm.models`` (default ``m``); ``act``, whether
    it sends the splits it is answered (default true)."""

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        self.seed = self.k = 0

    def reset(self, seed: int) -> None:
        self.seed, self.k = seed, 0

    def decide(self, obs: Observation) -> Sequence[Action]:
        imsis = sorted(obs.ues)
        if not imsis:
            return []
        self.k += 1
        answer = self.llm.chat(
            self.params.get("model", "m"),
            [
                {"role": "system", "content": f"t={obs.t_ms} ms, UEs {imsis}"},
                {"role": "user", "content": "CUT" if self.k % 7 == 0 else f"TARGET {FRACTIONS}"},
            ],
            seed=self.seed * 100_000 + self.k,
            max_tokens=32,
            schema=SCHEMA,
            sampling={"temperature": 0.7},
            extra={"chat_template_kwargs": {"enable_thinking": False}},
        )
        if answer.invalid or not self.params.get("act", True):
            return []
        fraction = float(answer.data["target"])
        return [SetLteSplit(imsi=i, lte_fraction=fraction) for i in imsis]


class LlmTaskTestAgent(TaskAgent):
    """Asks where each task runs, among ``targets`` (default ``device,mec``).

    The fake server answers the target at index seed % len(targets), and the
    seed is the episode's times 100 000 plus the agent's count of decisions:
    with two targets the answers alternate, first the second target.
    """

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        self.seed = self.k = 0

    def reset(self, seed: int) -> None:
        self.seed, self.k = seed, 0

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        self.k += 1
        answer = self.llm.chat(
            self.params.get("model", "m"),
            [
                {"role": "system", "content": f"task {task.task_id} of UE {task.imsi} now"},
                {"role": "user", "content": f"TARGET {self.params.get('targets', 'device,mec')}"},
            ],
            seed=self.seed * 100_000 + self.k,
            max_tokens=16,
            schema={
                "type": "object",
                "properties": {"target": {"type": "string"}},
                "required": ["target"],
            },
            extra={"chat_template_kwargs": {"enable_thinking": False}},
        )
        return PlaceTask(task.task_id, "device" if answer.invalid else answer.data["target"])
