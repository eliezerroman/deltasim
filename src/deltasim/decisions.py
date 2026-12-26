# SPDX-License-Identifier: GPL-2.0-or-later
"""The decisions of an episode and their decision time Δ (F3, ADR-0003 decisions 2 to 5).

A decision is one call of an agent's ``decide`` at a decision instant, or of
``decide_task`` for a task. Its Δ is the agent's fixed ``decision_ms``, or,
with ``decision_ms: profile``, the time of the tokens of its LLM calls on
the hardware of its LLM profile, plus the wait in the queue of the node it
runs on (``runs_on``):

    t_enter = t_dec + d_obs                         the observation reaches the agent
    t_take  = t_enter + agent wait                  the agent takes it (below)
    Δ_inf   = calls·t_0 + Σn_in/r_p + Σn_out/r_d    deltasim.edge.inference
    Δ       = t_queue + Δ_inf
    t_apply = t_dec + agent delay + d_obs + agent wait + Δ + d_action   (deltasim.timing)

n_in and n_out are the ``usage`` of the cached answers, so Δ is the same on
any machine and in a replay. A decision without LLM calls has Δ = 0 and
occupies no node.

An agent decides one thing at a time, from t_take to the end of its
decision, and a decision in progress always finishes (ADR-0003, decision 2):

* at a decision instant, a step whose observation reaches the agent before
  its previous decision ends is skipped: the agent is not called, and the
  step is a row with status ``busy``. When free, it decides at its next step;
* a task that reaches the agent (at its arrival + d_obs) while it is busy
  waits in the agent's FIFO queue, with the edge as it was at the arrival,
  and the agent takes it when free: t_take = max(arrival + d_obs, t_free).
  ``decide_task`` is called then, so a task still waiting at the end of the
  episode costs no LLM call. With ``runs_on: device`` each UE's instance has
  its own queue.

A per-task agent decides its tasks; its ``decide`` at a decision instant is
a decision only when it returns actions or asks the LLM, and it is not
called while the agent is busy with a task.

The inference of an agent that runs on a node is a job in that node's FIFO
queue, beside the tasks (deltasim.edge.node), from t_take. Without
``runs_on`` there is no queue (t_queue = 0), and the energy of the inference
is only in ``decisions.csv``. With d_obs > 0, t_enter comes after the
decision instant: the job is queued in a pause ns-3 is woken for
(``EdgeCoSim.schedule``) and the decision's actions are sent from there,
with the same t_apply. A ``SetLteSplit`` of such a decision would reach
ns-3 after the pause it was decided at, which the ns-3 side does not take,
so it stops the episode, and so does a d_obs as long as the period of such
an agent (whether it is busy at its next step is then not known).

Every decision of every agent, and every skipped step, is a row of
``decisions.csv`` (deltasim.outputs.schema.DECISIONS). The shadows of an
LLM agent (deltasim.shadows) follow each of its decisions once its end, and
so t_apply, is known.
"""

from __future__ import annotations

import csv
import sys
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from deltasim.config.edge import DEVICE
from deltasim.config.llm import ResolvedLlmProfile
from deltasim.degradations.base import derive_seed
from deltasim.edge.inference import InferenceCost, inference_cost
from deltasim.edge.profiles import MeasuredLlmProfile, fingerprint
from deltasim.edge.resolved import device_from_dump, llm_profile_from_dump
from deltasim.outputs.schema import DECISIONS
from deltasim.timing import DECISION_OFFSET_MS, NS_PER_MS, SentAction, delay_ns
from deltasim.types import (
    Action,
    ActionError,
    Observation,
    PlaceTask,
    SetLteSplit,
    SetPlacement,
    TaskView,
)

if TYPE_CHECKING:
    from deltasim.agents import Agent
    from deltasim.backends.ns3.edge_protocol import Request
    from deltasim.env import EdgeAgenticEnv
    from deltasim.llm.service import Llm, LlmCall
    from deltasim.shadows import Shadows
    from deltasim.timing import ScheduledAgent

__all__ = [
    "Decision",
    "DecisionCost",
    "Decisions",
    "instance_seed",
    "write_decisions",
]

