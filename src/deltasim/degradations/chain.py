# SPDX-License-Identifier: GPL-2.0-or-later
"""The chains of degradations of an experiment.

The environment hands every true observation to the observation chain and
gives agents what comes out; every action the agents return goes through the
action chain on its way to the network. Two rules make results comparable and
hard to get wrong:

* Order by stage. Degradations run measure, then encode, then transport,
  then action (:class:`~deltasim.degradations.base.Stage`); within a stage, in
  the order of the experiment file. Reordering the file never changes a result.
* Typed reports only. With at least one degradation, agents get ``ues`` and
  ``cells`` and nothing else: ``obs.kpm`` and every ``ue.raw`` are empty.
  Otherwise the true value of a degraded field would still be readable in the
  raw rows. A column an agent needs under degradation is promoted to a typed
  field (docs/explanation/architecture.md, "What agents observe").
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from deltasim.degradations.base import (
    OBSERVATION_STAGES,
    STAGE_ORDER,
    ActionDegradation,
    ActionOrigin,
    DegradationError,
    ObservationDegradation,
    Stage,
)
from deltasim.types import Action, Observation


def chain_order(degradations: Iterable[Any]) -> list[tuple[str, Stage]]:
    """(name, stage) of resolved degradations (anything with ``name`` and
    ``kind``), in the order the chain applies them."""
    from deltasim.degradations.base import registry

    staged = [(d.name, getattr(registry.get(d.kind), "stage", None)) for d in degradations]
    return sorted(
        [(n, s) for n, s in staged if isinstance(s, Stage)],
        key=lambda item: STAGE_ORDER.index(item[1]),
    )


def typed_only(obs: Observation) -> Observation:
    """``obs`` without its raw rows: empty ``kpm`` and empty ``raw`` in every UE report."""
    return replace(obs, kpm={}, ues={imsi: replace(ue, raw={}) for imsi, ue in obs.ues.items()})


class ObservationChain:
    """Applies a list of observation degradations in stage order."""

    def __init__(self, degradations: Iterable[ObservationDegradation] = ()) -> None:
        items = list(degradations)
        for d in items:
            if getattr(d, "stage", None) not in OBSERVATION_STAGES:
                raise DegradationError(
                    f"degradation '{d.name}' ({type(d).__name__}) must declare a stage, "
                    f"one of {', '.join(s.value for s in OBSERVATION_STAGES)}"
                )
        self.items = sorted(items, key=lambda d: STAGE_ORDER.index(d.stage))  # stable

    def __bool__(self) -> bool:
        return bool(self.items)

    def reset(self, seed: int) -> None:
        for d in self.items:
            d.reset(seed)

    def apply(self, obs: Observation) -> Observation:
        """What agents receive for the true observation ``obs``."""
        if not self.items:
            return obs
        out = typed_only(obs)
        for d in self.items:
            try:
                result = d.degrade(out)
            except Exception as exc:
                raise DegradationError(
                    f"degradation '{d.name}' failed at t={obs.t_ms} ms: {exc}"
                ) from exc
            if not isinstance(result, Observation):
                raise DegradationError(
                    f"degradation '{d.name}' returned {type(result).__name__} at "
                    f"t={obs.t_ms} ms, not an Observation"
                )
            out = result
        return out

    def summary(self) -> dict[str, Mapping[str, Any]]:
        """Each degradation's counters, by name, for ``episode.json``."""
        return {d.name: dict(d.summary()) for d in self.items}


class ActionChain:
    """Applies a list of action degradations, in order, to every action."""

    def __init__(self, degradations: Iterable[ActionDegradation] = ()) -> None:
        self.items = list(degradations)

    def __bool__(self) -> bool:
        return bool(self.items)

    def reset(self, seed: int) -> None:
        for d in self.items:
            d.reset(seed)

    def apply(self, action: Action, origin: ActionOrigin) -> Action:
        """What the network gets for ``action``."""
        out = action
        for d in self.items:
            where = f"degradation '{d.name}' at t={origin.t_ms} ms ({origin.agent}, {action!r})"
            try:
                result = d.degrade(out, origin)
            except Exception as exc:
                raise DegradationError(f"{where} failed: {exc}") from exc
            if not isinstance(result, Action):
                raise DegradationError(f"{where} returned {type(result).__name__}, not an Action")
            if result.delay_ms < out.delay_ms:
                raise DegradationError(
                    f"{where} shortened the delay from {out.delay_ms} to {result.delay_ms} ms; "
                    "an action cannot arrive earlier than it was sent"
                )
            out = result
        return out

    def summary(self) -> dict[str, Mapping[str, Any]]:
        """Each degradation's counters, by name, for ``episode.json``."""
        return {d.name: dict(d.summary()) for d in self.items}
