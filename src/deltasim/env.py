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
degradations, sets when each takes effect (deltasim.timing) and numbers them.

With the edge on (F2), :meth:`EdgeAgenticEnv.step` sends each ``SetPlacement``
to the edge model of the episode (deltasim.edge.cosim) and every other action
to the backend. The edge model advances in lockstep with the backend: it is
also the ns-3 backend's pause handler. Every observation then carries the
edge's state at the grid pause that delivered it (``obs.edge``). An agent that
decides per task answers the edge model directly, at each arrival
(deltasim.runner); its ``PlaceTask`` passes through :meth:`EdgeAgenticEnv.dispatch`
like any action.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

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
from deltasim.timing import AppliedAction, Delays, SentAction
from deltasim.types import (
    Action,
    ActionError,
    EdgeView,
    Observation,
    PlaceTask,
    SetPlacement,
    StepResult,
)

if TYPE_CHECKING:
    from deltasim.backends.ns3.edge_protocol import Request
    from deltasim.edge.cosim import EdgeOutcome, TaskDecider
    from deltasim.edge.node import Admission


@dataclass
class StepTiming:
    wall_backend_s: float


class EdgeModel(Protocol):
    """What the environment needs from the edge model of an episode."""

    @property
    def targets(self) -> frozenset[str]:
        """Where a task can run: ``"device"`` and the experiment's hosts."""
        ...

    @property
    def task_classes(self) -> frozenset[str]:
        """The task classes of the experiment's ``edge.tasks``."""
        ...

    def reset(self, seed: int) -> None:
        """Start an episode; called before the backend starts."""
        ...

    def place(self, sent: Sequence[SentAction], t_dec_ns: int | None = None) -> None:
        """Take ``SetPlacement`` actions decided at ``t_dec_ns`` (default: the grid pause)."""
        ...

    def decide_per_task(self, decider: TaskDecider | None) -> None:
        """Ask ``decider`` where each task runs, at its arrival; set before the episode."""
        ...

    def applied_actions(self) -> Mapping[int, AppliedAction]:
        """What became of each ``SetPlacement``, by action id (for actions.csv)."""
        ...

    def grid_view(self) -> EdgeView | None:
        """The edge at the last grid pause (``obs.edge``); None before the first."""
        ...

    def view(self) -> EdgeView:
        """The edge now, at the pause ns-3 is in (what a shadow sees at t_leave)."""
        ...

    def finish(self, workdir: Path | None, episode_dir: Path) -> EdgeOutcome:
        """After the episode: write the edge's outputs into ``episode_dir``."""
        ...

    # What an agent that runs on a node needs (F3, deltasim.decisions).

    @property
    def last_grid_ns(self) -> int | None:
        """The instant of the last grid pause: t_dec of its step."""
        ...

    @property
    def now_ns(self) -> int:
        """The edge's clock: the instant ns-3 is paused at."""
        ...

    def submit_inference(self, node: str, job_id: int, exec_ns: int, power_w: float) -> Admission:
        """Queue the inference of a decision on ``node`` now."""
        ...

    def schedule(self, t_ns: int, fn: Callable[[], Sequence[Request]]) -> bool:
        """Run ``fn`` in the pause handler at ``t_ns``; False if at or after the end."""
        ...

    def decided(self, task_id: int, sent: SentAction) -> Sequence[Request]:
        """The ``PlaceTask`` of a task decided after its arrival (now)."""
        ...


class EdgeAgenticEnv:
    """Composition of a backend, the degradations and (from F2 on) the edge model."""

    def __init__(
        self,
        backend: Backend,
        degradations: Iterable[Degradation] = (),
        edge: EdgeModel | None = None,
    ) -> None:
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
        self.edge = edge
        self.last_timing = StepTiming(0.0)
        self._reports = ObservationBuilder()
        self._next_action_id = 1

    def reset(self, seed: int, workdir: Path) -> Observation:
        """Start an episode; return the first true observation."""
        self.observation_chain.reset(seed)
        self.action_chain.reset(seed)
        self._next_action_id = 1
        if self.edge is not None:
            self.edge.reset(seed)  # before ns-3 starts: its first pause goes to the edge
        t0 = time.perf_counter()
        obs = self.backend.start(seed, workdir)
        self.last_timing = StepTiming(time.perf_counter() - t0)
        self._reports = ObservationBuilder()  # nothing carries over between episodes
        return self._observation(obs)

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
        decision_id: int | None = None,
        agent_wait_ms: float = 0.0,
    ) -> list[SentAction]:
        """What the network gets for the ``actions`` ``agent`` decided on ``delivered``.

        Each action passes through the action degradations, and its
        ``delay_ms`` becomes t_apply - t_dec: its own delay, plus d_obs
        (``delivered.age_ms``), the wait for the agent (``agent_wait_ms``,
        per-task mode), Δ (``decision_ms``) and d_action (deltasim.timing).
        Each also gets the next ``action_id`` of the episode, and
        ``decision_id``, the decision that returned it.
        """
        sent = []
        for index, action in enumerate(actions):
            task_id = action.task_id if isinstance(action, PlaceTask) else None
            moved = self.action_chain.apply(
                action,
                ActionOrigin(agent=agent, k=k, t_ms=delivered.t_ms, index=index, task_id=task_id),
            )
            delays = Delays(
                agent_ms=action.delay_ms,
                observation_ms=delivered.age_ms,
                decision_ms=decision_ms,
                action_ms=moved.delay_ms - action.delay_ms,
                agent_wait_ms=agent_wait_ms,
            )
            total = moved.delay_ms + delivered.age_ms + agent_wait_ms + decision_ms
            sent.append(
                SentAction(
                    k,
                    agent,
                    replace(moved, delay_ms=total),
                    delays,
                    self._next_action_id,
                    decision_id,
                )
            )
            self._next_action_id += 1
        return sent

    def degradation_summary(self) -> dict[str, Mapping[str, Any]]:
        """Counters of each degradation for the episode, by name, in stage order."""
        return {**self.observation_chain.summary(), **self.action_chain.summary()}

    def step(self, sent: Sequence[SentAction]) -> StepResult:
        """Deliver the actions of this step (from :meth:`dispatch`); advance one period.

        ``SetPlacement`` actions go to the edge model, the others to the
        backend, each under its ``action_id``.
        """
        placements = [s for s in sent if isinstance(s.action, SetPlacement)]
        if placements:
            if self.edge is None:
                raise ActionError(
                    f"{placements[0].action!r}: SetPlacement needs the edge, and this "
                    "experiment has no edge section"
                )
            self.edge.place(placements)
        rest = [s for s in sent if not isinstance(s.action, SetPlacement)]
        t0 = time.perf_counter()
        result = self.backend.step([s.action for s in rest], [s.action_id for s in rest])
        self.last_timing = StepTiming(time.perf_counter() - t0)
        return replace(result, observation=self._observation(result.observation))

    def _observation(self, raw: Observation) -> Observation:
        """The typed reports of ``raw`` and, with the edge on, the edge's state."""
        obs = self._reports.build(raw)
        if self.edge is not None:
            obs = replace(obs, edge=self.edge.grid_view())
        return obs

    def close(self) -> BackendInfo:
        return self.backend.close()
