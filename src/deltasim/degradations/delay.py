# SPDX-License-Identifier: GPL-2.0-or-later
"""obs-delay and action-delay: information and actions that arrive late.

Both are fixed delays. Neither holds anything back in simulated time: ns-3
waits while the agents decide, so a delay is added to the time at which
the action takes effect (deltasim.timing):

    t_apply = t_dec + the agent's own delay + d_obs + decision time + d_action
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from deltasim.degradations.base import (
    ActionDegradation,
    ActionOrigin,
    ObservationDegradation,
    Stage,
    check_number,
    registry,
)
from deltasim.types import Action, Observation


@registry.register("obs-delay")
class ObsDelay(ObservationDegradation):
    """Observations reach the agents a fixed time after they were made (d_obs).

    Params:
        delay_ms: d_obs, in ms (0 or more).

    The agents get the observation of t_k as if at t_k + delay_ms: its
    ``age_ms`` grows by ``delay_ms``, and every action decided on it takes
    effect ``delay_ms`` later. The values themselves do not change.
    """

    stage = Stage.TRANSPORT

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        return check_number(params, "delay_ms")

    def degrade(self, obs: Observation) -> Observation:
        return replace(obs, age_ms=obs.age_ms + float(self.params["delay_ms"]))


@registry.register("action-delay")
class ActionDelay(ActionDegradation):
    """Every action reaches the network a fixed time after it was sent (d_action).

    Params:
        delay_ms: d_action, in ms (0 or more).
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        return check_number(params, "delay_ms")

    def reset(self, seed: int) -> None:
        super().reset(seed)
        self.actions = 0

    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        self.actions += 1
        return replace(action, delay_ms=action.delay_ms + float(self.params["delay_ms"]))

    def summary(self) -> Mapping[str, Any]:
        return {"actions": self.actions}
