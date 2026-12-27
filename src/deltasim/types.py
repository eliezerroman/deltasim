# SPDX-License-Identifier: GPL-2.0-or-later
"""Data types shared by the environment, the backends and the plugins.

Times are integers in simulated milliseconds. Wall-clock time never enters
these types: it is only measured and logged by the runner.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

KpmRow = Mapping[str, str]
"""One row of an ns-O-RAN KPM CSV file, as read (all values are strings)."""


Rat = Literal["lte", "nr"]
"""Radio access technology of a cell: the LTE eNB or an NR gNB."""


@dataclass(frozen=True)
class NrMetrics:
    """A UE's NR leg, as the gNB reports it. ``None``: not reported.

    Units and sources of every field: docs/reference/observation.md.
    """

    sinr_db: float | None = None
    buffer_bytes: int | None = None


@dataclass(frozen=True)
class LteMetrics:
    """A UE's LTE leg, as the eNB reports it. ``None``: not reported."""

    sinr_db: float | None = None


@dataclass(frozen=True)
class PdcpMetrics:
    """A UE's downlink at the eNB's PDCP, where traffic is split between LTE and NR.

    Counts cover one reporting period (T). ``None``: not reported.
    """

    tx_packets: int | None = None
    tx_mbps: float | None = None
    lte_packets: int | None = None
    nr_packets: int | None = None
    delay_ms: float | None = None

    @property
    def lte_share(self) -> float | None:
        """Share of the period's packets that went over LTE: the split actually used."""
        if self.lte_packets is None or self.nr_packets is None:
            return None
        total = self.lte_packets + self.nr_packets
        return self.lte_packets / total if total else None


@dataclass(frozen=True)
class UeReport:
    """The latest report about one UE, every field from the same instant.

    Attributes:
        imsi: the UE, from 1.
        t_ms: simulated time at which ns-3 wrote the report. Equal to the
            observation's ``t_ms`` unless a UE was not reported at this step
            (or, from F1 on, a degradation delivered an older report).
        raw: every column of the rows the report was built from, as numbers
            but in ns-O-RAN's own units and unchecked, by source
            (``"cu-up.lte"`` is ``cu-up-cell-1.txt``); None for empty, nan,
            inf or text. See docs/reference/observation.md.
    """

    imsi: int
    t_ms: int
    nr: NrMetrics = field(default_factory=NrMetrics)
    lte: LteMetrics = field(default_factory=LteMetrics)
    pdcp: PdcpMetrics = field(default_factory=PdcpMetrics)
    raw: Mapping[str, Mapping[str, float | None]] = field(default_factory=dict)


@dataclass(frozen=True)
class CellReport:
    """The latest report about one cell."""

    cell_id: int
    rat: Rat
    t_ms: int
    active_ues: int | None = None


NodeKind = Literal["ue", "host"]
"""A node of the edge: a UE's own computer, or a host behind the core network."""


@dataclass(frozen=True)
class NodeView:
    """One node of the edge at one instant, as agents see it (``obs.edge.nodes``).

    Attributes:
        name: ``ue-<imsi>`` for a UE's own node, else the host's name.
        kind: ``ue`` or ``host``.
        slots: tasks it runs at once (c).
        busy_slots: slots running a task.
        queued: tasks waiting for a slot.
        backlog_ms: time until a slot is free for a task arriving now; 0 when
            one is free. Exact, because a FIFO node knows when each task ends.
        exec_ms: execution time of each task class of the experiment on this
            node, by name, from its profile.
        soc: state of charge of its battery, 0 to 1; ``None`` without one.
        available: False once its battery is empty (it refuses tasks).
    """

    name: str
    kind: NodeKind
    slots: int
    busy_slots: int
    queued: int
    backlog_ms: float
    exec_ms: Mapping[str, float]
    soc: float | None = None
    available: bool = True


