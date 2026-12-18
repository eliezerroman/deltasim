# SPDX-License-Identifier: GPL-2.0-or-later
"""Hardware profiles: YAML files in ``configs/profiles/`` (ADR-0002, decision 4).

Device profiles come in two modes:

- **measured**: a table with the time and the energy (or power) of one task
  of each task class, as a benchmark measured it (``baller2021deepedgebench``);
- **theoretical**: cores n, frequency f and operations per cycle k give the
  time W/(n_t·f·k) (``mao2017survey``); power follows the CMOS model, κ·f³
  per core (``burd1996processor``), or the linear model between idle and
  maximum power (``fan2007power``, ``beloglazov2012optimal``).

A radio profile has the power of the UE's radio while it transfers,
P = α_u·R_u + α_d·R_d + β, and the promotion and tail of its RRC states
(``huang2012close``, ``narayanan2021variegated``).

Every number has a source (:mod:`deltasim.edge.sources`). The formulas are in
``docs/reference/edge-models.md``.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from deltasim.config.schema import Slug, StrictModel
from deltasim.edge.sources import Fraction, NonNegative, Positive, PositiveInt, Sourced


class BatterySpec(StrictModel):
    """A battery with a linear state of charge (``jongerden2009which``)."""

    capacity_wh: Sourced[Positive]
    initial_soc: Sourced[Fraction]
    min_soc: Sourced[Fraction]

    @model_validator(mode="after")
    def _min_below_initial(self) -> BatterySpec:
        if self.min_soc.value >= self.initial_soc.value:
            raise ValueError(
                f"min_soc ({self.min_soc.value:g}) must be below initial_soc"
                f" ({self.initial_soc.value:g}), or the device starts unavailable"
            )
        return self


class _Device(StrictModel):
    schema_version: Literal[1]
    name: Slug
    type: Literal["device"]
    description: str = ""
    slots: int = Field(default=1, ge=1, description="c: tasks that run at once (FIFO queue).")
    idle_power_w: Sourced[NonNegative]
    power_ceiling_w: Sourced[Positive] | None = None
    battery: BatterySpec | None = None


class Measurement(StrictModel):
    """Time and energy (or average power) of one task of a task class."""

    exec_time_ms: Sourced[Positive]
    energy_j: Sourced[Positive] | None = None
    power_w: Sourced[Positive] | None = None

    @model_validator(mode="after")
    def _energy_or_power(self) -> Measurement:
        if (self.energy_j is None) == (self.power_w is None):
            raise ValueError(
                "give energy_j (energy of one task) or power_w (average power during it),"
                " not both and not neither"
            )
        return self

    def task_power_w(self) -> float:
        """Average power of the whole device while the task runs."""
        if self.power_w is not None:
            return self.power_w.value
        assert self.energy_j is not None
        return self.energy_j.value / (self.exec_time_ms.value / 1000)


class MeasuredProfile(_Device):
    """A device described by measurements, one per task class."""

    mode: Literal["measured"]
    task_classes: dict[Slug, Measurement] = Field(min_length=1)

    @model_validator(mode="after")
    def _above_idle(self) -> MeasuredProfile:
        idle = self.idle_power_w.value
        for name, m in self.task_classes.items():
            if m.task_power_w() < idle:
                raise ValueError(
                    f"task class '{name}': the task's average power ({m.task_power_w():.4g} W)"
                    f" is below idle_power_w ({idle:g} W); check the values and their units"
                )
        return self


class TheoreticalProfile(_Device):
    """A device described by its cores, frequency and power model."""

    mode: Literal["theoretical"]
    cores: Sourced[PositiveInt]
    freq_hz: Sourced[Positive]
    ops_per_cycle: dict[Literal["flop", "mac"], Sourced[Positive]] = Field(
        default_factory=dict,
        description="k per core, for tasks whose work is in FLOP or MAC.",
    )
    kappa: Sourced[Positive] | None = Field(
        default=None, description="CMOS model: power of one busy core is κ·f³ (J·s²/cycle)."
    )
    max_power_w: Sourced[Positive] | None = Field(
        default=None, description="Linear model: power with every slot busy."
    )

    @model_validator(mode="after")
    def _consistent(self) -> TheoreticalProfile:
        if (self.kappa is None) == (self.max_power_w is None):
            raise ValueError(
                "give kappa (CMOS power) or max_power_w (linear power), not both and not neither"
            )
        if self.cores.value % self.slots:
            raise ValueError(
                f"slots ({self.slots}) must divide cores ({self.cores.value}):"
                " each task gets cores / slots cores"
            )
        if self.max_power_w is not None and self.max_power_w.value < self.idle_power_w.value:
            raise ValueError(
                f"max_power_w ({self.max_power_w.value:g} W) is below idle_power_w"
                f" ({self.idle_power_w.value:g} W)"
            )
        return self

    @property
    def cores_per_task(self) -> int:
        """n_t = n / c."""
        return self.cores.value // self.slots


DeviceProfile = MeasuredProfile | TheoreticalProfile


class RadioProfile(StrictModel):
    """Power of the UE's radio: transfer, promotion and tail."""

    schema_version: Literal[1]
    name: Slug
    type: Literal["radio"]
    description: str = ""
    alpha_up_mw_per_mbps: Sourced[NonNegative]
    alpha_down_mw_per_mbps: Sourced[NonNegative]
    beta_up_mw: Sourced[NonNegative]
    beta_down_mw: Sourced[NonNegative]
    promotion_power_mw: Sourced[NonNegative]
    promotion_ms: Sourced[NonNegative]
    tail_power_mw: Sourced[NonNegative]
    tail_ms: Sourced[NonNegative]


def fingerprint(model: BaseModel) -> str:
    """SHA-256 of the validated content: the same for any key order or number spelling."""
    text = json.dumps(model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
