# SPDX-License-Identifier: GPL-2.0-or-later
"""The degradation interface.

A degradation changes what passes between the network and the agents, so
that an experiment can ask how an agent copes with information that is
noisy, coarse, incomplete or late, and with actions that arrive late. The
environment keeps the true observation; agents get the degraded one.

Writing one that changes observations takes a class with a stage and one
method::

    from deltasim.degradations import ObservationDegradation, Stage

    class Blackout(ObservationDegradation):
        stage = Stage.TRANSPORT

        def degrade(self, obs):
            return replace(obs, ues={})   # nothing reaches the agent

and a YAML file that names it (``kind: my_module:Blackout``). To change one
numeric field of every UE report, subclass :class:`FieldDegradation` and
write only ``degrade_value``. To change the actions on their way to the
network, subclass :class:`ActionDegradation`. ``docs/how-to/add-a-degradation.md``
walks through complete examples.

Randomness: use :meth:`Degradation.normal` and :meth:`Degradation.uniform`
with a key that names what the draw is for, e.g. ``(imsi, report.t_ms)``. A
keyed draw depends only on the episode seed, the degradation's name and the
key, never on how many draws came before. So the same report gets the same
draw every time it is delivered; two levels of a degradation (sigma 1 and 2)
use the same draws, which makes them directly comparable; and a change in the
agent's actions, which changes the network and the reports that follow, does
not shift the draws of unrelated reports.
"""

from __future__ import annotations

import hashlib
import math
import random
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, ClassVar

from deltasim.observation import measured_ue_fields, ue_field, ue_value, with_ue_value
from deltasim.plugins import Registry
from deltasim.types import Action, Observation, UeReport

Key = int | str


class Stage(StrEnum):
    """Where on the way between the network and the agents a degradation acts.

    Degradations run in this order, whatever their order in the experiment
    file, because that is the order of a real measurement chain: a report that
    is lost on the way keeps the measurement error it had when it was made, and
    a value is measured before it is encoded. The first three stages change
    observations; ``ACTION`` changes what the agents decided.
    """

    MEASURE = "measure"
    """Error in the measured value (noise, bias)."""

    ENCODE = "encode"
    """What reporting does to the value (quantization, aggregation)."""

    TRANSPORT = "transport"
    """What happens on the way to the agent (loss, delay)."""

    ACTION = "action"
    """What happens to an action on its way to the network (delay)."""


STAGE_ORDER: tuple[Stage, ...] = (Stage.MEASURE, Stage.ENCODE, Stage.TRANSPORT, Stage.ACTION)
OBSERVATION_STAGES: tuple[Stage, ...] = (Stage.MEASURE, Stage.ENCODE, Stage.TRANSPORT)


class DegradationError(RuntimeError):
    """A degradation failed or returned something it should not."""