@dataclass(frozen=True)
class TaskResult:
    """A task that has finished, as its UE knows it (``obs.edge.finished``).

    Attributes:
        task_id: the task.
        imsi: its UE.
        task_class: its class.
        target: where it ran: ``device`` or a host.
        status: ``ok`` (its result reached the UE) or ``refused`` (its node's
            battery was empty).
        t_ms: when it finished: its result reached the UE, or it was refused.
        latency_ms: from arrival to result; ``None`` if refused.
        agent_wait_ms, decision_ms, upload_ms, queue_ms, exec_ms, download_ms:
            the parts of the latency, as in ``tasks.csv``: ``agent_wait_ms``
            is the wait for the agent that decides per task, busy with
            earlier decisions, and ``decision_ms`` the rest of the wait on the
            UE for that decision (both 0 without such an agent); upload and
            download are ``None`` for a local task; a part that never
            happened (a refused task's queue and execution) is ``None``.
        deadline_met: whether the result came by arrival + deadline; ``None``
            when the task class has no deadline.
    """

    task_id: int
    imsi: int
    task_class: str
    target: str
    status: str
    t_ms: float
    latency_ms: float | None = None
    agent_wait_ms: float | None = None
    decision_ms: float | None = None
    upload_ms: float | None = None
    queue_ms: float | None = None
    exec_ms: float | None = None
    download_ms: float | None = None
    deadline_met: bool | None = None


@dataclass(frozen=True)
class EdgeView:
    """The edge at one instant (``obs.edge``, F2).

    Attributes:
        t_ms: the instant, in simulated ms. At a control step it is the
            step's ``t_ms``; for a decision per task, the task's arrival.
        nodes: every node, by name: the UEs that generate tasks
            (``ue-<imsi>``) and the hosts of the experiment.
        finished: the tasks that finished since the previous control step,
            in the order they finished.
        initial_target: where a UE's tasks run until an action places them
            (``edge.initial_target``): ``device`` or a host.
    """

    t_ms: float
    nodes: Mapping[str, NodeView]
    finished: Sequence[TaskResult] = ()
    initial_target: str = "device"

    def ue(self, imsi: int) -> NodeView:
        """The UE's own node."""
        return self.nodes[f"ue-{imsi}"]

    @property
    def hosts(self) -> Mapping[str, NodeView]:
        """The hosts, by name."""
        return {name: n for name, n in self.nodes.items() if n.kind == "host"}


@dataclass(frozen=True)
class TaskView:
    """A task arriving at its UE, as an agent that decides per task sees it.

    Attributes:
        task_id: the task, unique in the episode.
        imsi: its UE.
        task_class: its class (``edge.tasks``).
        d_in_bytes: input sent to a host to run it there.
        d_out_bytes: result sent back.
        deadline_ms: time from arrival by which its result is due; ``None``
            if its class has none.
        arrival_ms: when it arrived, in simulated ms.
    """

    task_id: int
    imsi: int
    task_class: str
    d_in_bytes: int
    d_out_bytes: int
    deadline_ms: float | None
    arrival_ms: float


@dataclass(frozen=True)
class Observation:
    """What the environment hands to agents at control step k.

    Attributes:
        t_ms: simulated time of the step (t_k).
        kpm: the raw KPM rows that arrived since the previous step, keyed by
            file name (``du-cell-2.txt``, ``cu-up-cell-1.txt``, ...), all values
            as text. Kept for debugging and for counters outside ``ues``.
        age_ms: how long after ``t_ms`` the observation reaches the agents
            (d_obs): 0 unless a degradation delays it (``obs-delay``). Every
            action decided on it takes effect that much later
            (deltasim.timing). A UE report is ``t_ms - ue.t_ms + age_ms`` old.
        ues: the latest report of every UE seen so far, by IMSI, with plain
            units. Filled by the environment from ``kpm``; see
            docs/reference/observation.md.
        cells: the latest report of every cell, by cell id (1 is the LTE eNB).
        edge: the state of the edge at ``t_ms`` (F2): its nodes and the tasks
            that finished since the previous step; ``None`` with the edge off.
    """

    t_ms: int
    kpm: Mapping[str, Sequence[KpmRow]]
    age_ms: float = 0.0
    ues: Mapping[int, UeReport] = field(default_factory=dict)
    cells: Mapping[int, CellReport] = field(default_factory=dict)
    edge: EdgeView | None = None


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class ActionError(ValueError):
    """An agent returned an action the scenario cannot apply."""


