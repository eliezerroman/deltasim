# SPDX-License-Identifier: GPL-2.0-or-later
"""EdgeAgenticEnv: the environment agents interact with.

In F0 it only delegates to a backend and measures wall time. It is the place
where later phases plug in, without changing agents or backends:

* F1: degradations of the observation; busy-agent semantics; t_aplic
  (t_k + d_obs + delta + d_action) attached to every action.
* F2: the SimPy edge model, advanced in lockstep with the backend.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from deltasim.backends.base import Backend, BackendInfo
from deltasim.types import Action, Observation, StepResult


@dataclass
class StepTiming:
    wall_backend_s: float


class EdgeAgenticEnv:
    """Composition of a backend and (from F1 on) degradations and the edge model."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self.last_timing = StepTiming(0.0)

    def reset(self, seed: int, workdir: Path) -> Observation:
        t0 = time.perf_counter()
        obs = self.backend.start(seed, workdir)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        return obs

    def step(self, actions: Sequence[Action]) -> StepResult:
        t0 = time.perf_counter()
        result = self.backend.step(actions)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        return result

    def close(self) -> BackendInfo:
        return self.backend.close()
