# SPDX-License-Identifier: GPL-2.0-or-later
"""obs-loss: UE reports lost on the way to the agent."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from deltasim.degradations.base import ObservationDegradation, Stage, check_number, registry
from deltasim.types import Observation, UeReport


@registry.register("obs-loss")
class ObsLoss(ObservationDegradation):
    """Each UE report is lost with a fixed probability, independently.

    Params:
        probability: of losing a report, from 0 (none) to 1 (all).

    The agent keeps the last report that reached it, with its older ``t_ms``;
    a UE whose reports were all lost so far is absent from ``obs.ues``. Cell
    reports are not affected. With the same seed, the reports lost at a
    probability are also lost at any higher one.
    """

    stage = Stage.TRANSPORT

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        return check_number(params, "probability", maximum=1.0)

    def reset(self, seed: int) -> None:
        super().reset(seed)
        self.delivered: dict[int, UeReport] = {}
        self.reports = 0
        self.lost = 0

    def degrade(self, obs: Observation) -> Observation:
        probability = float(self.params["probability"])
        ues = {}
        for imsi, report in obs.ues.items():
            lost = self.uniform(imsi, report.t_ms) < probability
            if report.t_ms == obs.t_ms:  # a new report, not one delivered again
                self.reports += 1
                self.lost += lost
            if not lost:
                self.delivered[imsi] = report
            if imsi in self.delivered:
                ues[imsi] = self.delivered[imsi]
        return replace(obs, ues=ues)

    def summary(self) -> Mapping[str, Any]:
        return {"reports": self.reports, "reports_lost": self.lost}
