# SPDX-License-Identifier: GPL-2.0-or-later
"""obs-noise: additive Gaussian measurement noise on one field."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from deltasim.degradations.base import FieldDegradation, Stage, check_number, registry
from deltasim.types import UeReport


@registry.register("obs-noise")
class ObsNoise(FieldDegradation):
    """Adds sigma x N(0, 1) to the field, independently for every report.

    Params:
        field: the UE field, e.g. ``nr.sinr_db``.
        sigma: standard deviation, in the field's unit; 0 changes nothing.

    A report delivered again (a UE that was not reported, or a lost report)
    keeps the noise it got the first time.
    """

    stage = Stage.MEASURE

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        return super().check_params(params) + check_number(params, "sigma")

    def degrade_value(self, value: float, report: UeReport) -> float:
        draw = self.normal(report.imsi, report.t_ms)
        return value + float(self.params["sigma"]) * draw
