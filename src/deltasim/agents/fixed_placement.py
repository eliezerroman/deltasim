# SPDX-License-Identifier: GPL-2.0-or-later
"""A fixed placement: every task of a UE runs at the same place, all episode long.

The baselines of the policy mode: all on the device, all on the MEC host, all
in the cloud.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents.base import Agent, registry
from deltasim.types import Action, Observation, SetPlacement

_TARGET = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # "device" or a host name (config.edge)


def _target_problem(name: str, value: object) -> str | None:
    if not isinstance(value, str) or not _TARGET.match(value):
        return f"{name}: {value!r} must be 'device' or the name of a host, e.g. mec"
    return None


@registry.register("fixed-placement")
class FixedPlacement(Agent):
    """Sets where each UE's tasks run once, the first time it sees the UE, and never again.

    Params:
        target: ``device`` (run on the UE) or a host of the experiment's
            ``edge.hosts``, for every UE (default ``device``: no offloading,
            the same as sending nothing).
        per_ue: optional ``{imsi: target}`` overriding ``target``.

    UEs are found in the observation (``obs.ues``), as in ``fixed-split``. The
    target is checked against the experiment when the agent first acts.
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        problems = []
        unknown = sorted(set(params) - {"target", "per_ue"})
        if unknown:
            problems.append(f"{', '.join(unknown)}: unknown; expected target, per_ue")
        problem = _target_problem("target", params.get("target", "device"))
        if problem:
            problems.append(problem)
        per_ue = params.get("per_ue") or {}
        if not isinstance(per_ue, Mapping):
            return [*problems, "per_ue: must map IMSIs to targets, e.g. {3: cloud}"]
        for imsi, target in per_ue.items():
            if not str(imsi).isdigit() or int(imsi) < 1:
                problems.append(f"per_ue: key {imsi!r} is not an IMSI (an integer >= 1)")
            problem = _target_problem(f"per_ue.{imsi}", target)
            if problem:
                problems.append(problem)
        return problems

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        self.default = str(self.params.get("target", "device"))
        self.per_ue = {int(k): str(v) for k, v in (self.params.get("per_ue") or {}).items()}
        self.configured: set[int] = set()

    def reset(self, seed: int) -> None:
        self.configured = set()

    def decide(self, obs: Observation) -> Sequence[Action]:
        new = sorted(set(obs.ues) - self.configured)
        self.configured.update(new)
        return [SetPlacement(imsi, self.per_ue.get(imsi, self.default)) for imsi in new]
