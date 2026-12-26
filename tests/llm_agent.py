# SPDX-License-Identifier: GPL-2.0-or-later
"""An agent that asks an LLM, for the tests only (the real LLM agents come in F3, PR 6).

It asks the fake server of tests/llm_server.py for the LTE fraction of every
UE, one call per decision. Every seventh call the answer is cut by the token
limit, so the fallback (no action, ADR-0003 decision 7) is exercised too.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents import Agent
from deltasim.types import Action, Observation, SetLteSplit

FRACTIONS = "0,0.25,0.5,0.75,1"
SCHEMA = {
    "type": "object",
    "properties": {"target": {"type": "string", "enum": FRACTIONS.split(",")}},
    "required": ["target"],
}


class LlmTestAgent(Agent):
    """Params: ``model``, the name in ``llm.models`` (default ``m``)."""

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
        if answer.invalid:
            return []
        fraction = float(answer.data["target"])
        return [SetLteSplit(imsi=i, lte_fraction=fraction) for i in imsis]
