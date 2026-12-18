# SPDX-License-Identifier: GPL-2.0-or-later
"""Generic tasks and task classes (ADR-0002, decision 2).

A task is τ = (D_in, D_out, W, M, t_max) (``mao2017survey``,
``mach2017mobile``): bytes sent to the node, bytes returned, work, memory and
an optional deadline. Tasks of the same kind form a task class, one file in
``configs/task-classes/``. W is in CPU cycles, FLOP or MAC (multiply-adds);
a theoretical profile turns FLOP and MAC into cycles with its
``ops_per_cycle``, a measured profile has a time per task class.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from deltasim.config.schema import Slug, StrictModel
from deltasim.edge.sources import NonNegative, Positive, PositiveInt, Sourced

WorkUnit = Literal["cycles", "flop", "mac"]


class Work(Sourced[Positive]):
    """W: the work of one task, in ``unit``."""

    unit: WorkUnit


class TaskClass(StrictModel):
    """configs/task-classes/<name>.yaml: one kind of task."""

    schema_version: Literal[1]
    name: Slug
    description: str = ""
    d_in_bytes: Sourced[PositiveInt]
    d_out_bytes: Sourced[PositiveInt]
    work: Work
    memory_bytes: Sourced[NonNegative]
    deadline_ms: Sourced[Positive] | None = None


@dataclass(frozen=True)
class Task:
    """One task: a task class generated at a UE at an instant (integer ns)."""

    task_id: int
    ue: int
    task_class: TaskClass
    arrival_ns: int

    @property
    def deadline_ns(self) -> int | None:
        """Absolute instant the result is due, or None without a deadline."""
        deadline = self.task_class.deadline_ms
        if deadline is None:
            return None
        return self.arrival_ns + round(deadline.value * 1_000_000)
