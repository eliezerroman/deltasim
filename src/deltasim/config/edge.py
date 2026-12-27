# SPDX-License-Identifier: GPL-2.0-or-later
"""Configuration of the edge (F2): the scenario's hosts and the experiment's tasks.

The network belongs to the scenario, because it is ns-3 topology::

    edge:                    # configs/scenarios/<name>.yaml
      connect_at_ms: 500     # every UE opens its TCP connection to every host
      tcp_min_rto_ms: 200
      hosts:
        mec:   {rate_mbps: 10000, delay_ms: 1}
        cloud: {rate_mbps: 10000, delay_ms: 20}

What runs on it belongs to the experiment::

    edge:                    # configs/experiments/<name>.yaml
      ue_profile: jetson-nano-tensorrt          # configs/profiles/<name>.yaml
      radio: {nr: nr-mmwave-narayanan2021, lte: lte-huang2012}
      hosts: {mec: xeon-e5645}                  # scenario host -> device profile
      start_ms: 1000                            # tasks arrive from here on
      initial_target: device                    # where tasks run before any action
      tasks:
        - task_class: mobilenetv2-224           # configs/task-classes/<name>.yaml
          arrival: {kind: poisson, rate_hz: 2}
          ues: all                              # or a list of IMSIs

Without an ``edge`` section in the experiment the edge is off: ns-3 builds no
hosts and nothing changes. deltasim.config.loader checks the section against
the scenario and the profile files and resolves it into :class:`ResolvedEdge`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, field_validator

from deltasim.backends.ns3.edge_protocol import DEFAULT_CONNECT_AT_MS, DEFAULT_TCP_MIN_RTO_MS
from deltasim.config.base import Slug, StrictModel

DEVICE = "device"
"""The target of a task that runs on its own UE; no host may take this name."""
UE_NODE_PREFIX = "ue-"
"""The edge model's node of UE 3 is ``ue-3`` (edge_state.csv); no host name starts so."""

HostName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
"""What ns-3 accepts as a host name (deltasim.backends.ns3.edge_protocol.EdgeHost)."""

Imsi = Annotated[int, Field(ge=1)]


def _not_device(hosts: dict[str, Any]) -> dict[str, Any]:
    if DEVICE in hosts:
        raise ValueError(f"'{DEVICE}' is reserved for tasks that run on their own UE")
    for name in hosts:
        if name.startswith(UE_NODE_PREFIX):
            raise ValueError(
                f"host '{name}': names starting with '{UE_NODE_PREFIX}' are reserved for the "
                "UEs' own nodes"
            )
    return hosts


# ---------------------------------------------------------------- arrivals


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


# ---------------------------------------------------------------- scenario


class HostLink(StrictModel):
    """The point-to-point link between the core network (PGW) and one host."""

    rate_mbps: float = Field(gt=0, allow_inf_nan=False, description="Link rate, Mb/s.")
    delay_ms: float = Field(ge=0, allow_inf_nan=False, description="One-way delay, ms.")


class ScenarioEdge(StrictModel):
    """The ``edge`` block of a scenario: hosts and the edge's TCP settings."""

    connect_at_ms: int = Field(
        default=DEFAULT_CONNECT_AT_MS,
        ge=0,
        description="When every UE opens its TCP connection to every host; no task leaves "
        "before it.",
    )
    tcp_min_rto_ms: int = Field(
        default=DEFAULT_TCP_MIN_RTO_MS,
        ge=1,
        description="Minimum retransmission timeout of the edge's TCP sockets.",
    )
    hosts: dict[HostName, HostLink] = Field(min_length=1)

    _hosts_not_device = field_validator("hosts")(_not_device)


# ---------------------------------------------------------------- experiment


class TaskSource(StrictModel):
    """Tasks of one class, arriving at some UEs."""

    task_class: Slug
    arrival: ArrivalSpec
    ues: Literal["all"] | Annotated[list[Imsi], Field(min_length=1)] = "all"

    @field_validator("ues")
    @classmethod
    def _unique(cls, ues: str | list[int]) -> str | list[int]:
        if isinstance(ues, list) and len(set(ues)) != len(ues):
            raise ValueError("an IMSI appears twice")
        return ues


class RadioRefs(StrictModel):
    """The radio profile of each radio of the UE (EN-DC: NR and LTE)."""

    nr: Slug
    lte: Slug


class EdgeSpec(StrictModel):
    """The ``edge`` section of an experiment."""

    ue_profile: Slug = Field(description="Device profile of every UE.")
    radio: RadioRefs
    hosts: dict[HostName, Slug] = Field(
        min_length=1, description="Hosts of the scenario to build, each with its device profile."
    )
    start_ms: int = Field(
        ge=0, description="Tasks arrive from here on; at least the scenario's connect_at_ms."
    )
    initial_target: HostName = Field(
        default=DEVICE,
        description="Where a UE's tasks run until an action places them: 'device' (the "
        "UE itself) or a host of edge.hosts.",
    )
    tasks: list[TaskSource] = Field(min_length=1)

    _hosts_not_device = field_validator("hosts")(_not_device)


# ---------------------------------------------------------------- resolved


class ResolvedHost(StrictModel):
    name: str
    rate_bps: int
    delay_ns: int
    profile: str


class ResolvedTaskSource(StrictModel):
    task_class: str
    arrival: ArrivalSpec
    ues: list[int]


class ResolvedEdge(StrictModel):
    """The edge of a run, self-contained.

    ``profiles`` and ``task_classes`` hold every file the run uses, as loaded
    and validated (by name), so that config.resolved.yaml, and the config
    hash, change when one of them does.
    """

    connect_at_ms: int
    tcp_min_rto_ms: int
    start_ms: int
    initial_target: str = DEVICE
    ue_profile: str
    radio: dict[Literal["nr", "lte"], str]
    hosts: list[ResolvedHost]
    tasks: list[ResolvedTaskSource]
    profiles: dict[str, dict[str, Any]]
    task_classes: dict[str, dict[str, Any]]
