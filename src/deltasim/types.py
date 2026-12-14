# SPDX-License-Identifier: GPL-2.0-or-later
"""Data types shared by the environment, the backends and the plugins.

Times are integers in simulated milliseconds. Wall-clock time never enters
these types: it is only measured and logged by the runner.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

KpmRow = Mapping[str, str]
"""One row of an ns-O-RAN KPM CSV file, as read (all values are strings)."""


class Placement(StrEnum):
    """Where an agent runs. Used by the edge cost model from F2 on."""

    DEVICE = "device"
    MEC = "mec"
    CLOUD = "cloud"


@dataclass(frozen=True)
class Observation:
    """What the environment hands to agents at control step k.

    Attributes:
        t_ms: simulated time of the step (t_k).
        kpm: new KPM rows since the previous step, keyed by file name
            (``du-cell-2.txt``, ``cu-up-cell-1.txt``, ...).
        age_ms: how old the information is when it reaches the agent (d_obs).
            Always 0 in F0; degradations set it from F1 on.
    """

    t_ms: int
    kpm: Mapping[str, Sequence[KpmRow]]
    age_ms: int = 0


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class ActionError(ValueError):
    """An agent returned an action the scenario cannot apply."""


@dataclass(frozen=True)
class Action:
    """Base class of every control action an agent can return.

    Attributes:
        delay_ms: simulated time between the decision instant t_dec and the
            moment the action takes effect: t_apply = t_dec + delay_ms. The
            ns-3 ControlBridge schedules it with nanosecond resolution; 0
            applies it at t_dec. Keyword only, so that subclasses can put
            their own fields first.
    """

    delay_ms: float = field(default=0.0, kw_only=True)

    def __post_init__(self) -> None:
        if not (_is_number(self.delay_ms) and math.isfinite(self.delay_ms) and self.delay_ms >= 0):
            raise ValueError(f"{self!r}: delay_ms must be a finite number >= 0")


@dataclass(frozen=True)
class SetLteSplit(Action):
    """Share of one UE's downlink packets sent over LTE; the rest goes over NR.

    ns-O-RAN applies it at the eNB's PDCP (``perPckToLTE``); 0.5 is ns-3's
    default, so ``SetLteSplit(imsi, 0.5)`` changes nothing.

    Attributes:
        imsi: the UE, from 1.
        lte_fraction: between 0 (everything over NR) and 1 (everything over LTE).
    """

    imsi: int
    lte_fraction: float

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.imsi, bool) or not isinstance(self.imsi, int) or self.imsi < 1:
            raise ValueError(f"{self!r}: imsi must be an integer >= 1")
        if not (_is_number(self.lte_fraction) and 0.0 <= self.lte_fraction <= 1.0):
            raise ValueError(f"{self!r}: lte_fraction must be between 0 and 1")


@dataclass(frozen=True)
class StepResult:
    """What a backend returns after advancing one control period."""

    observation: Observation
    done: bool
    info: Mapping[str, object] = field(default_factory=dict)
