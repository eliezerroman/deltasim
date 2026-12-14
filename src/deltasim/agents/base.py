# SPDX-License-Identifier: GPL-2.0-or-later
"""The agent interface.

An agent is the smallest extension point of DeltaSim: one method that maps an
observation to zero or more actions, plus where the agent runs. See
docs/how-to/add-an-agent.md (F1) for a complete minimal example.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from deltasim.plugins import Registry
from deltasim.types import Action, Observation, Placement


class Agent(ABC):
    """Base class for every agent.

    Subclasses declare ``placement`` and implement :meth:`decide`. Parameters
    come from the ``params`` mapping of the agent's YAML file.
    """

    placement: ClassVar[Placement] = Placement.MEC

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        self.name = name
        self.params = dict(params)

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        """Problems with ``params``, one per string, as ``name: what is wrong``.

        Called when the configuration is loaded, so ``deltasim validate``
        reports them before ns-3 starts. The default accepts anything.
        """
        return []

    def reset(self, seed: int) -> None:  # noqa: B027 - optional hook
        """Called at the start of every episode. Seed any randomness here."""

    @abstractmethod
    def decide(self, obs: Observation) -> Sequence[Action]:
        """Return the actions for this step; an empty sequence means "no change"."""


registry: Registry[Agent] = Registry("agent", Agent)
