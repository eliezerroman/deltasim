# SPDX-License-Identifier: GPL-2.0-or-later
"""A threshold heuristic: a UE's downlink goes over LTE while its NR link is weak.

The rule is the one 3GPP uses for measurement events A2 and A1 (TS 38.331,
5.5.4.3 and 5.5.4.2): a threshold on the serving cell's quality, with a
hysteresis so that a value hovering around the threshold does not trigger at
every report. Here the quality is the UE's NR SINR, and what the event
triggers is a change of the UE's LTE/NR split:

- NR becomes weak when ``sinr < threshold_db - hysteresis_db`` (as A2):
  the UE gets ``fallback_lte_fraction``;
- NR becomes good again when ``sinr > threshold_db + hysteresis_db`` (as A1):
  the UE gets ``lte_fraction`` back;
- in between, the UE keeps what it has.

The default values come from scenario A at its default load
(studies/f1-calibration/results/sinr.md); the right threshold depends on the
scenario, the load and how much traffic the normal split leaves on NR.
docs/reference/agents.md explains the rule and its limits.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents.base import Agent, registry
from deltasim.types import Action, Observation, SetLteSplit

DEFAULTS: dict[str, float] = {
    "threshold_db": 12.0,
    "hysteresis_db": 2.0,
    "lte_fraction": 0.5,
    "fallback_lte_fraction": 1.0,
}


def _number_problem(
    name: str, value: object, minimum: float | None = None, maximum: float | None = None
) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return f"{name}: {value!r} must be a finite number"
    if minimum is not None and maximum is not None and not minimum <= value <= maximum:
        return f"{name}: {value!r} must be a number between {minimum:g} and {maximum:g}"
    if minimum is not None and value < minimum:
        return f"{name}: {value!r} must be >= {minimum:g}"
    return None


@registry.register("sinr-threshold")
class SinrThreshold(Agent):
    """Moves a UE's downlink to LTE while its NR SINR is low, and back once it recovers.

    Params (all optional; defaults in ``DEFAULTS``):
        threshold_db: NR SINR threshold, in dB.
        hysteresis_db: >= 0. NR counts as weak below ``threshold_db -
            hysteresis_db`` and as good again above ``threshold_db +
            hysteresis_db``.
        lte_fraction: the split while NR is good (0.5, ns-3's default: the
            50/50 baseline).
        fallback_lte_fraction: the split while NR is weak (1.0: everything
            over LTE).

    The first time it sees a UE, the agent sends the UE's split, as
    ``fixed-split`` does: the fallback if its NR is already weak, the normal
    split otherwise. After that it sends an action only when a UE changes
    state. A report without an NR SINR changes nothing; an old report (lost
    or delayed observations) is judged like a new one, so the same report
    seen twice never triggers twice.
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        unknown = sorted(set(params) - set(DEFAULTS))
        problems = (
            [f"{', '.join(unknown)}: unknown; expected {', '.join(DEFAULTS)}"] if unknown else []
        )
        merged = {**DEFAULTS, **params}
        for problem in (
            _number_problem("threshold_db", merged["threshold_db"]),
            _number_problem("hysteresis_db", merged["hysteresis_db"], minimum=0),
            _number_problem("lte_fraction", merged["lte_fraction"], 0, 1),
            _number_problem("fallback_lte_fraction", merged["fallback_lte_fraction"], 0, 1),
        ):
            if problem:
                problems.append(problem)
        return problems

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        merged = {**DEFAULTS, **self.params}
        threshold = float(merged["threshold_db"])
        hysteresis = float(merged["hysteresis_db"])
        self.weak_below = threshold - hysteresis
        self.good_above = threshold + hysteresis
        self.normal = float(merged["lte_fraction"])
        self.fallback = float(merged["fallback_lte_fraction"])
        self.weak: dict[int, bool] = {}  # IMSI -> NR weak, for every UE already set

    def reset(self, seed: int) -> None:
        self.weak = {}

    def decide(self, obs: Observation) -> Sequence[Action]:
        actions: list[Action] = []
        for imsi, ue in sorted(obs.ues.items()):
            sinr = ue.nr.sinr_db
            was_weak = self.weak.get(imsi)
            if was_weak is None:  # first sight: set the UE's split, whatever it is
                weak = sinr is not None and sinr < self.weak_below
            elif sinr is None:
                continue
            elif was_weak:
                weak = not sinr > self.good_above
            else:
                weak = sinr < self.weak_below
            if weak == was_weak:
                continue
            self.weak[imsi] = weak
            actions.append(SetLteSplit(imsi, self.fallback if weak else self.normal))
        return actions
