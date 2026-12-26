# SPDX-License-Identifier: GPL-2.0-or-later
"""actions.csv: every action an agent sent, and what became of it.

The environment numbers actions 1, 2, ... in the order it sends them during an
episode (``SentAction.action_id``). The ns-3 ControlBridge records each action
it gets in ``applied.csv`` under that number, and the edge model does the same
for each ``SetPlacement`` (deltasim.edge.placement). Joining them shows, for
every decision, when it was observed, decided, due and applied, and catches an
action lost or mistimed on the way. An agent that decides per task sends one
``PlaceTask`` per task; the edge model records it too.
"""

from __future__ import annotations

import csv
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path

from deltasim.outputs.schema import ACTIONS
from deltasim.timing import NS_PER_MS, AppliedAction, SentAction, delay_ns
from deltasim.types import Action, PlaceTask, SetLteSplit, SetPlacement

__all__ = ["APPLIED_FILE", "SentAction", "format_delay", "write_actions"]

APPLIED_FILE = "applied.csv"


def _ms(ns: str | int | None) -> str:
    return f"{int(ns) / NS_PER_MS:.6f}" if ns not in ("", None) else ""


def format_delay(ms: float) -> str:
    """A delay in ms to the nanosecond, without trailing zeros: 250, 0, 12.5."""
    text = f"{ms:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


EDGE_ACTIONS = (SetPlacement, PlaceTask)
"""The actions that go to the edge model, not to ns-3."""


def _fields(action: Action) -> tuple[object, object, object, object, object]:
    """imsi, lte_fraction, target, task_class, task_id."""
    if isinstance(action, SetLteSplit):
        return action.imsi, action.lte_fraction, "", "", ""
    if isinstance(action, SetPlacement):
        return action.imsi, "", action.target, action.task_class or "", ""
    if isinstance(action, PlaceTask):
        return "", "", action.target, "", action.task_id
    return "", "", "", "", ""


def _ns3_problem(action_id: int, s: SentAction, row: Mapping[str, str]) -> str | None:
    if isinstance(s.action, SetLteSplit) and (
        int(row["imsi"]) != s.action.imsi
        or abs(float(row["lte_fraction"]) - s.action.lte_fraction) > 1e-12
    ):
        return f"action {action_id}: ns-3 recorded {dict(row)}, not {s.action!r}"
    scheduled = int(row["t_apply_ns"]) - int(row["t_dec_ns"])
    if scheduled != delay_ns(s.action.delay_ms):
        return (
            f"action {action_id}: ns-3 scheduled it {scheduled / NS_PER_MS} ms after "
            f"t_dec, not {s.action.delay_ms} ms"
        )
    return None


def write_actions(
    sent: Sequence[SentAction],
    workdir: Path | None,
    out_file: Path,
    *,
    open_loop: bool = False,
    edge_applied: Mapping[int, AppliedAction] | None = None,
) -> list[str]:
    """Write ``out_file``; return integrity problems (empty when all is well).

    Without an ``applied.csv`` (a backend that applies nothing, or a run that
    never started) the ns-3 columns stay empty and nothing is checked. With
    ``open_loop`` (the replay backend) every action's status is ``open_loop``.
    ``edge_applied`` is what the edge model did with each ``SetPlacement``
    and ``PlaceTask``, by ``action_id``; ``None`` when the edge is off.
    """
    applied: dict[int, dict[str, str]] = {}
    problems: list[str] = []
    repeated = sorted(i for i, n in Counter(s.action_id for s in sent).items() if n > 1)
    if repeated:
        problems.append(f"action ids sent more than once: {repeated}")
    applied_path = workdir / APPLIED_FILE if workdir else None
    if applied_path is not None and applied_path.is_file():
        with applied_path.open(newline="") as fh:
            for row in csv.DictReader(fh):
                action_id = int(row["action_id"])
                if action_id in applied:
                    problems.append(f"action {action_id} recorded twice in {APPLIED_FILE}")
                applied[action_id] = row
        check = True
    else:
        check = False

    with out_file.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(ACTIONS.header)
        for s in sent:
            action_id = s.action_id
            imsi, fraction, target, task_class, task_id = _fields(s.action)
            if isinstance(s.action, EDGE_ACTIONS):
                t_obs = ""
                t_dec, t_apply, t_applied, status = _edge_columns(
                    action_id, s, edge_applied, problems
                )
            else:
                row = applied.get(action_id, {})
                if check and not row:
                    problems.append(f"action {action_id} ({s.action!r}) never reached ns-3")
                elif row:
                    problem = _ns3_problem(action_id, s, row)
                    if problem:
                        problems.append(problem)
                t_obs = row.get("t_obs_ms", "")
                t_dec, t_apply, t_applied = (
                    _ms(row.get(c, "")) for c in ("t_dec_ns", "t_apply_ns", "t_applied_ns")
                )
                status = row.get("status", "missing" if check else "")
            d = s.delays
            writer.writerow(
                [
                    action_id,
                    s.k,
                    s.agent,
                    type(s.action).__name__,
                    imsi,
                    fraction,
                    format_delay(s.action.delay_ms),
                    format_delay(d.agent_ms),
                    format_delay(d.observation_ms),
                    format_delay(d.decision_ms),
                    format_delay(d.action_ms),
                    t_obs,
                    t_dec,
                    t_apply,
                    t_applied,
                    "open_loop" if open_loop else status,
                    target,
                    task_class,
                    task_id,
                    "" if s.decision_id is None else s.decision_id,
                    format_delay(d.agent_wait_ms),
                ]
            )
    to_ns3 = {s.action_id for s in sent if not isinstance(s.action, EDGE_ACTIONS)}
    extra = sorted(set(applied) - to_ns3)
    if extra:
        problems.append(f"{APPLIED_FILE} has actions that were not sent to ns-3: {extra}")
    to_edge = {s.action_id for s in sent if isinstance(s.action, EDGE_ACTIONS)}
    extra = sorted(set(edge_applied or {}) - to_edge)
    if extra:
        problems.append(f"the edge model recorded actions that were not sent to it: {extra}")
    return problems


def _edge_columns(
    action_id: int,
    s: SentAction,
    edge_applied: Mapping[int, AppliedAction] | None,
    problems: list[str],
) -> tuple[str, str, str, str]:
    """t_dec, t_apply, t_applied and status of an edge action, from the edge model."""
    if edge_applied is None:
        return "", "", "", ""
    record = edge_applied.get(action_id)
    if record is None:
        problems.append(f"action {action_id} ({s.action!r}) never reached the edge model")
        return "", "", "", "missing"
    if record.t_apply_ns - record.t_dec_ns != delay_ns(s.action.delay_ms):
        problems.append(
            f"action {action_id}: the edge model applied it "
            f"{(record.t_apply_ns - record.t_dec_ns) / NS_PER_MS} ms after t_dec, "
            f"not {s.action.delay_ms} ms"
        )
    return (
        _ms(record.t_dec_ns),
        _ms(record.t_apply_ns),
        _ms(record.t_applied_ns),
        record.status,
    )
