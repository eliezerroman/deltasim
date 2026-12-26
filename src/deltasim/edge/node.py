# SPDX-License-Identifier: GPL-2.0-or-later
"""Edge nodes in SimPy: a FIFO queue with c slots, and the clock they share.

Each node runs tasks first come, first served, c at a time (ADR-0002,
decision 7; ``kleinrock1975queueing``). Because execution times are known,
a task's start and end are known when it arrives:

    t_start = max(t_arrival, first free slot),  t_end = t_start + t_exec.

:meth:`EdgeNode.submit` returns them at once, so the co-simulation can
schedule the result's return without another pause; SimPy then runs the same
queue, and the tests check that both agree.

An agent that runs on a node (``runs_on``, F3) queues the inference of each
of its decisions there too (:meth:`EdgeNode.submit_job`): a job holds a slot
for its Δ_inf and adds its power, in the same FIFO queue as the tasks
(ADR-0003, decision 5). Jobs are recorded apart from tasks.

:class:`EdgeSim` holds the SimPy clock, in integer nanoseconds, and the nodes.
The co-simulation advances it to each instant where ns-3 pauses
(ADR-0002, decision 1) and reads each node's state there.
"""

from __future__ import annotations

import heapq
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

import simpy

from deltasim.edge.battery import Battery
from deltasim.edge.compute import NS_PER_S, TaskCost, task_cost
from deltasim.edge.profiles import DeviceProfile
from deltasim.edge.tasks import Task, TaskClass


@dataclass(frozen=True)
class Admission:
    """The answer to a submitted task: refused, or when it will start and end."""

    task_id: int
    node: str
    accepted: bool
    arrival_ns: int
    start_ns: int | None = None
    end_ns: int | None = None
    cost: TaskCost | None = None
    reason: str = ""


@dataclass(frozen=True)
class TaskRecord:
    """A task that ran on a node, as SimPy ran it."""

    task_id: int
    node: str
    arrival_ns: int
    start_ns: int
    end_ns: int
    incremental_energy_j: float
    total_energy_j: float

    @property
    def queue_ns(self) -> int:
        return self.start_ns - self.arrival_ns


@dataclass(frozen=True)
class JobRecord:
    """An inference job (one decision of an agent) that ran on a node, as SimPy ran it."""

    job_id: int
    node: str
    arrival_ns: int
    start_ns: int
    end_ns: int
    incremental_energy_j: float


@dataclass(frozen=True)
class NodeState:
    """A node at one instant. Integrals run from time 0.

    Tasks and inference jobs share the slots and the queue: ``busy_slots``,
    ``queued`` and the integrals count both; the ``inference_*`` fields count
    the jobs alone.
    """

    node: str
    t_ns: int
    slots: int
    busy_slots: int
    queued: int
    busy_slot_ns: int  # ∫ busy slots dt
    in_system_ns: int  # ∫ (busy + queued) dt
    energy_j: float  # P_idle·t + incremental energy of every task and job so far
    soc: float | None  # None without a battery
    available: bool
    inference_busy_slot_ns: int = 0  # ∫ slots busy with inference jobs dt
    inference_energy_j: float = 0.0  # incremental energy of the jobs so far

    def mean_inference_utilization(self, since: NodeState) -> float:
        """The share of the slots busy with inference between ``since`` and this state."""
        span = self.t_ns - since.t_ns
        if span <= 0:
            return 0.0
        busy = self.inference_busy_slot_ns - since.inference_busy_slot_ns
        return busy / (self.slots * span)

    @property
    def utilization(self) -> float:
        """Busy slots over slots, at this instant."""
        return self.busy_slots / self.slots

    def mean_utilization(self, since: NodeState) -> float:
        """u = busy time / (c·Δt) between ``since`` and this state."""
        span = self.t_ns - since.t_ns
        if span <= 0:
            return self.utilization
        return (self.busy_slot_ns - since.busy_slot_ns) / (self.slots * span)


