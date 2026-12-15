# SPDX-License-Identifier: GPL-2.0-or-later
"""EdgeAgenticEnv: the environment agents interact with.

It delegates to a backend, measures wall time and turns the raw KPM rows of
every observation into typed reports (``obs.ues``, ``obs.cells``; see
deltasim.observation), so that every backend and agent shares one reading of
the KPM files.

``reset`` and ``step`` return the true observation; :meth:`EdgeAgenticEnv.deliver`
turns it into what agents receive, through the experiment's degradations
(deltasim.degradations). Keeping both lets the log compare them and lets a
reference agent decide on the truth. It is also where later phases plug in,
without changing agents or backends:

* F1: t_apply (t_k + d_obs + delta + d_action) attached to every action.
* F2: the SimPy edge model, advanced in lockstep with the backend.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from deltasim.backends.base import Backend, BackendInfo
from deltasim.degradations import ObservationChain, ObservationDegradation
from deltasim.observation import ObservationBuilder
from deltasim.types import Action, Observation, StepResult


@dataclass
class StepTiming:
    wall_backend_s: float


class EdgeAgenticEnv:
    """Composition of a backend, the degradations and (from F2 on) the edge model."""

    def __init__(
        self, backend: Backend, degradations: Iterable[ObservationDegradation] = ()
    ) -> None:
        self.backend = backend
        self.degradations = ObservationChain(degradations)
        self.last_timing = StepTiming(0.0)
        self._reports = ObservationBuilder()

    def reset(self, seed: int, workdir: Path) -> Observation:
        """Start an episode; return the first true observation."""
        self.degradations.reset(seed)
        t0 = time.perf_counter()
        obs = self.backend.start(seed, workdir)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        self._reports = ObservationBuilder()  # nothing carries over between episodes
        return self._reports.build(obs)

    def deliver(self, obs: Observation) -> Observation:
        """What agents receive for the true observation ``obs``.

        Without degradations, ``obs`` itself; call it once per step, in order,
        because degradations may keep state (e.g. the last report delivered).
        """
        return self.degradations.apply(obs)

    def degradation_summary(self) -> dict[str, Mapping[str, Any]]:
        """Counters of each degradation for the episode, by name."""
        return self.degradations.summary()

    def step(self, actions: Sequence[Action]) -> StepResult:
        t0 = time.perf_counter()
        result = self.backend.step(actions)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        return replace(result, observation=self._reports.build(result.observation))

    def close(self) -> BackendInfo:
        return self.backend.close()
