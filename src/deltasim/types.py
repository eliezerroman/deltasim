# SPDX-License-Identifier: GPL-2.0-or-later
"""Data types shared by the environment, the backends and the plugins.

Times are integers in simulated milliseconds. Wall-clock time never enters
these types: it is only measured and logged by the runner.
"""

from __future__ import annotations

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


@dataclass(frozen=True)
class Action:
    """A typed control action for the RAN or the edge.

    Attributes:
        kind: action type understood by the ns-3 ControlBridge (F1), e.g.
            ``"qos_split"`` for the LTE/NR split of one UE.
        target: IMSI of the UE or id of the cell the action applies to.
        value: action parameter, e.g. the share of traffic sent over LTE.
        delay_ms: simulated time between the decision instant t_dec and the
            moment ns-3 applies the action: t_apply = t_dec + delay_ms. The
            ControlBridge schedules it with nanosecond resolution; 0 applies
            it at t_dec.
    """

    kind: str
    target: int
    value: float
    delay_ms: float = 0.0


@dataclass(frozen=True)
class StepResult:
    """What a backend returns after advancing one control period."""

    observation: Observation
    done: bool
    info: Mapping[str, object] = field(default_factory=dict)
