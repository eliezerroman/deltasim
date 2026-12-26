# SPDX-License-Identifier: GPL-2.0-or-later
"""The models of a resolved edge section, rebuilt from config.resolved.yaml.

The loader (deltasim.config.loader) validates every profile and task class
an experiment uses and keeps them, as dumped, in :class:`ResolvedEdge`; a run
works from those copies, never from the files again, so editing a profile
during a run changes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from deltasim.backends.ns3.edge_protocol import EdgeHost, EdgeSetup
from deltasim.config.edge import ResolvedEdge
from deltasim.edge.profiles import (
    DeviceProfile,
    LlmProfile,
    MeasuredLlmProfile,
    MeasuredProfile,
    RadioProfile,
    TheoreticalLlmProfile,
    TheoreticalProfile,
    fingerprint,
)
from deltasim.edge.tasks import TaskClass


@dataclass(frozen=True)
class EdgeModels:
    """Every model a run's edge uses.

    Attributes:
        ue_profile: the device profile of every UE.
        radio: the radio profile of each radio, ``"nr"`` and ``"lte"``.
        hosts: the device profile of each host, by host name.
        task_classes: by name.
        profiles: every device and radio profile, by name.
    """

    ue_profile: DeviceProfile
    radio: Mapping[str, RadioProfile]
    hosts: Mapping[str, DeviceProfile]
    task_classes: Mapping[str, TaskClass]
    profiles: Mapping[str, DeviceProfile | RadioProfile]


def profile_from_dump(data: Mapping[str, Any]) -> DeviceProfile | RadioProfile:
    """A profile from its ``model_dump``: radio, measured or theoretical."""
    if data.get("type") == "radio":
        return RadioProfile.model_validate(data)
    if data.get("mode") == "measured":
        return MeasuredProfile.model_validate(data)
    return TheoreticalProfile.model_validate(data)


def device_from_dump(data: Mapping[str, Any]) -> DeviceProfile:
    """A device profile from its ``model_dump``."""
    profile = profile_from_dump(data)
    assert not isinstance(profile, RadioProfile), "checked by the loader"
    return profile


def llm_profile_from_dump(data: Mapping[str, Any]) -> LlmProfile:
    """An LLM profile from its ``model_dump``: measured or theoretical."""
    if data.get("mode") == "measured":
        return MeasuredLlmProfile.model_validate(data)
    return TheoreticalLlmProfile.model_validate(data)


def _device(profiles: Mapping[str, DeviceProfile | RadioProfile], name: str) -> DeviceProfile:
    profile = profiles[name]
    assert not isinstance(profile, RadioProfile), f"{name} is checked to be a device profile"
    return profile


def _radio(profiles: Mapping[str, DeviceProfile | RadioProfile], name: str) -> RadioProfile:
    profile = profiles[name]
    assert isinstance(profile, RadioProfile), f"{name} is checked to be a radio profile"
    return profile


def edge_models(edge: ResolvedEdge) -> EdgeModels:
    profiles = {name: profile_from_dump(data) for name, data in edge.profiles.items()}
    return EdgeModels(
        ue_profile=_device(profiles, edge.ue_profile),
        radio={rat: _radio(profiles, name) for rat, name in edge.radio.items()},
        hosts={h.name: _device(profiles, h.profile) for h in edge.hosts},
        task_classes={n: TaskClass.model_validate(d) for n, d in edge.task_classes.items()},
        profiles=profiles,
    )


def edge_setup(edge: ResolvedEdge) -> EdgeSetup:
    """What the ns-3 program needs to build the edge's hosts."""
    return EdgeSetup(
        tuple(EdgeHost(h.name, h.rate_bps, h.delay_ns) for h in edge.hosts),
        connect_at_ms=edge.connect_at_ms,
        tcp_min_rto_ms=edge.tcp_min_rto_ms,
    )


def edge_fingerprints(edge: ResolvedEdge) -> dict[str, str]:
    """SHA-256 fingerprint of every profile and task class the edge uses, by name."""
    models = edge_models(edge)
    return {
        name: fingerprint(model)
        for name, model in sorted({**models.profiles, **models.task_classes}.items())
    }


def edge_manifest(edge: ResolvedEdge) -> dict[str, Any]:
    """The edge block of manifest.json: what ran where, and the files it used.

    The full content of every file is in config.resolved.yaml (``edge.profiles``,
    ``edge.task_classes``); the fingerprints identify them across runs.
    """
    return {
        "start_ms": edge.start_ms,
        "ue_profile": edge.ue_profile,
        "radio": dict(edge.radio),
        "hosts": {h.name: h.profile for h in edge.hosts},
        "task_classes": sorted(edge.task_classes),
        "fingerprints": edge_fingerprints(edge),
    }