@dataclass(frozen=True)
class Action:
    """Base class of every control action an agent can return.

    Attributes:
        delay_ms: simulated time between the decision instant t_dec and the
            moment the action takes effect: t_apply = t_dec + delay_ms. The
            ns-3 ControlBridge schedules it with nanosecond resolution; 0
            applies it at t_dec. Keyword only, so that subclasses can put
            their own fields first.
    """

    delay_ms: float = field(default=0.0, kw_only=True)

    def __post_init__(self) -> None:
        if not (_is_number(self.delay_ms) and math.isfinite(self.delay_ms) and self.delay_ms >= 0):
            raise ValueError(f"{self!r}: delay_ms must be a finite number >= 0")


@dataclass(frozen=True)
class SetLteSplit(Action):
    """Share of one UE's downlink packets sent over LTE; the rest goes over NR.

    ns-O-RAN applies it at the eNB's PDCP (``perPckToLTE``); 0.5 is ns-3's
    default, so ``SetLteSplit(imsi, 0.5)`` changes nothing.

    Attributes:
        imsi: the UE, from 1.
        lte_fraction: between 0 (everything over NR) and 1 (everything over LTE).
    """

    imsi: int
    lte_fraction: float

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.imsi, bool) or not isinstance(self.imsi, int) or self.imsi < 1:
            raise ValueError(f"{self!r}: imsi must be an integer >= 1")
        if not (_is_number(self.lte_fraction) and 0.0 <= self.lte_fraction <= 1.0):
            raise ValueError(f"{self!r}: lte_fraction must be between 0 and 1")


@dataclass(frozen=True)
class SetPlacement(Action):
    """Where one UE's tasks run from ``t_apply`` on: on the UE itself or on a host.

    Goes to the edge model, not to ns-3 (deltasim.edge). It holds for the
    tasks that arrive strictly after t_apply = t_dec + ``delay_ms``; a task
    already on its way keeps its target. Before any SetPlacement every task
    runs on the device. When several apply to the same task, the one applied
    last wins.

    Attributes:
        imsi: the UE, from 1.
        target: ``"device"`` (run on the UE) or the name of a host of the
            experiment's ``edge.hosts``, e.g. ``"mec"``.
        task_class: only the UE's tasks of this class (``edge.tasks``);
            ``None`` for all of them.
    """

    imsi: int
    target: str
    task_class: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.imsi, bool) or not isinstance(self.imsi, int) or self.imsi < 1:
            raise ValueError(f"{self!r}: imsi must be an integer >= 1")
        if not isinstance(self.target, str) or not self.target:
            raise ValueError(f"{self!r}: target must be 'device' or the name of a host")
        if self.task_class is not None and (
            not isinstance(self.task_class, str) or not self.task_class
        ):
            raise ValueError(f"{self!r}: task_class must be the name of a task class, or None")


@dataclass(frozen=True)
class PlaceTask(Action):
    """Where one task runs: the answer of an agent that decides per task.

    Goes to the edge model, not to ns-3 (deltasim.edge). The task waits on its
    UE until the decision reaches it, t_leave = arrival + ``delay_ms``, and
    then leaves for its target (deltasim.timing).

    Attributes:
        task_id: the task (``TaskView.task_id``).
        target: ``"device"`` (run on the UE) or the name of a host of the
            experiment's ``edge.hosts``, e.g. ``"mec"``.
    """

    task_id: int
    target: str

    def __post_init__(self) -> None:
        super().__post_init__()
        if isinstance(self.task_id, bool) or not isinstance(self.task_id, int) or self.task_id < 0:
            raise ValueError(f"{self!r}: task_id must be an integer >= 0")
        if not isinstance(self.target, str) or not self.target:
            raise ValueError(f"{self!r}: target must be 'device' or the name of a host")


@dataclass(frozen=True)
class StepResult:
    """What a backend returns after advancing one control period."""

    observation: Observation
    done: bool
    info: Mapping[str, object] = field(default_factory=dict)