INSTANCE_SEED_BITS = 31
"""An instance's seed fits in 31 bits, like the seeds agents pass to an LLM server."""


def instance_seed(episode_seed: int, agent: str, imsi: int) -> int:
    """The seed of the instance of ``agent`` on UE ``imsi`` (``runs_on: device``).

    Each instance draws apart from the others, and the same in every run:
    derived from the episode's seed and the instance's name, like a
    degradation's seed (deltasim.degradations.base.derive_seed).
    """
    seed: int = derive_seed(episode_seed, f"{agent}/ue-{imsi}")
    return seed % (1 << INSTANCE_SEED_BITS)


class DecisionCost:
    """Δ_inf of the decisions of an agent with ``decision_ms: profile``.

    Args:
        resolved: the agent's LLM profile and its device, as the resolved
            config keeps them.
    """

    def __init__(self, resolved: ResolvedLlmProfile) -> None:
        self.profile = llm_profile_from_dump(resolved.profile)
        self.device = device_from_dump(resolved.device)
        self.weights_bytes = resolved.weights_bytes
        self.name = self.profile.name
        self.fingerprint = fingerprint(self.profile)

    def inference(self, calls: Sequence[LlmCall], agent: str, where: str) -> InferenceCost:
        """The job of a decision with these calls; checks they are for the profile's model."""
        file = self.profile.model.file
        tokens = []
        for c in calls:
            if c.file != file:
                raise ActionError(
                    f"agent '{agent}' {where} asked model '{c.model}' ({c.file}), but its LLM "
                    f"profile '{self.name}' is for {file}: Δ would be the time of another "
                    "model; ask the profile's model, or give the agent a profile of this one"
                )
            if c.n_in is None or c.n_out is None:
                raise ActionError(
                    f"agent '{agent}' {where}: the answer of model '{c.model}' has no "
                    "usage.prompt_tokens and usage.completion_tokens, which Δ needs"
                )
            tokens.append((c.n_in, c.n_out))
        return inference_cost(self.profile, self.device, tokens, self.weights_bytes)

    def outside_fit(self, calls: Sequence[LlmCall]) -> bool:
        """Whether a call's tokens fall outside the range a measured profile was fitted on."""
        p = self.profile
        if not isinstance(p, MeasuredLlmProfile):
            return False
        for c in calls:
            for n, bounds in ((c.n_in, p.fitted_n_in), (c.n_out, p.fitted_n_out)):
                if n is not None and bounds is not None and not bounds[0] <= n <= bounds[1]:
                    return True
        return False

    def fitted(self) -> str:
        p = self.profile
        if not isinstance(p, MeasuredLlmProfile):
            return ""
        parts = [
            f"{lo}-{hi} tokens {side}"
            for side, bounds in (("in", p.fitted_n_in), ("out", p.fitted_n_out))
            if bounds is not None
            for lo, hi in [bounds]
        ]
        return " and ".join(parts)


