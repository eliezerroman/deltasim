# SPDX-License-Identifier: GPL-2.0-or-later
"""The backend protocol: the only thing the environment knows about ns-3."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from deltasim.types import Action, Observation, StepResult


@dataclass(frozen=True)
class BackendInfo:
    """Facts about one episode, copied into episode.json and the manifest."""

    kind: str
    closed_loop: bool
    """False for replay: actions do not change the network."""
    command: Sequence[str] = ()
    workdir: Path | None = None
    extra: Mapping[str, object] = field(default_factory=dict)


class Backend(Protocol):
    """Advances the network in steps of one control period T.

    The simulated clock belongs to the backend. ``start`` returns the first
    observation (t = T); every ``step`` delivers the actions decided on the
    last observation and returns the next one.

    ``action_ids`` numbers ``actions`` (unique within the episode); a backend
    that records what it applied records it under that number. The
    environment always passes them; without them the backend numbers the
    actions itself, 1, 2, ... in the order received.
    """

    def start(self, seed: int, workdir: Path) -> Observation: ...

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult: ...

    def close(self) -> BackendInfo: ...
