# SPDX-License-Identifier: GPL-2.0-or-later
"""Arrival of tasks at each UE: periodic or Poisson (``kleinrock1975queueing``).

- periodic: a_k = a_0 + k/λ;
- Poisson: intervals a_(k+1) − a_k drawn from Exp(λ).

Every arrival is drawn before the run, from a random stream keyed by the
episode seed, the UE and the task class: the same seed gives the same tasks,
and adding a UE or a task class never changes another's arrivals. Instants
are integer nanoseconds.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from typing import Annotated, Literal

from pydantic import Field

from deltasim.config.schema import StrictModel
from deltasim.degradations.base import derive_seed
from deltasim.edge.tasks import Task, TaskClass

NS_PER_S = 1_000_000_000


class Periodic(StrictModel):
    """One task every 1/λ, the first at ``offset_ms``."""

    kind: Literal["periodic"]
    rate_hz: float = Field(gt=0, description="λ, tasks per second.")
    offset_ms: float = Field(default=0, ge=0, description="a_0, instant of the first task.")


class Poisson(StrictModel):
    """Intervals between tasks drawn from Exp(λ)."""

    kind: Literal["poisson"]
    rate_hz: float = Field(gt=0, description="λ, mean tasks per second.")


ArrivalSpec = Annotated[Periodic | Poisson, Field(discriminator="kind")]


def stream_seed(episode_seed: int, ue: int, task_class: str) -> int:
    """Seed of the arrivals of one task class at one UE in one episode."""
    return derive_seed(episode_seed, f"arrivals/{ue}/{task_class}")


def arrival_instants(
    spec: Periodic | Poisson,
    *,
    episode_seed: int,
    ue: int,
    task_class: str,
    until_ns: int,
) -> list[int]:
    """Instants (ns) of the arrivals in [0, until_ns)."""
    if isinstance(spec, Periodic):
        first = spec.offset_ms * 1_000_000
        period = NS_PER_S / spec.rate_hz
        out = []
        k = 0
        while (t := round(first + k * period)) < until_ns:
            out.append(t)
            k += 1
        return out
    rng = random.Random(stream_seed(episode_seed, ue, task_class))
    out = []
    t_s = 0.0
    while True:
        t_s += rng.expovariate(spec.rate_hz)
        t = round(t_s * NS_PER_S)
        if t >= until_ns:
            return out
        out.append(t)


def draw_tasks(
    sources: Iterable[tuple[int, TaskClass, Periodic | Poisson]],
    *,
    episode_seed: int,
    until_ns: int,
) -> list[Task]:
    """Every task of an episode, ordered by arrival, with ids 0, 1, 2, ...

    ``sources`` has one (UE, task class, arrival process) per stream. Ties at
    the same instant are ordered by UE, then task class name.
    """
    drawn: list[tuple[int, int, str, TaskClass]] = []
    seen: set[tuple[int, str]] = set()
    for ue, task_class, spec in sources:
        if (ue, task_class.name) in seen:
            # The same stream twice would draw the same instants twice.
            raise ValueError(f"UE {ue} has task class '{task_class.name}' twice")
        seen.add((ue, task_class.name))
        for t in arrival_instants(
            spec, episode_seed=episode_seed, ue=ue, task_class=task_class.name, until_ns=until_ns
        ):
            drawn.append((t, ue, task_class.name, task_class))
    drawn.sort(key=lambda item: item[:3])
    return [
        Task(task_id=i, ue=ue, task_class=cls, arrival_ns=t)
        for i, (t, ue, _, cls) in enumerate(drawn)
    ]