@dataclass
class Decision:
    """One decision, filled in as the episode runs; a row of ``decisions.csv``.

    A skipped step is a row too, with status ``busy``: no calls, no start
    and no end.
    """

    decision_id: int
    agent: str
    k: int
    task_id: int | None
    imsi: int | None
    node: str | None
    t_dec_ns: int
    t_obs_ns: int
    d_obs_ns: int
    calls: Sequence[LlmCall] = ()
    wait_ns: int = 0
    fixed_ms: float | None = None
    cost: InferenceCost | None = None
    start_ns: int | None = None
    end_ns: int | None = None
    actions: int = 0
    outside_fit: bool = False
    status: str = "ok"
    reasons: list[str] = field(default_factory=list)
    wall_s: float = 0.0
    follow: tuple[Any, Any] | None = field(default=None, repr=False)
    """An LLM agent and what it asked (deltasim.agents.llm.Asked), for its shadows."""

    @property
    def t_enter_ns(self) -> int:
        """When the observation reaches the agent: t_dec + d_obs."""
        return self.t_dec_ns + self.d_obs_ns

    @property
    def t_take_ns(self) -> int:
        """When the agent takes the decision: t_enter + the wait for the agent."""
        return self.t_enter_ns + self.wait_ns

    @property
    def decision_ns(self) -> int | None:
        """Δ, or None for a decision whose inference never entered its node."""
        return None if self.end_ns is None else self.end_ns - self.t_take_ns

    @property
    def where(self) -> str:
        """How messages name the decision."""
        if self.task_id is not None:
            return f"for task {self.task_id} at t={_ms_text(self.t_dec_ns)} ms"
        return f"at step {self.k} (t={_ms_text(self.t_dec_ns)} ms)"

    def row(self) -> dict[str, object]:
        cost, calls = self.cost, self.calls
        queue = None
        if cost is not None and self.start_ns is not None:
            queue = self.start_ns - self.t_take_ns
        values: dict[str, object] = {
            "decision_id": self.decision_id,
            "agent": self.agent,
            "k": self.k,
            "task_id": "" if self.task_id is None else self.task_id,
            "imsi": "" if self.imsi is None else self.imsi,
            "node": self.node or "",
            "t_dec_ms": _ms(self.t_dec_ns),
            "t_obs_ms": _ms(self.t_obs_ns),
            "t_enter_ms": _ms(self.t_enter_ns),
            "agent_wait_ms": "" if self.status == BUSY else _ms(self.wait_ns),
            "start_ms": _ms(self.start_ns),
            "end_ms": _ms(self.end_ns),
            "queue_ms": _ms(queue),
            "t0_ms": _ms(cost.t0_ns if cost else None),
            "prefill_ms": _ms(cost.prefill_ns if cost else None),
            "decode_ms": _ms(cost.decode_ns if cost else None),
            "decision_ms": _ms(self.decision_ns),
            "calls": len(calls),
            "n_in": sum(c.n_in or 0 for c in calls),
            "n_out": sum(c.n_out or 0 for c in calls),
            "cache_hits": sum(c.hit for c in calls),
            "cache_misses": sum(not c.hit for c in calls),
            "energy_j": "" if cost is None or self.end_ns is None else _num(_energy(self)),
            "obs_age_ms": _ms(None if self.end_ns is None else self.end_ns - self.t_obs_ns),
            "outside_fit": str(self.outside_fit).lower() if cost is not None else "",
            "actions": self.actions,
            "status": self.status,
            "reason": "; ".join(self.reasons),
            "wall_ms": f"{self.wall_s * 1000:.3f}",
        }
        return {name: values[name] for name in DECISIONS.header}


def _energy(d: Decision) -> float:
    """Energy above idle of the inference; none for a decision without calls."""
    assert d.cost is not None
    return d.cost.incremental_energy_j if d.cost.exec_ns else 0.0


BUSY = "busy"
"""The status of a skipped step: the agent was still deciding (ADR-0003, decision 2)."""

Key = tuple[str, int | None]
"""Who decides one thing at a time: an agent, or its instance on one UE."""

Ask = Callable[[], "tuple[PlaceTask, float, Agent]"]
"""Calls ``decide_task`` for one task; returns the answer, the wall time it took and
the agent (or instance) that decided."""


@dataclass(frozen=True)
class _Waiting:
    """A task that reached a busy agent, waiting in its queue."""

    k: int
    obs: Observation
    s: ScheduledAgent
    task: TaskView
    ask: Ask
    arrival_ns: int

    @property
    def ready_ns(self) -> int:
        """When the task and the observation reach the agent: arrival + d_obs."""
        return self.arrival_ns + delay_ns(self.obs.age_ms)


