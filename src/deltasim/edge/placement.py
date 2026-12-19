# SPDX-License-Identifier: GPL-2.0-or-later
"""The placement table: where each UE's tasks run, as the agents set it.

Agents set it with ``SetPlacement`` (deltasim.types). An action decided at
t_dec takes effect at t_apply = t_dec + its delay (deltasim.timing) and holds
for the tasks that arrive strictly after t_apply, so a task that arrives at
the very instant an action is applied keeps the earlier target. Before any
action every task runs on the device. When several actions match a task (one
for all of the UE's classes, one for its class), the one applied last wins:
the latest t_apply, then the latest ``action_id``.
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from deltasim.config.edge import DEVICE
from deltasim.timing import AppliedAction, SentAction, delay_ns
from deltasim.types import SetPlacement

__all__ = ["PlacementEntry", "PlacementTable"]


@dataclass(frozen=True)
class PlacementEntry:
    """One ``SetPlacement`` in the table, with the instants it was decided and applied."""

    action_id: int
    imsi: int
    target: str
    task_class: str | None
    t_dec_ns: int
    t_apply_ns: int


class PlacementTable:
    """Where a UE's task runs, given the ``SetPlacement`` actions sent so far."""

    def __init__(self, initial: str = DEVICE) -> None:
        self.initial = initial
        self._by_ue: dict[int, list[tuple[int, int, PlacementEntry]]] = defaultdict(list)
        self._entries: list[PlacementEntry] = []

    def add(self, sent: Sequence[SentAction], t_dec_ns: int) -> None:
        """Take the ``SetPlacement`` actions sent at the grid pause at ``t_dec_ns``."""
        for s in sent:
            action = s.action
            if not isinstance(action, SetPlacement):
                raise TypeError(f"{action!r} is not a SetPlacement")
            entry = PlacementEntry(
                action_id=s.action_id,
                imsi=action.imsi,
                target=action.target,
                task_class=action.task_class,
                t_dec_ns=t_dec_ns,
                t_apply_ns=t_dec_ns + delay_ns(action.delay_ms),
            )
            bisect.insort(self._by_ue[entry.imsi], (entry.t_apply_ns, entry.action_id, entry))
            self._entries.append(entry)

    def target(self, imsi: int, task_class: str, arrival_ns: int) -> tuple[str, int | None]:
        """Target of a task of ``task_class`` arriving at UE ``imsi`` at ``arrival_ns``.

        Returns the target and the ``action_id`` that set it (``None`` for the
        initial target).
        """
        for t_apply_ns, _, entry in reversed(self._by_ue.get(imsi, ())):
            if t_apply_ns >= arrival_ns:
                continue
            if entry.task_class is None or entry.task_class == task_class:
                return entry.target, entry.action_id
        return self.initial, None

    @property
    def entries(self) -> list[PlacementEntry]:
        """Every entry, in the order the actions were sent."""
        return list(self._entries)

    def applied(self, end_ns: int) -> dict[int, AppliedAction]:
        """What became of each action, by ``action_id``, for an episode that ended at ``end_ns``.

        An action due before the end took effect when it was due; one due at
        or after the end could not affect any task (``episode_ended``).
        """
        out = {}
        for e in self._entries:
            done = e.t_apply_ns < end_ns
            out[e.action_id] = AppliedAction(
                action_id=e.action_id,
                t_dec_ns=e.t_dec_ns,
                t_apply_ns=e.t_apply_ns,
                t_applied_ns=e.t_apply_ns if done else None,
                status="applied" if done else "episode_ended",
            )
        return out
