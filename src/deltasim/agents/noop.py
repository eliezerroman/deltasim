# SPDX-License-Identifier: GPL-2.0-or-later
"""An agent that never acts. Used to check the loop and as the F0 baseline."""

from __future__ import annotations

from collections.abc import Sequence

from deltasim.agents.base import Agent, registry
from deltasim.types import Action, Observation


@registry.register("noop")
class NoOpAgent(Agent):
    """Reads every observation and returns no action."""

    def decide(self, obs: Observation) -> Sequence[Action]:
        return ()