class Decisions:
    """The decisions of one episode: Δ of each, who is busy, the jobs on the nodes, the rows.

    Args:
        env: the episode's environment (``dispatch``, and its edge model).
        sent: the episode's list of sent actions; actions sent after their
            decision instant (d_obs > 0 on a node, or a task that waited)
            are added here.
        llm: the run's LLM service, whose calls each decision takes; None
            without an ``llm`` section.
        control_period_ms: T, for the decision instant k·T + 5 ms without the edge.
        shadows: the episode's shadows, which follow the decisions of LLM
            agents; None without any.
    """

    def __init__(
        self,
        env: EdgeAgenticEnv,
        sent: list[SentAction],
        llm: Llm | None,
        control_period_ms: int,
        shadows: Shadows | None = None,
    ) -> None:
        self.env = env
        self.sent = sent
        self.llm = llm
        self.period_ms = control_period_ms
        self.shadows = shadows
        self.rows: list[Decision] = []
        self._busy: dict[Key, Decision] = {}  # the last decision each agent took
        self._pending: dict[Key, Decision | _Waiting] = {}  # to start at a later pause
        self._queue: dict[Key, deque[_Waiting]] = {}
        self._warned: set[str] = set()
        self._warned_busy: set[str] = set()

    @property
    def outside_fit(self) -> int:
        return sum(d.outside_fit for d in self.rows)

    def begin(self, agent: str) -> None:
        """A decision of ``agent`` starts: calls made before it are not its own."""
        if self.llm is not None:
            self.llm.take_calls(agent)

    def free(self, key: Key, t_ns: int) -> bool:
        """Whether ``key`` can take, at ``t_ns``, a decision whose observation reaches it then.

        Not while a decision of it waits for a later pause, or a task waits
        in its queue, or its last decision ends after ``t_ns``.
        """
        if key in self._pending or self._queue.get(key):
            return False
        before = self._busy.get(key)
        return before is None or before.end_ns is None or before.end_ns <= t_ns

    # -- at a decision instant ------------------------------------------------------

    def _grid_t_dec(self, k: int) -> int:
        edge = self.env.edge
        grid_ns = edge.last_grid_ns if edge is not None else None
        if grid_ns is not None:
            return grid_ns
        return k * self.period_ms * NS_PER_MS + round(DECISION_OFFSET_MS * NS_PER_MS)

    def skip(self, k: int, delivered: Observation, s: ScheduledAgent) -> bool:
        """Whether ``s``, due at step ``k``, is still busy when the step's observation reaches it.

        Then it is not called. The step of an agent that decides per step is
        a row with status ``busy``; a per-task agent, busy with its tasks,
        just misses the step.
        """
        name = s.agent.name
        key = (name, None)
        t_dec = self._grid_t_dec(k)
        d_obs = delay_ns(delivered.age_ms)
        pending = self._pending.get(key)
        per_task = s.agent.decision_mode == "per_task"
        if isinstance(pending, Decision) and not per_task:
            raise ActionError(
                f"agent '{name}' runs on '{s.runs_on}', and the observation of step {k} "
                f"reaches it {d_obs / NS_PER_MS:g} ms late, not less than its period: its "
                f"decision {pending.where} has not yet entered the queue of '{s.runs_on}', so "
                "whether it is busy now is not known. Not modelled; lengthen period_ms "
                "beyond the delay, or shorten the delay"
            )
        if self.free(key, t_dec + d_obs):
            return False
        if per_task:
            return True
        before = self._busy[key]
        assert before.end_ns is not None, "free otherwise"
        d = Decision(
            decision_id=len(self.rows) + 1,
            agent=name,
            k=k,
            task_id=None,
            imsi=None,
            node=s.runs_on,
            t_dec_ns=t_dec,
            t_obs_ns=round(delivered.t_ms * NS_PER_MS),
            d_obs_ns=d_obs,
            status=BUSY,
            reasons=[
                f"busy with decision {before.decision_id} {before.where} until "
                f"t={_ms_text(before.end_ns)} ms"
            ],
        )
        self.rows.append(d)
        if name not in self._warned_busy:
            self._warned_busy.add(name)
            print(
                f"warning: agent '{name}' is still deciding (decision {before.decision_id}, "
                f"until t={_ms_text(before.end_ns)} ms) when its observation of step {k} "
                f"reaches it, at t={_ms_text(d.t_enter_ns)} ms, so it skips that step: a busy "
                "agent skips the steps that come while it decides (ADR-0003, decision 2). "
                "decisions.csv marks every skipped step (status busy); this warning is not "
                "repeated in the episode",
                file=sys.stderr,
            )
        return True

    def grid(
        self,
        k: int,
        delivered: Observation,
        s: ScheduledAgent,
        actions: Sequence[Action],
        wall_s: float,
    ) -> list[SentAction]:
        """The actions ``s`` decided at step ``k`` to send now; the rest are sent later."""
        name = s.agent.name
        calls = self._calls(name)
        if s.agent.decision_mode == "per_task" and not actions and not calls:
            return []  # it only looked: not a decision
        edge = self.env.edge
        d = self._new(s, k, None, None, self._grid_t_dec(k), delivered, wall_s, calls)
        d.follow = _asked(s.agent)
        key = (name, None)
        if s.cost is None:
            self._occupy(d, key)
            return self._send(d, s, delivered, actions)
        if s.runs_on is None or d.d_obs_ns == 0:
            self._enter(d, key)
            return self._send(d, s, delivered, actions)
        split = next((a for a in actions if isinstance(a, SetLteSplit)), None)
        if split is not None:
            raise ActionError(
                f"agent '{d.agent}' {d.where} returned {split!r}, but it runs on "
                f"'{s.runs_on}' and its observation is {d.d_obs_ns / NS_PER_MS:g} ms late, so "
                "its decision is sent at t_dec + d_obs, after ns-3 has gone on: ns-3 takes a "
                "SetLteSplit only at the pause it was decided at. Not modelled yet; use "
                "d_obs = 0, or no runs_on, for an agent that splits traffic"
            )
        assert edge is not None, "runs_on needs the edge (checked by the loader)"

        def later() -> list[Request]:
            del self._pending[key]
            self._enter(d, key)
            sent = self._send(d, s, delivered, actions)
            placements = [x for x in sent if isinstance(x.action, SetPlacement)]
            assert len(placements) == len(sent), "a SetLteSplit was refused above"
            if placements:
                edge.place(placements, t_dec_ns=d.t_dec_ns)
            self.sent.extend(sent)
            return self._advance(key)

        self._pending[key] = d
        if not edge.schedule(d.t_enter_ns, later):
            self._ended(d)
        return []

    # -- for a task -----------------------------------------------------------------

    def arrive(
        self, k: int, obs: Observation, s: ScheduledAgent, task: TaskView, ask: Ask
    ) -> SentAction | None:
        """A task arrives: the ``PlaceTask`` to send now, or None when it is sent later.

        Later: at t_enter (d_obs > 0 on a node), or when the agent, busy now,
        takes the task from its queue. ``ask`` calls the agent.
        """
        key = (s.agent.name, task.imsi if s.runs_on == DEVICE else None)
        w = _Waiting(k, obs, s, task, ask, round(task.arrival_ms * NS_PER_MS))
        if self.free(key, w.ready_ns):
            return self._decide(w, key)
        self._queue.setdefault(key, deque()).append(w)
        taken = self._advance(key)
        assert not taken, "a task that waits is taken after its arrival"
        return None

    def _decide(self, w: _Waiting, key: Key) -> SentAction | None:
        """``w``, taken by a free agent at its arrival (t_dec: the edge is paused there)."""
        edge = self.env.edge
        assert edge is not None, "deciding per task needs the edge"
        s, task = w.s, w.task
        answer, wall, agent = w.ask()
        calls = self._calls(s.agent.name)
        d = self._new(s, w.k, task.task_id, task.imsi, w.arrival_ns, w.obs, wall, calls)
        d.follow = _asked(agent)
        if s.cost is None:
            self._occupy(d, key)
            (sent,) = self._send(d, s, w.obs, [answer])
            return sent
        if s.runs_on is None or d.d_obs_ns == 0:
            self._enter(d, key)
            (sent,) = self._send(d, s, w.obs, [answer])
            return sent

        def later() -> list[Request]:
            del self._pending[key]
            self._enter(d, key)
            (sent,) = self._send(d, s, w.obs, [answer])
            self.sent.append(sent)
            return [*edge.decided(task.task_id, sent), *self._advance(key)]

        self._pending[key] = d
        if not edge.schedule(d.t_enter_ns, later):
            self._ended(d)
        return None

    def _advance(self, key: Key) -> list[Request]:
        """Take the tasks waiting for ``key`` that it can take now; schedule the next.

        The agent takes the next task at max(its arrival + d_obs, the end of
        the agent's last decision), at a pause ns-3 is woken for. A task it
        would take at or after the end of the episode is never decided.
        """
        edge = self.env.edge
        requests: list[Request] = []
        queue = self._queue.get(key)
        while queue and key not in self._pending:
            assert edge is not None, "deciding per task needs the edge"
            head = queue[0]
            before = self._busy.get(key)
            t_free = before.end_ns if before is not None and before.end_ns is not None else 0
            t_take = max(head.ready_ns, t_free)
            now = edge.now_ns
            if t_take < now:
                raise RuntimeError(
                    f"task {head.task.task_id} would be taken at {t_take} ns, before now"
                )
            if t_take == now:
                queue.popleft()
                requests += self._take(head, key)
                continue

            def take(head: _Waiting = head, queue: deque[_Waiting] = queue) -> list[Request]:
                del self._pending[key]
                assert queue[0] is head, "the queue is FIFO"
                queue.popleft()
                return [*self._take(head, key), *self._advance(key)]

            self._pending[key] = head  # what the agent does next is settled at t_take
            edge.schedule(t_take, take)  # never, if at or after the end of the episode
        return requests

    def _take(self, w: _Waiting, key: Key) -> list[Request]:
        """The agent takes ``w`` from its queue now; the task leaves after Δ."""
        edge = self.env.edge
        assert edge is not None, "deciding per task needs the edge"
        s, task = w.s, w.task
        answer, wall, agent = w.ask()
        calls = self._calls(s.agent.name)
        wait = edge.now_ns - w.ready_ns
        d = self._new(s, w.k, task.task_id, task.imsi, w.arrival_ns, w.obs, wall, calls, wait)
        d.follow = _asked(agent)
        if s.cost is None:
            self._occupy(d, key)
        else:
            self._enter(d, key)
        (sent,) = self._send(d, s, w.obs, [answer])
        self.sent.append(sent)
        return list(edge.decided(task.task_id, sent))

    # -- the parts ------------------------------------------------------------------

    def _calls(self, agent: str) -> list[LlmCall]:
        return self.llm.take_calls(agent) if self.llm is not None else []

    def _new(
        self,
        s: ScheduledAgent,
        k: int,
        task_id: int | None,
        imsi: int | None,
        t_dec_ns: int,
        obs: Observation,
        wall_s: float,
        calls: Sequence[LlmCall],
        wait_ns: int = 0,
    ) -> Decision:
        name = s.agent.name
        node = None
        if s.runs_on == DEVICE:
            from deltasim.edge.cosim import ue_node

            assert imsi is not None, "runs_on: device decides per task"
            node = ue_node(imsi)
        elif s.runs_on is not None:
            node = s.runs_on
        d = Decision(
            decision_id=len(self.rows) + 1,
            agent=name,
            k=k,
            task_id=task_id,
            imsi=imsi,
            node=node,
            t_dec_ns=t_dec_ns,
            t_obs_ns=round(obs.t_ms * NS_PER_MS),
            d_obs_ns=delay_ns(obs.age_ms),
            calls=calls,
            wait_ns=wait_ns,
            wall_s=wall_s,
        )
        invalid = [f"call {i}: {c.invalid}" for i, c in enumerate(calls, 1) if c.invalid]
        if invalid:
            d.status = "invalid"
            d.reasons += invalid
        self.rows.append(d)
        if s.cost is None:
            d.fixed_ms = s.decision_ms
            d.start_ns = d.t_take_ns
            d.end_ns = d.t_take_ns + delay_ns(s.decision_ms)
            return d
        d.cost = s.cost.inference(calls, name, d.where)
        if s.cost.outside_fit(calls):
            d.outside_fit = True
            if name not in self._warned:
                self._warned.add(name)
                tokens = ", ".join(f"{c.n_in} in and {c.n_out} out" for c in calls)
                print(
                    f"warning: agent '{name}' {d.where} asked {tokens} tokens, outside the "
                    f"range its LLM profile '{s.cost.name}' was fitted on ({s.cost.fitted()}): "
                    "its Δ is extrapolated. decisions.csv marks every such decision "
                    "(outside_fit); this warning is not repeated in the episode",
                    file=sys.stderr,
                )
        return d

    def _occupy(self, d: Decision, key: Key) -> None:
        """``key`` decides ``d`` until its end; it was free at t_take."""
        before = self._busy.get(key)
        if before is not None and before.end_ns is not None and d.t_take_ns < before.end_ns:
            raise RuntimeError(
                f"decision {d.decision_id} of agent '{d.agent}' starts at {d.t_take_ns} ns, "
                f"while its decision {before.decision_id} runs until {before.end_ns} ns"
            )
        self._busy[key] = d

    def _enter(self, d: Decision, key: Key) -> None:
        """The inference of ``d`` starts at t_take: queued on its node, if it has one."""
        assert d.cost is not None
        t_take = d.t_take_ns
        if d.node is None or d.cost.exec_ns == 0:
            d.start_ns, d.end_ns = t_take, t_take + d.cost.exec_ns
        else:
            edge = self.env.edge
            assert edge is not None, "runs_on needs the edge (checked by the loader)"
            if edge.now_ns != t_take:
                raise RuntimeError(
                    f"decision {d.decision_id} enters at {t_take} ns, but the edge is "
                    f"at {edge.now_ns} ns"
                )
            admission = edge.submit_inference(
                d.node, d.decision_id, d.cost.exec_ns, d.cost.task_power_w
            )
            if not admission.accepted:
                raise ActionError(
                    f"agent '{d.agent}' cannot decide {d.where}: node '{d.node}' refused its "
                    f"inference ({admission.reason}: the battery is at its minimum)"
                )
            d.start_ns, d.end_ns = admission.start_ns, admission.end_ns
        self._occupy(d, key)

    def _send(
        self,
        d: Decision,
        s: ScheduledAgent,
        obs: Observation,
        actions: Sequence[Action],
    ) -> list[SentAction]:
        if d.fixed_ms is not None:
            decision_ms = d.fixed_ms
        else:
            assert d.decision_ns is not None
            decision_ms = d.decision_ns / NS_PER_MS
        sent = self.env.dispatch(
            d.k,
            obs,
            d.agent,
            decision_ms,
            actions,
            decision_id=d.decision_id,
            agent_wait_ms=d.wait_ns / NS_PER_MS,
        )
        d.actions = len(sent)
        self._follow(d, sent)
        return sent

    def _follow(self, d: Decision, sent: Sequence[SentAction]) -> None:
        """The decision's end is known: its shadows ask, now or at t_apply."""
        follow, d.follow = d.follow, None
        if self.shadows is None or follow is None:
            return
        agent, asked = follow
        if sent:
            t_apply = d.t_dec_ns + delay_ns(sent[0].action.delay_ms)
        else:
            assert d.end_ns is not None, "a decision is sent once it has ended"
            t_apply = d.end_ns + self.shadows.d_action_ns
        self.shadows.follow(d, agent, asked, t_apply)

    @staticmethod
    def _ended(d: Decision) -> None:
        d.status = "episode_ended"
        d.reasons.append("its observation reaches the agent at or after the end of the episode")

    # -- after the episode ----------------------------------------------------------

    def summary(self) -> dict[str, object]:
        """The episode's decision columns of ``summary.csv``."""
        deltas = [d.decision_ns for d in self.rows if d.decision_ns is not None]
        return {
            "decisions": sum(d.status != BUSY for d in self.rows),
            "decision_mean_ms": round(sum(deltas) / len(deltas) / NS_PER_MS, 6) if deltas else None,
            "skipped_steps": sum(d.status == BUSY for d in self.rows),
            "invalid_answers": sum(d.status == "invalid" for d in self.rows),
        }


def _asked(agent: Agent) -> tuple[Any, Any] | None:
    """An LLM agent and the question it just asked, taken for its shadows; None otherwise."""
    from deltasim.agents.llm import AsksLlm

    if not isinstance(agent, AsksLlm):
        return None
    asked = agent.take_asked()
    return None if asked is None else (agent, asked)


def write_decisions(rows: Sequence[Decision], path: Path) -> None:
    """``decisions.csv``: one row per decision, in the order they were made."""
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=DECISIONS.header)
        writer.writeheader()
        writer.writerows(d.row() for d in rows)


def _ms(ns: int | None) -> str:
    return "" if ns is None else f"{ns / NS_PER_MS:.6f}"


def _ms_text(ns: int) -> str:
    return f"{ns / NS_PER_MS:g}"


def _num(value: float) -> str:
    return f"{value:.9g}"
