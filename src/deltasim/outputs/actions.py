# SPDX-License-Identifier: GPL-2.0-or-later
"""actions.csv: every action an agent sent, and what ns-3 did with it.

The backend numbers actions 1, 2, ... in the order it receives them during an
episode; the ns-3 ControlBridge records each one in ``applied.csv`` under that
number. Joining both shows, for every decision, when it was observed, decided,
due and applied, and catches an action lost or mistimed on the way.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

from deltasim.outputs.schema import ACTIONS
from deltasim.timing import SentAction
from deltasim.types import Action, SetLteSplit

__all__ = ["APPLIED_FILE", "SentAction", "format_delay", "write_actions"]

APPLIED_FILE = "applied.csv"
NS_PER_MS = 1_000_000


def _ms(ns: str) -> str:
    return f"{int(ns) / NS_PER_MS:.6f}" if ns else ""


def format_delay(ms: float) -> str:
    """A delay in ms to the nanosecond, without trailing zeros: 250, 0, 12.5."""
    text = f"{ms:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _fields(action: Action) -> tuple[object, object]:
    if isinstance(action, SetLteSplit):
        return action.imsi, action.lte_fraction
    return "", ""


def write_actions(
    sent: Sequence[SentAction], workdir: Path | None, out_file: Path, *, open_loop: bool = False
) -> list[str]:
    """Write ``out_file``; return integrity problems (empty when all is well).

    Without an ``applied.csv`` (a backend that applies nothing, or a run that
    never started) the ns-3 columns stay empty and nothing is checked. With
    ``open_loop`` (the replay backend) every action's status is ``open_loop``.
    """
    applied: dict[int, dict[str, str]] = {}
    problems: list[str] = []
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
        for action_id, s in enumerate(sent, start=1):
            imsi, fraction = _fields(s.action)
            row = applied.get(action_id, {})
            if check and not row:
                problems.append(f"action {action_id} ({s.action!r}) never reached ns-3")
            elif (
                row
                and isinstance(s.action, SetLteSplit)
                and (
                    int(row["imsi"]) != s.action.imsi
                    or abs(float(row["lte_fraction"]) - s.action.lte_fraction) > 1e-12
                )
            ):
                problems.append(f"action {action_id}: ns-3 recorded {row}, not {s.action!r}")
            elif row and int(row["t_apply_ns"]) - int(row["t_dec_ns"]) != round(
                s.action.delay_ms * NS_PER_MS
            ):
                problems.append(
                    f"action {action_id}: ns-3 scheduled it "
                    f"{(int(row['t_apply_ns']) - int(row['t_dec_ns'])) / NS_PER_MS} ms after "
                    f"t_dec, not {s.action.delay_ms} ms"
                )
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
                    row.get("t_obs_ms", ""),
                    _ms(row.get("t_dec_ns", "")),
                    _ms(row.get("t_apply_ns", "")),
                    _ms(row.get("t_applied_ns", "")),
                    "open_loop" if open_loop else row.get("status", "missing" if check else ""),
                ]
            )
    extra = sorted(set(applied) - set(range(1, len(sent) + 1)))
    if extra:
        problems.append(f"{APPLIED_FILE} has actions nobody sent: {extra}")
    return problems
