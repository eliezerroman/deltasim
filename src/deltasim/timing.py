# SPDX-License-Identifier: GPL-2.0-or-later
"""The time model: when agents decide and when their actions take effect.

ns-3 pauses at every decision point, t_dec = k·T + 5 ms, while the agents
decide (the lockstep of docs/explanation/architecture.md), so in simulated
time nothing happens between an observation and a decision. Every delay on
the way is therefore added to the moment the action takes effect, which the
ns-3 ControlBridge schedules with nanosecond resolution:

    t_apply = t_dec + agent delay + d_obs + agent wait + Δ + d_action

* agent delay: the ``delay_ms`` the agent put on the action itself;
* d_obs: how late the observation reached the agents (``obs.age_ms``, set by
  ``obs-delay``);
* agent wait: how long a task waited for its agent, busy with earlier
  decisions (per-task mode only; 0 otherwise);
* Δ: the agent's decision time: ``decision_ms`` of the agent in the
  experiment, or, with ``decision_ms: profile``, the time of its LLM calls
  on its LLM profile plus the wait in the queue of its node, for each
  decision (deltasim.decisions);
* d_action: how long the action took to reach the network (``action-delay``).

An agent also has a decision period (``period_ms``, a multiple of T): it
decides on the first observation and then every ``period_ms``. Δ may be
longer than the period: an agent decides one thing at a time, so it skips
the steps whose observation reaches it while it decides, and the tasks that
reach it then wait in its queue (ADR-0003, decision 2; deltasim.decisions).

For the network only the sum matters: an observation delay and an action
delay of the same length change the network in the same way. They differ in
what the agent knows: only d_obs shows in ``obs.age_ms``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from deltasim.agents import Agent
from deltasim.types import Action

if TYPE_CHECKING:
    from deltasim.config.schema import ResolvedShadow
    from deltasim.decisions import DecisionCost

DECISION_OFFSET_MS = 5
"""t_dec - t_k: ns-O-RAN's margin for the reports to be written, the default of
the ns-3 ControlBridge (``control-bridge.cc``, ``MilliSeconds(5)``)."""


@dataclass(frozen=True)
class ScheduledAgent:
    """An agent and when it decides.

    Attributes:
        agent: the agent.
        every: it decides at control steps 1, 1 + every, 1 + 2·every, ...
            (``period_ms`` / T).
        decision_ms: Δ, its decision time in simulated ms, when it is fixed.
        cost: with ``decision_ms: profile``, how long each decision takes
            (its LLM profile); then ``decision_ms`` is not used.
        runs_on: the node it runs on: ``device`` or a host; None for none.
        instances: with ``runs_on: device``, an instance of the agent per UE
            (by IMSI), each deciding the tasks of its UE; ``agent`` is then
            only their template.
        shadows: an LLM agent's shadows (deltasim.shadows), which ask its
            questions again and never act.
    """

    agent: Agent
    every: int = 1
    decision_ms: float = 0.0
    cost: DecisionCost | None = None
    runs_on: str | None = None
    instances: Mapping[int, Agent] = field(default_factory=dict)
    shadows: Sequence[ResolvedShadow] = ()

    def __post_init__(self) -> None:
        if isinstance(self.every, bool) or not isinstance(self.every, int) or self.every < 1:
            raise ValueError(f"every must be an integer >= 1, not {self.every!r}")
        if not (math.isfinite(self.decision_ms) and self.decision_ms >= 0):
            raise ValueError(f"decision_ms must be a finite number >= 0, not {self.decision_ms!r}")

    def due(self, k: int) -> bool:
        """Whether the agent decides at control step ``k`` (from 1)."""
        return (k - 1) % self.every == 0


@dataclass(frozen=True)
class Delays:
    """The parts of an action's delay, in ms; ``total_ms`` is t_apply - t_dec."""

    agent_ms: float = 0.0
    observation_ms: float = 0.0
    decision_ms: float = 0.0
    action_ms: float = 0.0
    agent_wait_ms: float = 0.0

    @property
    def total_ms(self) -> float:
        return (
            self.agent_ms
            + self.observation_ms
            + self.agent_wait_ms
            + self.decision_ms
            + self.action_ms
        )


@dataclass(frozen=True)
class SentAction:
    """An action as the network gets it, and where its delay comes from.

    Attributes:
        k: control step at which the agent decided it.
        agent: name of the agent.
        action: the action sent to the backend; its ``delay_ms`` is
            ``delays.total_ms``.
        delays: the parts of that delay.
        action_id: 1, 2, ... in the order the environment sent the actions of
            the episode. The ns-3 ``ControlBridge`` (``applied.csv``) and the
            edge model record each action under it, so ``actions.csv`` can
            join them.
        decision_id: the decision that returned it (``decisions.csv``).
    """

    k: int
    agent: str
    action: Action
    delays: Delays
    action_id: int
    decision_id: int | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.action_id, bool)
            or not isinstance(self.action_id, int)
            or self.action_id < 1
        ):
            raise ValueError(f"action_id must be an integer >= 1, not {self.action_id!r}")
        if abs(self.action.delay_ms - self.delays.total_ms) > 1e-6:  # 1 ns
            raise ValueError(
                f"{self.action!r}: delay_ms is not the sum of its parts ({self.delays})"
            )


NS_PER_MS = 1_000_000


def delay_ns(delay_ms: float) -> int:
    """An action's delay in whole nanoseconds, rounded as the ns-3 backend sends it."""
    return round(delay_ms * NS_PER_MS)


@dataclass(frozen=True)
class AppliedAction:
    """What became of an action that does not go to ns-3 (``SetPlacement``, ``PlaceTask``).

    The same facts the ns-3 ``ControlBridge`` writes to ``applied.csv`` for
    the actions it applies, so that ``actions.csv`` joins both alike.

    Attributes:
        action_id: the action's ``SentAction.action_id``.
        t_dec_ns: decision instant: the grid pause at which it was sent, or,
            for a ``PlaceTask``, its task's arrival.
        t_apply_ns: instant it was due, ``t_dec_ns`` + its delay.
        t_applied_ns: instant it took effect; ``None`` if it did not.
        status: ``applied``, or ``episode_ended`` if it was due at or after
            the end of the episode.
    """

    action_id: int
    t_dec_ns: int
    t_apply_ns: int
    t_applied_ns: int | None
    status: str
