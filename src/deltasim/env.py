# SPDX-License-Identifier: GPL-2.0-or-later
"""EdgeAgenticEnv: the environment agents interact with.

It delegates to a backend, measures wall time and turns the raw KPM rows of
every observation into typed reports (``obs.ues``, ``obs.cells``; see
deltasim.observation), so that every backend and agent shares one reading of
the KPM files.

``reset`` and ``step`` return the true observation; :meth:`EdgeAgenticEnv.deliver`
turns it into what agents receive, through the experiment's degradations
(deltasim.degradations). Keeping both lets the log compare them and lets a
reference agent decide on the truth. :meth:`EdgeAgenticEnv.dispatch` does the
same for the way back: it passes the agents' actions through the action
degradations and sets when each takes effect (deltasim.timing). It is also
where later phases plug in, without changing agents or backends:

* F2: the SimPy edge model, advanced in lockstep with the backend.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from deltasim.backends.base import Backend, BackendInfo
from deltasim.degradations import (
    ActionChain,
    ActionDegradation,
    ActionOrigin,
    Degradation,
    DegradationError,
    ObservationChain,
    ObservationDegradation,
)
from deltasim.observation import ObservationBuilder
from deltasim.timing import Delays, SentAction
from deltasim.types import Action, Observation, StepResult


@dataclass
class StepTiming:
    wall_backend_s: float


class EdgeAgenticEnv:
    """Composition of a backend, the degradations and (from F2 on) the edge model."""

    def __init__(self, backend: Backend, degradations: Iterable[Degradation] = ()) -> None:
        items = list(degradations)
        for d in items:
            if not isinstance(d, ObservationDegradation | ActionDegradation):
                raise DegradationError(
                    f"degradation '{d.name}' ({type(d).__name__}) is neither an "
                    "ObservationDegradation nor an ActionDegradation"
                )
        self.backend = backend
        self.observation_chain = ObservationChain(
            d for d in items if isinstance(d, ObservationDegradation)
        )
        self.action_chain = ActionChain(d for d in items if isinstance(d, ActionDegradation))
        self.last_timing = StepTiming(0.0)
        self._reports = ObservationBuilder()

    def reset(self, seed: int, workdir: Path) -> Observation:
        """Start an episode; return the first true observation."""
        self.observation_chain.reset(seed)
        self.action_chain.reset(seed)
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
        return self.observation_chain.apply(obs)

    def dispatch(
        self,
        k: int,
        delivered: Observation,
        agent: str,
        decision_ms: float,
        actions: Sequence[Action],
    ) -> list[SentAction]:
        """What the network gets for the ``actions`` ``agent`` decided on ``delivered``.

        Each action passes through the action degradations, and its
        ``delay_ms`` becomes t_apply - t_dec: its own delay, plus d_obs
        (``delivered.age_ms``), Δ (``decision_ms``) and d_action
        (deltasim.timing).
        """
        sent = []
        for index, action in enumerate(actions):
            moved = self.action_chain.apply(
                action, ActionOrigin(agent=agent, k=k, t_ms=delivered.t_ms, index=index)
            )
            delays = Delays(
                agent_ms=action.delay_ms,
                observation_ms=delivered.age_ms,
                decision_ms=decision_ms,
                action_ms=moved.delay_ms - action.delay_ms,
            )
            total = moved.delay_ms + delivered.age_ms + decision_ms
            sent.append(SentAction(k, agent, replace(moved, delay_ms=total), delays))
        return sent

    def degradation_summary(self) -> dict[str, Mapping[str, Any]]:
        """Counters of each degradation for the episode, by name, in stage order."""
        return {**self.observation_chain.summary(), **self.action_chain.summary()}

    def step(self, actions: Sequence[Action]) -> StepResult:
        t0 = time.perf_counter()
        result = self.backend.step(actions)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        return replace(result, observation=self._reports.build(result.observation))

    def close(self) -> BackendInfo:
        return self.backend.close()
