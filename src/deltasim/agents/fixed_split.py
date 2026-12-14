# SPDX-License-Identifier: GPL-2.0-or-later
"""A fixed LTE/NR split: the baseline every adaptive agent is compared with."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents.base import Agent, registry
from deltasim.kpm import imsis_in
from deltasim.types import Action, Observation, SetLteSplit


def _fraction_problem(name: str, value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        return f"{name}: {value!r} must be a number between 0 and 1"
    return None


@registry.register("fixed-split")
class FixedSplit(Agent):
    """Sets each UE's LTE/NR split once, the first time it sees the UE, and never again.

    Params:
        lte_fraction: share of downlink packets sent over LTE, for every UE
            (default 0.5, which is ns-3's own default: the 50/50 baseline).
        per_ue: optional ``{imsi: fraction}`` overriding ``lte_fraction``.

    UEs are found in the observation (column ``ueImsiComplete`` of the KPM
    rows), so the agent needs no knowledge of the scenario.
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        problems = []
        unknown = sorted(set(params) - {"lte_fraction", "per_ue"})
        if unknown:
            problems.append(f"{', '.join(unknown)}: unknown; expected lte_fraction, per_ue")
        problem = _fraction_problem("lte_fraction", params.get("lte_fraction", 0.5))
        if problem:
            problems.append(problem)
        per_ue = params.get("per_ue") or {}
        if not isinstance(per_ue, Mapping):
            return [*problems, "per_ue: must map IMSIs to fractions, e.g. {3: 0.7}"]
        for imsi, fraction in per_ue.items():
            if not str(imsi).isdigit() or int(imsi) < 1:
                problems.append(f"per_ue: key {imsi!r} is not an IMSI (an integer >= 1)")
            problem = _fraction_problem(f"per_ue.{imsi}", fraction)
            if problem:
                problems.append(problem)
        return problems

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        self.default = float(self.params.get("lte_fraction", 0.5))
        self.per_ue = {int(k): float(v) for k, v in (self.params.get("per_ue") or {}).items()}
        self.configured: set[int] = set()

    def reset(self, seed: int) -> None:
        self.configured = set()

    def decide(self, obs: Observation) -> Sequence[Action]:
        new = sorted(imsis_in(obs.kpm) - self.configured)
        self.configured.update(new)
        return [SetLteSplit(imsi, self.per_ue.get(imsi, self.default)) for imsi in new]