class EdgeNode:
    """One device, MEC server or cloud host."""

    def __init__(self, env: simpy.Environment, name: str, profile: DeviceProfile) -> None:
        self.env = env
        self.name = name
        self.profile = profile
        self.battery = Battery.from_spec(profile.battery) if profile.battery else None
        self.completed: list[TaskRecord] = []
        self.inferences: list[JobRecord] = []
        self._slots = simpy.Resource(env, capacity=profile.slots)
        self._free_at = [0] * profile.slots  # predicted instant each slot frees, a heap
        self._costs: dict[str, TaskCost] = {}
        self._busy = 0
        self._queued = 0
        self._task_power = 0.0
        self._last_ns = int(env.now)
        self._energy_j = 0.0
        self._busy_slot_ns = 0
        self._in_system_ns = 0
        self._inference_busy = 0
        self._inference_power = 0.0
        self._inference_busy_slot_ns = 0
        self._inference_energy_j = 0.0

    def cost(self, task_class: TaskClass) -> TaskCost:
        """Time and power of one task of the class on this node."""
        cost = self._costs.get(task_class.name)
        if cost is None:
            cost = self._costs[task_class.name] = task_cost(self.profile, task_class)
        return cost

    def submit(self, task: Task) -> Admission:
        """Queue a task arriving now; say when it will start and end."""
        now = int(self.env.now)
        self._account(now)
        if self.battery is not None and not self.battery.available(self._energy_j):
            return Admission(task.task_id, self.name, False, now, reason="battery")
        cost = self.cost(task.task_class)
        start, end = self._reserve(now, cost.exec_ns)
        self.env.process(self._run(task, cost, now))
        return Admission(task.task_id, self.name, True, now, start, end, cost)

    def submit_job(self, job_id: int, exec_ns: int, power_w: float) -> Admission:
        """Queue an inference job arriving now, holding a slot for ``exec_ns``.

        ``power_w`` is p_i, what it adds to the node's power while it runs. A
        node whose battery is spent refuses it, as it refuses a task.
        """
        now = int(self.env.now)
        self._account(now)
        if self.battery is not None and not self.battery.available(self._energy_j):
            return Admission(job_id, self.name, False, now, reason="battery")
        start, end = self._reserve(now, exec_ns)
        self.env.process(self._run_job(job_id, exec_ns, power_w, now))
        return Admission(job_id, self.name, True, now, start, end)

    def _reserve(self, now: int, exec_ns: int) -> tuple[int, int]:
        """(start, end) of work arriving now, FIFO on the first slot to free."""
        start = max(now, heapq.heappop(self._free_at))
        end = start + exec_ns
        heapq.heappush(self._free_at, end)
        self._queued += 1
        return start, end

    def wait_ns(self) -> int:
        """How long a task submitted now would wait for a slot; 0 if one is free.

        The waiting time a new arrival would see (the virtual waiting time of
        the queue), exact because every queued task's end is known.
        """
        return max(0, self._free_at[0] - int(self.env.now))

    def state(self) -> NodeState:
        now = int(self.env.now)
        self._account(now)
        soc = available = None
        if self.battery is not None:
            soc = self.battery.soc(self._energy_j)
            available = self.battery.available(self._energy_j)
        return NodeState(
            node=self.name,
            t_ns=now,
            slots=self.profile.slots,
            busy_slots=self._busy,
            queued=self._queued,
            busy_slot_ns=self._busy_slot_ns,
            in_system_ns=self._in_system_ns,
            energy_j=self._energy_j,
            soc=soc,
            available=True if available is None else available,
            inference_busy_slot_ns=self._inference_busy_slot_ns,
            inference_energy_j=self._inference_energy_j,
        )

    def _run(self, task: Task, cost: TaskCost, arrival: int) -> Generator[Any, Any, None]:
        with self._slots.request() as slot:
            yield slot
            start = self._begin(cost.task_power_w)
            yield self.env.timeout(cost.exec_ns)
            end = self._end(cost.task_power_w)
            self.completed.append(
                TaskRecord(
                    task.task_id,
                    self.name,
                    arrival,
                    start,
                    end,
                    cost.incremental_energy_j,
                    cost.total_energy_j,
                )
            )

    def _run_job(
        self, job_id: int, exec_ns: int, power_w: float, arrival: int
    ) -> Generator[Any, Any, None]:
        with self._slots.request() as slot:
            yield slot
            start = self._begin(power_w)
            self._inference_busy += 1
            self._inference_power += power_w
            yield self.env.timeout(exec_ns)
            self._account(int(self.env.now))
            self._inference_busy -= 1
            self._inference_power -= power_w
            if not self._inference_busy:
                self._inference_power = 0.0
            end = self._end(power_w)
            self.inferences.append(
                JobRecord(job_id, self.name, arrival, start, end, power_w * exec_ns / NS_PER_S)
            )

    def _begin(self, power_w: float) -> int:
        start = int(self.env.now)
        self._account(start)
        self._queued -= 1
        self._busy += 1
        self._task_power += power_w
        return start

    def _end(self, power_w: float) -> int:
        end = int(self.env.now)
        self._account(end)
        self._busy -= 1
        self._task_power -= power_w
        if not self._busy:
            self._task_power = 0.0  # no rounding left over between busy periods
        return end

    def _account(self, now: int) -> None:
        span = now - self._last_ns
        if span:
            power = self.profile.idle_power_w.value + self._task_power
            self._energy_j += power * span / NS_PER_S
            self._busy_slot_ns += self._busy * span
            self._in_system_ns += (self._busy + self._queued) * span
            self._inference_busy_slot_ns += self._inference_busy * span
            self._inference_energy_j += self._inference_power * span / NS_PER_S
            self._last_ns = now


