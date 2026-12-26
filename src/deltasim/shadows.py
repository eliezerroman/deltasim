# SPDX-License-Identifier: GPL-2.0-or-later
"""Shadows (F3, ADR-0003 decision 1): an LLM agent's question asked again, to measure it.

A shadow asks the question of each decision of its agent again and logs its
answer beside the agent's in ``shadows.csv``. It never acts, costs no
simulated time and occupies no node, so the network is the same with and
without shadows. Each has a use:

* ``observation``: the agent's model on the newest true observation at the
  instant the decision takes effect, t_apply = its end + d_action
  (deltasim.timing). On the control grid that is the observation of the last
  decision instant at or before t_apply, step ⌊(t_apply − 5 ms) / T⌋, without
  degradation; for a task, the edge at t_leave, with the newest true grid
  observation. The shadow asks at the pause of that step, or at a pause at
  t_leave. It measures what the time of the decision, and the degradations,
  cost: whether the agent would decide the same on what is true when its
  decision lands;
* ``model``: another model on the agent's own observation, at the decision.
  It measures the model.

Both keep the rest of the agent's question: its context at t_dec (the
policy in force, the task) and its seed, so the answers differ only by the
observation, or by the model. The two outcomes are compared after the
fallback of an invalid answer (ADR-0003, decision 7) with the agent's own
distance (deltasim.agents.llm): ``agrees`` when it is 0. A decision that
takes effect at or after the end of the episode has a row with status
``episode_ended``, and its observation shadow asks nothing.

The shadows' calls go through the cache under their own names
(``<agent>/<use>``), and are lines of llm_calls.jsonl, but they are never a
decision's calls, so they are not in Δ.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from deltasim.config.schema import ResolvedShadow
from deltasim.outputs.schema import SHADOWS
from deltasim.timing import DECISION_OFFSET_MS, NS_PER_MS, delay_ns
from deltasim.types import Observation

if TYPE_CHECKING:
    from deltasim.agents.llm import Asked, AsksLlm
    from deltasim.backends.ns3.edge_protocol import Request
    from deltasim.env import EdgeAgenticEnv
    from deltasim.llm import Llm
    from deltasim.timing import ScheduledAgent

__all__ = ["ShadowRow", "Shadows", "write_shadows"]

OK, INVALID, ENDED = "ok", "invalid", "episode_ended"


@dataclass
class ShadowRow:
    """One shadow of one decision; a row of ``shadows.csv``."""

    decision_id: int
    agent: str
    shadow: str
    use: str
    model: str
    k: int
    task_id: int | None
    agent_answer: Any
    status: str = ""
    reason: str = ""
    t_obs_ms: float | None = None
    answer: Any = None
    distance: float | None = None

    @property
    def agrees(self) -> bool | None:
        return None if self.distance is None else self.distance == 0

    def row(self) -> dict[str, object]:
        values: dict[str, object] = {
            "decision_id": self.decision_id,
            "agent": self.agent,
            "shadow": self.shadow,
            "use": self.use,
            "model": self.model,
            "k": self.k,
            "task_id": "" if self.task_id is None else self.task_id,
            "t_obs_ms": "" if self.t_obs_ms is None else f"{self.t_obs_ms:.6f}",
            "status": self.status,
            "reason": self.reason,
            "answer": "" if self.answer is None else compact(self.answer),
            "agent_answer": compact(self.agent_answer),
            "agrees": "" if self.agrees is None else str(self.agrees).lower(),
            "distance": "" if self.distance is None else f"{self.distance:.6g}",
        }
        return {name: values[name] for name in SHADOWS.header}


@dataclass
class _Pending:
    """A shadow waiting for the observation it asks on."""

    row: ShadowRow
    spec: ResolvedShadow
    agent: AsksLlm
    asked: Asked


class Shadows:
    """The shadows of one episode.

    Args:
        env: the episode's environment (its edge, for the pauses at t_leave,
            and its action degradations, for d_action).
        llm: the run's LLM service.
        scheduled: the episode's agents; those with ``shadows`` are followed.
        control_period_ms: T.
        sim_time_ms: the length of the episode.
    """

    def __init__(
        self,
        env: EdgeAgenticEnv,
        llm: Llm,
        scheduled: Sequence[ScheduledAgent],
        control_period_ms: int,
        sim_time_ms: int,
    ) -> None:
        from deltasim.degradations.delay import ActionDelay

        self.env = env
        self.llm = llm
        self.specs = {s.agent.name: tuple(s.shadows) for s in scheduled if s.shadows}
        self.rows: list[ShadowRow] = []
        self.period_ns = control_period_ms * NS_PER_MS
        self.end_ns = sim_time_ms * NS_PER_MS
        self.d_action_ns = delay_ns(
            sum(
                float(d.params["delay_ms"])
                for d in env.action_chain.items
                if isinstance(d, ActionDelay)
            )
        )
        self._llms = {
            spec.name: llm.for_agent(spec.name) for specs in self.specs.values() for spec in specs
        }
        self._waiting: dict[int, list[_Pending]] = {}  # by the step they ask at
        self._k = 0
        self._truth: Observation | None = None

    def __bool__(self) -> bool:
        return bool(self.specs)

    def step_at(self, t_ns: int) -> int:
        """The step of the last decision instant at or before ``t_ns`` (k·T + 5 ms)."""
        return (t_ns - round(DECISION_OFFSET_MS * NS_PER_MS)) // self.period_ns

    # -- as the episode runs ----------------------------------------------------------

    def observe(self, k: int, truth: Observation) -> None:
        """Step ``k`` and its true observation: the observation shadows due now ask."""
        self._k, self._truth = k, truth
        for p in self._waiting.pop(k, []):
            self._ask(p, truth, (k, truth.t_ms, None))

    def follow(self, decision: Any, agent: AsksLlm, asked: Asked, t_apply_ns: int) -> None:
        """A decision of ``agent`` that takes effect at ``t_apply_ns``: its shadows ask.

        ``decision`` is its row of decisions.csv (deltasim.decisions.Decision).
        """
        d = decision
        for spec in self.specs.get(d.agent, ()):
            row = ShadowRow(
                d.decision_id, d.agent, spec.name, spec.use, spec.model, d.k, d.task_id,
                asked.outcome,
            )  # fmt: skip
            self.rows.append(row)
            p = _Pending(row, spec, agent, asked)
            if spec.use == "model":
                t_obs = d.t_obs_ns / NS_PER_MS
                t_ms = d.t_dec_ns / NS_PER_MS if d.task_id is not None else t_obs
                self._ask(p, None, (d.k, t_ms, d.task_id), t_obs)
            elif t_apply_ns >= self.end_ns:
                self._ended(row)
            elif d.task_id is None:
                k = self.step_at(t_apply_ns)
                if k > self._k:
                    self._waiting.setdefault(k, []).append(p)
                else:
                    assert k == self._k and self._truth is not None, "t_apply is after t_dec"
                    self._ask(p, self._truth, (k, self._truth.t_ms, None))
            else:
                self._at_leave(p, t_apply_ns)

    def _at_leave(self, p: _Pending, t_leave_ns: int) -> None:
        """Ask at the pause at t_leave, on the edge then (ns-3 is woken for it)."""
        edge = self.env.edge
        assert edge is not None, "a task needs the edge"

        def ask() -> list[Request]:
            assert self._truth is not None, "a task arrives after the first observation"
            view = edge.view()
            obs = replace(self._truth, edge=view)
            self._ask(p, obs, (self._k, view.t_ms, p.row.task_id), view.t_ms)
            return []

        if t_leave_ns == edge.now_ns:
            ask()
        elif not edge.schedule(t_leave_ns, ask):
            self._ended(p.row)

    def finish(self) -> None:
        """The end of the episode: the shadows still waiting never ask."""
        for pending in self._waiting.values():
            for p in pending:
                self._ended(p.row)
        self._waiting = {}

    # -- the parts --------------------------------------------------------------------

    def _ask(
        self,
        p: _Pending,
        obs: Observation | None,
        step: tuple[int, float, int | None],
        t_obs_ms: float | None = None,
    ) -> None:
        """Ask ``p``'s question again: on ``obs`` (observation), or as it was (model)."""
        row = p.row
        row.t_obs_ms = obs.t_ms if t_obs_ms is None and obs is not None else t_obs_ms
        context = p.asked.question.context
        question = p.asked.question if obs is None else p.agent.question(obs, context)
        if question is None:
            row.status, row.reason = INVALID, "the observation has nothing to ask about"
            return
        before = self.llm.step
        self.llm.at(*step)
        try:
            shadow = p.agent.ask(question, model=p.spec.model, llm=self._llms[p.spec.name])
        finally:
            self.llm.take_calls(p.spec.name)  # not a decision's calls: no Δ
            self.llm.at(*before)
        row.status = INVALID if shadow.answer.invalid else OK
        row.reason = shadow.answer.invalid or ""
        row.answer = shadow.outcome
        row.distance = p.agent.distance(shadow.outcome, p.asked.outcome)

    @staticmethod
    def _ended(row: ShadowRow) -> None:
        row.status = ENDED
        row.reason = "the decision takes effect at or after the end of the episode"

    # -- after the episode ------------------------------------------------------------

    def summary(self) -> dict[str, object]:
        """``agreement_observation`` and ``agreement_model`` of ``summary.csv``."""
        return {f"agreement_{use}": agreement(self.rows, use) for use in ("observation", "model")}


def agreement(rows: Sequence[ShadowRow], use: str) -> float | None:
    """The share of the decisions a shadow of ``use`` answered on which it agrees."""
    answered = [r.agrees for r in rows if r.use == use and r.agrees is not None]
    return round(sum(answered) / len(answered), 6) if answered else None


NO_SHADOWS: dict[str, object] = {"agreement_observation": None, "agreement_model": None}


def compact(value: Any) -> str:
    """An outcome as compact JSON: a UE's IMSI as the key, in order."""
    if isinstance(value, dict):
        value = {str(k): value[k] for k in sorted(value)}
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def write_shadows(rows: Sequence[ShadowRow], path: Path) -> None:
    """``shadows.csv``: one row per shadow and decision, in the order of the decisions."""
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SHADOWS.header)
        writer.writeheader()
        writer.writerows(r.row() for r in sorted(rows, key=lambda r: r.decision_id))