def derive_seed(episode_seed: int, name: str) -> int:
    """Seed of one degradation in one episode: stable across runs and machines.

    It depends on the name, not on the position in the experiment file, so
    adding or reordering degradations never changes another one's draws.
    """
    digest = hashlib.sha256(f"{episode_seed}/{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


class Degradation(ABC):  # noqa: B024 - its subclasses declare the abstract methods
    """What every degradation has: a name, parameters and seeded randomness.

    Subclass :class:`ObservationDegradation` (or :class:`FieldDegradation`)
    or :class:`ActionDegradation` rather than this class.

    Attributes:
        name: the name in the experiment, unique within it.
        params: the YAML ``params``, after the experiment's overrides and ``--set``.
        rng: a random generator seeded for the episode, for draws that do not
            need a key.
    """

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        self.name = name
        self.params = dict(params)
        self.seed = 0
        self.rng = random.Random(0)

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        """Problems with ``params``, one per string, as ``name: what is wrong``.

        Called when the configuration is loaded, so ``deltasim validate``
        reports them before anything runs. The default accepts anything.
        """
        return []

    def reset(self, seed: int) -> None:
        """Called before every episode with the episode seed.

        Subclasses that keep state between steps clear it here, and call
        ``super().reset(seed)`` first.
        """
        self.seed = derive_seed(seed, self.name)
        self.rng.seed(self.seed)

    def uniform(self, *key: Key) -> float:
        """A draw in [0, 1) that depends only on the episode, this degradation and ``key``."""
        return self._keyed(key).random()

    def normal(self, *key: Key) -> float:
        """A standard normal draw (mean 0, sd 1), keyed like :meth:`uniform`."""
        return self._keyed(key).gauss(0.0, 1.0)

    def summary(self) -> Mapping[str, Any]:
        """Counters for the seed's ``episode.json`` (e.g. how many reports were lost)."""
        return {}

    def _keyed(self, key: tuple[Key, ...]) -> random.Random:
        if not key:
            raise ValueError("a keyed draw needs a key, e.g. normal(imsi, report.t_ms)")
        for part in key:
            if isinstance(part, bool) or not isinstance(part, int | str):
                raise TypeError(f"draw keys are integers or strings, not {part!r}")
        digest = hashlib.sha256(repr((self.seed, key)).encode()).digest()
        return random.Random(int.from_bytes(digest[:8], "big"))


class ObservationDegradation(Degradation):
    """Changes the observation agents receive at every control step."""

    stage: ClassVar[Stage]
    """Where it acts; sets its place in the chain (see :class:`Stage`)."""

    @abstractmethod
    def degrade(self, obs: Observation) -> Observation:
        """Return the observation the agents will get instead of ``obs``.

        ``obs`` holds typed reports only (``ues`` and ``cells``; ``kpm`` and
        ``ue.raw`` are empty), possibly already changed by the degradations
        before this one. Observations are immutable: build a new one with
        ``dataclasses.replace``.
        """


class FieldDegradation(ObservationDegradation):
    """Changes one numeric field of every UE report, value by value.

    Parameters: ``field``, the name of a UE field (``nr.sinr_db``; see
    docs/reference/observation.md), plus those of the subclass. A missing
    value (``None``) stays missing; the result is kept at or above the
    field's minimum and rounded for whole-number fields.
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        name = params.get("field")
        fields = measured_ue_fields()
        if not isinstance(name, str) or name not in fields:
            got = "missing" if name is None else repr(name)
            return [f"field: {got}; one of {', '.join(fields)}"]
        return []

    def degrade(self, obs: Observation) -> Observation:
        name = self.params["field"]
        spec = ue_field(name)
        ues = {}
        for imsi, report in obs.ues.items():
            value = ue_value(report, name)
            if value is not None:
                new = float(self.degrade_value(float(value), report))
                if not math.isfinite(new):
                    raise DegradationError(f"{name} of UE {imsi} became {new}")
                if spec.minimum is not None:
                    new = max(new, float(spec.minimum))
                report = with_ue_value(report, name, round(new) if spec.integer else new)
            ues[imsi] = report
        return replace(obs, ues=ues)

    @abstractmethod
    def degrade_value(self, value: float, report: UeReport) -> float:
        """The degraded value of the field in ``report``, which holds ``value``."""


@dataclass(frozen=True)
class ActionOrigin:
    """Where an action comes from: what an action degradation can key draws on.

    Attributes:
        agent: name of the agent that returned it.
        k: control step at which it was decided.
        t_ms: simulated time of the observation it was decided on (t_k).
        index: its position among the actions the agent returned at that
            step, from 0.
        task_id: for a ``PlaceTask`` decided per task, its task; several
            tasks can be decided on the same observation, each at index 0.
    """

    agent: str
    k: int
    t_ms: int
    index: int
    task_id: int | None = None


class ActionDegradation(Degradation):
    """Changes the actions on their way from the agents to the network.

    The stage is always :attr:`Stage.ACTION`: action degradations run after
    the agents, in the order of the experiment file.
    """

    stage: ClassVar[Stage] = Stage.ACTION

    @abstractmethod
    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        """Return the action the network will get instead of ``action``.

        To delay it, add to its ``delay_ms``, e.g.
        ``replace(action, delay_ms=action.delay_ms + 30)``; the time added
        is reported in ``actions.csv`` as ``action_delay_ms``. An action
        cannot be made to arrive earlier than the agent asked.
        """


def check_number(
    params: Mapping[str, Any], name: str, *, minimum: float = 0.0, maximum: float | None = None
) -> list[str]:
    """``name: ...`` if ``params[name]`` is not a number in [minimum, maximum]."""
    value = params.get(name)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return [f"{name}: required, a number"]
    if value < minimum or (maximum is not None and value > maximum):
        upper = f" and {maximum:g}" if maximum is not None else ""
        between = f"between {minimum:g}{upper}" if upper else f">= {minimum:g}"
        return [f"{name}: {value} must be {between}"]
    return []


registry: Registry[Degradation] = Registry("degradation", Degradation)