class EdgeSim:
    """The SimPy clock (integer ns) and the nodes on it."""

    def __init__(self) -> None:
        self.env = simpy.Environment(initial_time=0)
        self.nodes: dict[str, EdgeNode] = {}

    @property
    def now_ns(self) -> int:
        return int(self.env.now)

    def add_node(self, name: str, profile: DeviceProfile) -> EdgeNode:
        if name in self.nodes:
            raise ValueError(f"node '{name}' already exists")
        node = self.nodes[name] = EdgeNode(self.env, name, profile)
        return node

    def advance(self, t_ns: int) -> None:
        """Run every event up to and including ``t_ns``; the clock ends at ``t_ns``."""
        if t_ns < self.now_ns:
            raise ValueError(f"cannot go back from {self.now_ns} ns to {t_ns} ns")
        if t_ns > self.now_ns:
            self.env.run(until=t_ns)
        while self.env.peek() <= t_ns:
            self.env.step()

    def submit(self, node: str, task: Task) -> Admission:
        """Queue a task on a node at the current instant."""
        return self.nodes[node].submit(task)

    def submit_job(self, node: str, job_id: int, exec_ns: int, power_w: float) -> Admission:
        """Queue an inference job on a node at the current instant."""
        return self.nodes[node].submit_job(job_id, exec_ns, power_w)

    def next_event_ns(self) -> int | None:
        """Instant of the next SimPy event, or None when nothing is scheduled."""
        t = self.env.peek()
        return None if t == float("inf") else int(t)

    def state(self) -> dict[str, NodeState]:
        return {name: node.state() for name, node in self.nodes.items()}

    def pop_completed(self) -> list[TaskRecord]:
        """Tasks finished since the last call, ordered by end, then id."""
        done = [r for node in self.nodes.values() for r in node.completed]
        for node in self.nodes.values():
            node.completed = []
        return sorted(done, key=lambda r: (r.end_ns, r.task_id))
