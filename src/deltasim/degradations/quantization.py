# SPDX-License-Identifier: GPL-2.0-or-later
"""obs-quantization: a field reported in steps of fixed size."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from deltasim.degradations.base import FieldDegradation, Stage, check_number, registry
from deltasim.types import UeReport


@registry.register("obs-quantization")
class ObsQuantization(FieldDegradation):
    """Rounds the field to the nearest multiple of ``step``.

    Params:
        field: the UE field, e.g. ``nr.sinr_db``.
        step: the quantization step, in the field's unit; 0 changes nothing.
            A field encoded with b bits over a range R has a step of R / 2^b.
    """

    stage = Stage.ENCODE

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        return super().check_params(params) + check_number(params, "step")

    def degrade_value(self, value: float, report: UeReport) -> float:
        step = float(self.params["step"])
        return round(value / step) * step if step else value
