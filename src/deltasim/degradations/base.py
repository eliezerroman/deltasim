# SPDX-License-Identifier: GPL-2.0-or-later
"""The degradation interface. Designed in F0, first implementations in F1.

A degradation transforms the true observation into the one delivered to an
agent (delay, noise, loss, quantisation). It declares which origin and which
mechanism of the taxonomy it represents, and the logs inherit those tags so
the analysis can group results by the taxonomy.
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, ClassVar

from deltasim.plugins import Registry
from deltasim.types import Observation


class Degradation(ABC):
    """Base class for every degradation.

    Each instance receives its own random generator, derived from the episode
    seed and the degradation's position in the config, so adding a degradation
    never changes the random stream of another one.
    """

    origin: ClassVar[str]
    """Taxonomy origin, e.g. ``"representation.stale-knowledge"``."""

    mechanism: ClassVar[str]
    """Taxonomy mechanism, e.g. ``"information-degradation"``."""

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        self.name = name
        self.params = dict(params)
        self.rng = random.Random()

    def reset(self, seed: int) -> None:
        self.rng.seed(seed)

    @abstractmethod
    def apply(self, obs: Observation) -> Observation | None:
        """Return the degraded observation, or ``None`` if it is lost."""


registry: Registry[Degradation] = Registry("degradation", Degradation)
