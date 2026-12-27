# SPDX-License-Identifier: GPL-2.0-or-later
"""The edge co-simulation: the SimPy edge model in lockstep with ns-3 (F2).

:class:`EdgeCoSim` is two things in one episode: the ns-3 backend's pause
handler (``edge_protocol.PauseHandler``) and the environment's edge model
(``deltasim.env.EdgeModel``), which takes the agents' ``SetPlacement`` or,
with an agent that decides per task, asks it where each task runs.

Every task of the episode is drawn before it starts (``draw_tasks``), at
``edge.start_ms`` plus the drawn instants, and ns-3 is asked to pause at each
arrival (``Wake``). At every pause, in this order:

1. the SimPy clock advances to the pause;
2. the events of the pause are handled: when a task's upload ends
   (``UploadEnd``) the task is queued on its host and its result is asked for
   at the instant its execution ends (``Return``); when a result reaches its
   UE (``ResultEnd``) the task is done;
3. the local tasks whose decision reached their UE now are queued on it;
4. what was scheduled for this instant runs (:meth:`EdgeCoSim.schedule`):
   the decisions of an agent that runs on a node and gets its observation
   late, whose inference enters the node's queue now, t_dec + d_obs, and the
   tasks a busy agent takes from its queue now (F3);
5. the tasks arriving at this instant go where the placement table says, or,
   with an agent that decides per task, where it answers (``PlaceTask``):
   onto the UE's own node (``device``), or to a host over TCP (``Send``).
   With a decision per task, the task leaves its UE only when the decision
   reaches it, t_leave = arrival + the decision's delay (with the wait for a
   busy agent): a remote task is sent at t_leave, and a local one is queued
   then (ns-3 pauses there);
6. ns-3 is asked to pause at the next arrival, and at every instant
   scheduled since the last pause.

At grid pauses the state of every node is sampled for ``edge_state.csv``, and
:meth:`EdgeCoSim.view` takes the snapshot the agents get as ``obs.edge``.
After the episode, :meth:`EdgeCoSim.finish` reads ns-3's
``edge_transfers.csv``, computes each task's latency and energy and writes
``tasks.csv`` and ``edge_state.csv``. The models are in
docs/explanation/edge-models.md.
"""

from __future__ import annotations

import csv
import heapq
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from deltasim.backends.ns3.edge_protocol import (
    RESULT_HEADER_BYTES,
    TASK_HEADER_BYTES,
    TRANSFERS_FILE,
    EdgeProtocolError,
    Pause,
    Request,
    ResultEnd,
    Return,
    Send,
    UploadEnd,
    Wake,
)
from deltasim.config.edge import DEVICE, UE_NODE_PREFIX, ResolvedEdge
from deltasim.edge.arrivals import draw_tasks
from deltasim.edge.compute import NS_PER_S, TaskCost
from deltasim.edge.node import Admission, EdgeSim, NodeState
from deltasim.edge.placement import PlacementTable
from deltasim.edge.radio import Direction, RadioEnergy, Transfer, radio_energy
from deltasim.edge.resolved import EdgeModels
from deltasim.edge.tasks import Task
from deltasim.outputs.schema import EDGE_STATE, TASKS
from deltasim.timing import NS_PER_MS, AppliedAction, SentAction, delay_ns
from deltasim.types import ActionError, EdgeView, NodeView, PlaceTask, TaskResult, TaskView

__all__ = ["EdgeCoSim", "EdgeOutcome", "TaskDecider", "ue_node"]

TaskDecider = Callable[[TaskView, EdgeView], SentAction | None]
"""Where a task runs, decided per task: given the task and the edge at its arrival,
the ``PlaceTask`` as the environment sends it (``EdgeAgenticEnv.dispatch``), or
None when the decision is sent later: then the decider calls
:meth:`EdgeCoSim.decided` with it, from a callback it scheduled."""

Scheduled = Callable[[], Sequence[Request]]
"""What runs at a scheduled instant, in the pause handler; returns requests for ns-3."""


def ue_node(imsi: int) -> str:
    """Name of a UE's own node in the edge model: ``ue-3``."""
    return f"{UE_NODE_PREFIX}{imsi}"


@dataclass
class _Trace:
    """What happened to one task, filled in as the episode runs."""

    task: Task
    target: str
    action_id: int | None  # the SetPlacement or PlaceTask that chose the target
    node: str  # where it runs: ue-<imsi> or a host
    leave_ns: int  # when it left its UE's queue of decisions: for a remote task, the send
    agent_wait_ns: int = 0  # of the time before it left, the wait for a busy agent
    refused: bool = False
    refused_ns: int | None = None
    send_ns: int | None = None
    upload_end_ns: int | None = None
    start_ns: int | None = None
    end_ns: int | None = None
    return_ns: int | None = None
    result_ns: int | None = None
    cost: TaskCost | None = None

    @property
    def remote(self) -> bool:
        return self.target != DEVICE


@dataclass(frozen=True)
class _Sample:
    k: int
    state: NodeState
    utilization: float
    in_system_mean: float
    inference_utilization: float


@dataclass(frozen=True)
class EdgeOutcome:
    """What :meth:`EdgeCoSim.finish` found.

    Attributes:
        summary: the episode's edge columns of ``summary.csv``.
        problems: integrity problems between ns-3's records and the edge
            model's; empty when all is well.
    """

    summary: Mapping[str, object]
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _TransferRow:
    task_id: int
    direction: Direction
    imsi: int
    host: str
    n_bytes: int
    t_start_ns: int
    t_end_ns: int | None
    tb_bytes: Mapping[str, int]  # by radio
    status: str


class EdgeCoSim:
    """Tasks, nodes and placements of one experiment's edge, one episode at a time.

    Args:
        edge: the experiment's resolved edge section.
        models: its profiles and task classes (``edge_models(edge)``).
        sim_time_ms: length of an episode; no task arrives at or after it.
    """

    def __init__(self, edge: ResolvedEdge, models: EdgeModels, sim_time_ms: int) -> None:
        self.edge = edge
        self.models = models
        self.end_ns = sim_time_ms * NS_PER_MS
        self.start_ns = edge.start_ms * NS_PER_MS
        if self.start_ns >= self.end_ns:
            raise ValueError("edge.start_ms must be before the end of the episode")
        self._hosts = tuple(h.name for h in edge.hosts)
        self._sources = [
            (ue, models.task_classes[s.task_class], s.arrival) for s in edge.tasks for ue in s.ues
        ]
        self._ues = sorted({ue for s in edge.tasks for ue in s.ues})
        self._decider: TaskDecider | None = None
        self.reset(0)

    # -- the environment's edge model ----------------------------------------------

    @property
    def targets(self) -> frozenset[str]:
        return frozenset({DEVICE, *self._hosts})

    @property
    def task_classes(self) -> frozenset[str]:
        return frozenset(s.task_class for s in self.edge.tasks)

    def reset(self, seed: int) -> None:
        """A new episode: new nodes, new tasks (drawn from ``seed``), an empty table."""
        self.sim = EdgeSim()
        for ue in self._ues:
            self.sim.add_node(ue_node(ue), self.models.ue_profile)
        for host in self._hosts:
            self.sim.add_node(host, self.models.hosts[host])
        drawn = draw_tasks(self._sources, episode_seed=seed, until_ns=self.end_ns - self.start_ns)
        self.tasks = [replace(t, arrival_ns=t.arrival_ns + self.start_ns) for t in drawn]
        self.placements = PlacementTable(initial=self.edge.initial_target)
        self._next = 0  # index in self.tasks of the next arrival
        self._traces: dict[int, _Trace] = {}
        self._grid_pauses = 0
        self._last_grid_ns: int | None = None
        self._wakes: set[int] = set()  # instants ns-3 was asked to pause at
        self._decisions: dict[int, AppliedAction] = {}  # the PlaceTask of each task
        self._leaving: list[tuple[int, int]] = []  # heap of (t_leave, task id), local tasks
        self._previous = self.sim.state()  # integrals at t = 0
        self._samples: list[_Sample] = []
        classes = [self.models.task_classes[name] for name in sorted(self.task_classes)]
        self._exec_ms = {
            name: {c.name: node.cost(c).exec_ns / NS_PER_MS for c in classes}
            for name, node in self.sim.nodes.items()
        }
        self._finished: list[tuple[int, int]] = []  # (instant, task id), as they finish
        self._window_from = 0  # index in _finished of the first since the last grid pause
        self._local_ends: list[tuple[int, int]] = []  # heap of (end, task id), local tasks
        self._grid_view: EdgeView | None = None
        self._scheduled: list[tuple[int, int, Scheduled]] = []  # heap of (instant, seq, fn)
        self._seq = 0
        self._new_wakes: list[int] = []  # instants scheduled since ns-3 was last told
        self._undecided: dict[int, Task] = {}  # arrived, decision not sent yet

    def decide_per_task(self, decider: TaskDecider | None) -> None:
        """Ask ``decider`` where each task runs, at its arrival, instead of the table.

        Set before the episode starts; ``None`` goes back to the placement table.
        """
        self._decider = decider

    def place(self, sent: Sequence[SentAction], t_dec_ns: int | None = None) -> None:
        """Take ``SetPlacement`` actions decided at ``t_dec_ns`` (default: the last grid pause).

        An agent whose observation came late sends its actions after its
        grid pause, at t_dec + d_obs; their delay still counts from t_dec.
        """
        if self._decider is not None:
            raise ActionError(
                f"agent '{sent[0].agent}' sent {sent[0].action!r}, but an agent decides "
                "where each task runs (PlaceTask), so no SetPlacement is taken"
            )
        if self._last_grid_ns is None:
            raise RuntimeError("placements arrive after a grid pause; ns-3 has not paused yet")
        self.placements.add(sent, t_dec_ns=self._last_grid_ns if t_dec_ns is None else t_dec_ns)

    @property
    def last_grid_ns(self) -> int | None:
        """The instant of the last grid pause: the decision instant t_dec of its step."""
        return self._last_grid_ns

    @property
    def now_ns(self) -> int:
        """The edge's clock: the instant ns-3 is paused at."""
        return self.sim.now_ns

    # -- decisions of agents that run on a node (F3) ------------------------------------

    def submit_inference(self, node: str, job_id: int, exec_ns: int, power_w: float) -> Admission:
        """Queue the inference of a decision on ``node`` now (deltasim.edge.node)."""
        if node not in self.sim.nodes:
            raise ValueError(f"no node '{node}' in the edge model")
        return self.sim.submit_job(node, job_id, exec_ns, power_w)

    def schedule(self, t_ns: int, fn: Scheduled) -> bool:
        """Run ``fn`` in the pause handler at ``t_ns``, asking ns-3 to pause then.

        Returns False, and schedules nothing, when ``t_ns`` is at or after the
        end of the episode. At a pause, what is scheduled runs after the
        local tasks leave their UEs and before the arrivals, in the order it
        was scheduled.
        """
        if t_ns < self.sim.now_ns:
            raise ValueError(f"cannot schedule at {t_ns} ns, before now ({self.sim.now_ns} ns)")
        if t_ns >= self.end_ns:
            return False
        heapq.heappush(self._scheduled, (t_ns, self._seq, fn))
        self._seq += 1
        if t_ns > self.sim.now_ns:
            self._new_wakes.append(t_ns)
        return True

    def pending(self) -> list[Request]:
        """The pauses asked for outside the handler (by :meth:`schedule` after a grid pause).

        The ns-3 backend writes them while ns-3 is still paused on the grid,
        before it releases it.
        """
        return self._drain_wakes()

    def _drain_wakes(self) -> list[Request]:
        wakes, self._new_wakes = self._new_wakes, []
        return [r for t in wakes for r in self._wake(t)]

    def _run_scheduled(self, now: int) -> list[Request]:
        requests: list[Request] = []
        while self._scheduled and self._scheduled[0][0] <= now:
            t_ns, _, fn = heapq.heappop(self._scheduled)
            if t_ns < now:
                raise EdgeProtocolError(
                    f"a decision was scheduled at {t_ns} ns, but ns-3 did not pause then "
                    f"(next pause at {now} ns)"
                )
            requests += fn()
        return requests

    def applied_actions(self) -> dict[int, AppliedAction]:
        """What became of each ``SetPlacement`` and ``PlaceTask``, by action id."""
        return {**self.placements.applied(self.end_ns), **self._decisions}

    def grid_view(self) -> EdgeView | None:
        """The edge at the last grid pause (``obs.edge``); None before the first."""
        return self._grid_view

    def view(self) -> EdgeView:
        """The edge now: every node, and the tasks finished since the last grid pause.

        A node's ``backlog_ms`` is how long a task submitted now would wait
        for a slot. A task is finished when its result reaches its UE, when
        it ends on its UE, or when it is refused.
        """
        now = self.sim.now_ns
        self._collect(now)
        nodes = {}
        for name, s in self.sim.state().items():
            nodes[name] = NodeView(
                name=name,
                kind="ue" if name.startswith(UE_NODE_PREFIX) else "host",
                slots=s.slots,
                busy_slots=s.busy_slots,
                queued=s.queued,
                backlog_ms=self.sim.nodes[name].wait_ns() / NS_PER_MS,
                exec_ms=self._exec_ms[name],
                soc=s.soc,
                available=s.available,
            )
        window = sorted(self._finished[self._window_from :])
        finished = tuple(self._result(self._traces[task_id], t) for t, task_id in window)
        return EdgeView(
            t_ms=now / NS_PER_MS,
            nodes=nodes,
            finished=finished,
            initial_target=self.edge.initial_target,
        )

    # -- the pause handler -------------------------------------------------------------

    def __call__(self, pause: Pause) -> list[Request]:
        now = pause.t_ns
        self.sim.advance(now)
        self._collect(now)
        requests: list[Request] = []
        for event in pause.events:
            if isinstance(event, UploadEnd):
                requests += self._upload_end(event)
            else:
                self._result_end(event)
        while self._leaving and self._leaving[0][0] <= now:
            t_leave, task_id = heapq.heappop(self._leaving)
            if t_leave < now:
                raise EdgeProtocolError(
                    f"task {task_id} was due to leave its UE at {t_leave} ns, but ns-3 did "
                    f"not pause then (next pause at {now} ns)"
                )
            trace = self._traces[task_id]
            self._admit(trace, self.sim.submit(trace.node, trace.task))
        requests += self._run_scheduled(now)
        while self._next < len(self.tasks) and self.tasks[self._next].arrival_ns <= now:
            task = self.tasks[self._next]
            self._next += 1
            if task.arrival_ns < now:
                raise EdgeProtocolError(
                    f"task {task.task_id} arrived at {task.arrival_ns} ns, but ns-3 did not "
                    f"pause then (next pause at {now} ns)"
                )
            requests += self._arrive(task, now)
        if self._next < len(self.tasks):
            requests += self._wake(self.tasks[self._next].arrival_ns)
        requests += self._drain_wakes()
        if pause.reason == "grid":
            self._grid_pauses += 1
            self._last_grid_ns = now
            self._sample()
            self._grid_view = self.view()
            self._window_from = len(self._finished)
        return requests

    def _wake(self, t_ns: int) -> list[Request]:
        """Ask ns-3 to pause at ``t_ns``, once."""
        if t_ns in self._wakes:
            return []
        self._wakes.add(t_ns)
        return [Wake(t_ns)]

    def _arrive(self, task: Task, now: int) -> list[Request]:
        if self._decider is None:
            target, action_id = self.placements.target(task.ue, task.task_class.name, now)
            return self._place_task(task, target, action_id, now, now)
        sent = self._decider(task_view(task), self.view())
        if sent is None:  # sent later, through decided()
            self._undecided[task.task_id] = task
            return []
        return self._decided(task, sent, now)

    def decided(self, task_id: int, sent: SentAction) -> list[Request]:
        """The ``PlaceTask`` of a task whose decision was sent after its arrival (now)."""
        task = self._undecided.pop(task_id, None)
        if task is None:
            raise ValueError(f"task {task_id} is not waiting for its decision")
        return self._decided(task, sent, self.sim.now_ns)

    def _decided(self, task: Task, sent: SentAction, now: int) -> list[Request]:
        assert isinstance(sent.action, PlaceTask), "checked by the decider"
        action_id = sent.action_id
        t_leave = task.arrival_ns + delay_ns(sent.action.delay_ms)
        wait = delay_ns(sent.delays.agent_wait_ms)
        if t_leave < now:
            raise ValueError(f"task {task.task_id} would leave at {t_leave} ns, before now")
        left = t_leave < self.end_ns
        self._decisions[action_id] = AppliedAction(
            action_id,
            task.arrival_ns,
            t_leave,
            t_leave if left else None,
            "applied" if left else "episode_ended",
        )
        return self._place_task(task, sent.action.target, action_id, t_leave, now, wait)

    def _place_task(
        self,
        task: Task,
        target: str,
        action_id: int | None,
        t_leave: int,
        now: int,
        agent_wait_ns: int = 0,
    ) -> list[Request]:
        node = ue_node(task.ue) if target == DEVICE else target
        trace = _Trace(task, target, action_id, node, t_leave, agent_wait_ns)
        self._traces[task.task_id] = trace
        if t_leave >= self.end_ns:
            return []  # the decision came too late: the task never left its UE
        if target == DEVICE:
            if t_leave == now:
                self._admit(trace, self.sim.submit(trace.node, task))
                return []
            heapq.heappush(self._leaving, (t_leave, task.task_id))
            return self._wake(t_leave)
        trace.send_ns = t_leave
        return [
            Send(
                task.task_id,
                task.ue,
                target,
                task.task_class.d_in_bytes.value,
                task.task_class.d_out_bytes.value,
                t_leave,
            )
        ]

    def _upload_end(self, event: UploadEnd) -> list[Request]:
        trace = self._traces.get(event.task_id)
        if trace is None or trace.send_ns is None or trace.node != event.host:
            raise EdgeProtocolError(f"{event}: no such task was sent to that host")
        trace.upload_end_ns = event.t_ns
        admission = self.sim.submit(event.host, trace.task)
        self._admit(trace, admission)
        if not admission.accepted:
            return []
        assert admission.end_ns is not None
        trace.return_ns = admission.end_ns
        return [Return(event.task_id, admission.end_ns)]

    def _result_end(self, event: ResultEnd) -> None:
        trace = self._traces.get(event.task_id)
        if trace is None or trace.return_ns is None:
            raise EdgeProtocolError(f"{event}: no result of that task was sent")
        trace.result_ns = event.t_ns
        self._finished.append((event.t_ns, event.task_id))

    def _admit(self, trace: _Trace, admission: Admission) -> None:
        if not admission.accepted:
            trace.refused, trace.refused_ns = True, admission.arrival_ns
            self._finished.append((admission.arrival_ns, trace.task.task_id))
            return
        trace.start_ns, trace.end_ns, trace.cost = (
            admission.start_ns,
            admission.end_ns,
            admission.cost,
        )
        if not trace.remote:
            assert admission.end_ns is not None
            heapq.heappush(self._local_ends, (admission.end_ns, trace.task.task_id))

    def _collect(self, now: int) -> None:
        """Count the local tasks that have ended by ``now`` as finished."""
        while self._local_ends and self._local_ends[0][0] <= now:
            self._finished.append(heapq.heappop(self._local_ends))

    def _result(self, t: _Trace, t_ns: int) -> TaskResult:
        """A finished task (at ``t_ns``) as agents see it."""
        task = t.task
        parts = _parts(t, t.upload_end_ns, t.start_ns, t.end_ns, t.result_ns)
        latency = None if t.refused else t_ns - task.arrival_ns
        deadline = task.deadline_ns
        return TaskResult(
            task_id=task.task_id,
            imsi=task.ue,
            task_class=task.task_class.name,
            target=t.target,
            status="refused" if t.refused else "ok",
            t_ms=t_ns / NS_PER_MS,
            latency_ms=_ms_or_none(latency),
            agent_wait_ms=t.agent_wait_ns / NS_PER_MS,
            decision_ms=(t.leave_ns - task.arrival_ns - t.agent_wait_ns) / NS_PER_MS,
            **{k: _ms_or_none(v) for k, v in parts.items()},
            deadline_met=None if deadline is None else (not t.refused and t_ns <= deadline),
        )

    def _sample(self) -> None:
        state = self.sim.state()
        for name, s in state.items():
            before = self._previous[name]
            span = s.t_ns - before.t_ns
            in_system = (
                (s.in_system_ns - before.in_system_ns) / span
                if span > 0
                else s.busy_slots + s.queued
            )
            self._samples.append(
                _Sample(
                    self._grid_pauses,
                    s,
                    s.mean_utilization(before),
                    in_system,
                    s.mean_inference_utilization(before),
                )
            )
        self._previous = state

    # -- after the episode -------------------------------------------------------------

    def finish(self, workdir: Path | None, episode_dir: Path) -> EdgeOutcome:
        """Write ``tasks.csv`` and ``edge_state.csv``; return the summary and any problems.

        ``workdir`` is the ns-3 folder of the episode (``edge_transfers.csv``);
        ``None`` if ns-3 never started.
        """
        problems: list[str] = []
        # Local tasks may end between the last pause and the end of the episode.
        self.sim.advance(max(self.end_ns, self.sim.now_ns))
        late = [t.task_id for t in self.tasks[self._next :] if t.arrival_ns < self.end_ns]
        if late and self._grid_pauses:
            problems.append(
                f"{len(late)} tasks never arrived because ns-3 did not pause for them "
                f"(the first is task {late[0]})"
            )
        stuck = sorted(task_id for t, task_id in self._leaving if t < self.end_ns)
        if stuck and self._grid_pauses:
            problems.append(
                f"{len(stuck)} local tasks never left their UE because ns-3 did not pause "
                f"for them (the first is task {stuck[0]})"
            )
        transfers = self._read_transfers(workdir, problems)
        radio = self._radio(transfers, problems)
        rows = [self._row(trace, transfers, radio) for trace in self._traces.values()]
        rows += [self._undecided_row(task) for task in self._undecided.values()]
        rows.sort(key=lambda r: int(str(r["task_id"])))  # ids follow arrivals (draw_tasks)
        with (episode_dir / TASKS.file).open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=TASKS.header)
            writer.writeheader()
            writer.writerows(rows)
        self._write_state(episode_dir / EDGE_STATE.file)
        return EdgeOutcome(self._summary(rows), problems)

    def _read_transfers(
        self, workdir: Path | None, problems: list[str]
    ) -> dict[tuple[int, str], _TransferRow]:
        path = workdir / TRANSFERS_FILE if workdir is not None else None
        sent = any(t.remote for t in self._traces.values())
        if path is None or not path.is_file():
            if sent and workdir is not None:
                problems.append(f"tasks were sent, but ns-3 wrote no {TRANSFERS_FILE}")
            return {}
        out: dict[tuple[int, str], _TransferRow] = {}
        with path.open(newline="") as fh:
            for raw in csv.DictReader(fh):
                if raw["direction"] not in ("up", "down"):
                    problems.append(f"{TRANSFERS_FILE}: unknown direction {raw['direction']!r}")
                    continue
                row = _TransferRow(
                    task_id=int(raw["task_id"]),
                    direction=cast(Direction, raw["direction"]),
                    imsi=int(raw["imsi"]),
                    host=raw["host"],
                    n_bytes=int(raw["bytes"]),
                    t_start_ns=int(raw["t_start_ns"]),
                    t_end_ns=int(raw["t_end_ns"]) if raw["t_end_ns"] else None,
                    tb_bytes={"nr": int(raw["nr_tb_bytes"]), "lte": int(raw["lte_tb_bytes"])},
                    status=raw["status"],
                )
                key = (row.task_id, row.direction)
                if key in out:
                    problems.append(f"{TRANSFERS_FILE}: task {key[0]} {key[1]} recorded twice")
                out[key] = row
        expected = self._expected_transfers()
        for (task_id, direction), row in out.items():
            want = expected.pop((task_id, direction), None)
            if want is None:
                problems.append(f"{TRANSFERS_FILE}: task {task_id} {direction} was never asked for")
                continue
            problem = _transfer_problem(row, *want)
            if problem:
                problems.append(f"{TRANSFERS_FILE}: task {task_id} {direction}: {problem}")
        for missing_id, missing_direction in sorted(expected):
            problems.append(f"task {missing_id}: ns-3 recorded no {missing_direction} transfer")
        return out

    def _expected_transfers(
        self,
    ) -> dict[tuple[int, str], tuple[_Trace, int, int, int | None]]:
        """(trace, bytes, start, end seen in a pause) of every transfer asked of ns-3."""
        out: dict[tuple[int, str], tuple[_Trace, int, int, int | None]] = {}
        for t in self._traces.values():
            cls = t.task.task_class
            if t.send_ns is not None:
                d_in = TASK_HEADER_BYTES + cls.d_in_bytes.value
                out[(t.task.task_id, "up")] = (t, d_in, t.send_ns, t.upload_end_ns)
            if t.return_ns is not None and t.return_ns < self.end_ns:
                d_out = RESULT_HEADER_BYTES + cls.d_out_bytes.value
                out[(t.task.task_id, "down")] = (t, d_out, t.return_ns, t.result_ns)
        return out

    def _radio(
        self, transfers: Mapping[tuple[int, str], _TransferRow], problems: list[str]
    ) -> dict[int, RadioEnergy]:
        """Radio energy of each task: its bytes split between NR and LTE as the TB bytes were."""
        items: list[Transfer] = []
        owners: list[int] = []
        for row in transfers.values():
            trace = self._traces.get(row.task_id)
            if trace is None:
                continue
            total_tb = sum(row.tb_bytes.values())
            if total_tb == 0:
                if row.status == "ok":
                    problems.append(
                        f"{TRANSFERS_FILE}: task {row.task_id} {row.direction} ended with no "
                        "transport-block bytes on either radio"
                    )
                continue
            nr = round(row.n_bytes * row.tb_bytes["nr"] / total_tb)
            end = row.t_end_ns if row.t_end_ns is not None else self.end_ns
            for rat, n_bytes in (("nr", nr), ("lte", row.n_bytes - nr)):
                if n_bytes > 0:
                    items.append(
                        Transfer(row.imsi, rat, row.direction, row.t_start_ns, end, n_bytes)
                    )
                    owners.append(row.task_id)
        until = max([self.end_ns, *(tr.end_ns for tr in items)])
        report = radio_energy(items, self.models.radio, until_ns=until)
        out: dict[int, RadioEnergy] = {}
        for task_id, energy in zip(owners, report.per_transfer, strict=True):
            out.setdefault(task_id, RadioEnergy()).add(energy)
        return out

    def _row(
        self,
        t: _Trace,
        transfers: Mapping[tuple[int, str], _TransferRow],
        radio: Mapping[int, RadioEnergy],
    ) -> dict[str, object]:
        end = self.end_ns
        task, cls = t.task, t.task.task_class

        def happened(ns: int | None) -> int | None:
            return ns if ns is not None and ns <= end else None

        def clip(a: int | None, b: int | None) -> int:
            """Time from a to b that falls inside the episode."""
            if a is None:
                return 0
            return max(0, min(end if b is None else b, end) - min(a, end))

        leave, upload_end, start, stop, result = (
            happened(t.leave_ns),
            happened(t.upload_end_ns),
            happened(t.start_ns),
            happened(t.end_ns),
            happened(t.result_ns),
        )
        done = result if t.remote else stop
        status = "refused" if t.refused else ("ok" if done is not None else "unfinished")
        parts = _parts(t, upload_end, start, stop, result)
        latency = _span(task.arrival_ns, done) if status == "ok" else None

        deadline_ns = task.deadline_ns
        met: bool | None = None
        if deadline_ns is not None:
            if status == "ok":
                assert done is not None
                met = done <= deadline_ns
            elif status == "refused" or deadline_ns < end:
                met = False

        up, down = transfers.get((task.task_id, "up")), transfers.get((task.task_id, "down"))
        energy: dict[str, float | None] = dict.fromkeys(
            [
                "ue_compute_j",
                "ue_radio_transfer_j",
                "ue_radio_promotion_j",
                "ue_radio_tail_j",
                "ue_wait_j",
                "ue_total_j",
                "host_incremental_j",
            ]
        )
        if not t.refused and leave is not None and leave < end:
            cost = t.cost
            busy_s = clip(t.start_ns, t.end_ns) / NS_PER_S
            if not t.remote:
                assert cost is not None
                energy["ue_compute_j"] = (cost.task_power_w + cost.idle_share_w) * busy_s
            else:
                r = radio.get(task.task_id, RadioEnergy())
                energy["ue_radio_transfer_j"] = r.transfer_j
                energy["ue_radio_promotion_j"] = r.promotion_j
                energy["ue_radio_tail_j"] = r.tail_j
                assert t.send_ns is not None  # sent at t_leave
                window = clip(t.send_ns, t.result_ns)  # from the send: not the decision
                upload = clip(t.send_ns, t.upload_end_ns)
                download = clip(t.return_ns, t.result_ns) if t.return_ns is not None else 0
                wait_s = max(0, window - upload - download) / NS_PER_S
                energy["ue_wait_j"] = self.models.ue_profile.idle_power_w.value * wait_s
                if cost is not None:
                    energy["host_incremental_j"] = cost.task_power_w * busy_s
            energy["ue_total_j"] = sum(
                v or 0.0 for k, v in energy.items() if k.startswith("ue_") and k != "ue_total_j"
            )

        return {
            "task_id": task.task_id,
            "imsi": task.ue,
            "task_class": cls.name,
            "target": t.target,
            "action_id": "" if t.action_id is None else t.action_id,
            "status": status,
            "arrival_ms": _ms(task.arrival_ns),
            "upload_end_ms": _ms(upload_end),
            "start_ms": _ms(start),
            "end_ms": _ms(stop),
            "result_ms": _ms(result),
            **{k: _ms(v) for k, v in parts.items()},
            "latency_ms": _ms(latency),
            "deadline_ms": _num(cls.deadline_ms.value) if cls.deadline_ms is not None else "",
            "deadline_met": "" if met is None else str(met).lower(),
            "d_in_bytes": cls.d_in_bytes.value,
            "d_out_bytes": cls.d_out_bytes.value,
            "up_nr_tb_bytes": up.tb_bytes["nr"] if up else "",
            "up_lte_tb_bytes": up.tb_bytes["lte"] if up else "",
            "down_nr_tb_bytes": down.tb_bytes["nr"] if down else "",
            "down_lte_tb_bytes": down.tb_bytes["lte"] if down else "",
            **{k: "" if v is None else _num(v) for k, v in energy.items()},
            "leave_ms": _ms(leave),
            "decision_ms": _ms(
                None if leave is None else leave - task.arrival_ns - t.agent_wait_ns
            ),
            "agent_wait_ms": _ms(t.agent_wait_ns),
        }

    def _undecided_row(self, task: Task) -> dict[str, object]:
        """A task whose decision was not sent before the end of the episode."""
        cls = task.task_class
        deadline_ns = task.deadline_ns
        row: dict[str, object] = dict.fromkeys(TASKS.header, "")
        row.update(
            task_id=task.task_id,
            imsi=task.ue,
            task_class=cls.name,
            status="unfinished",
            arrival_ms=_ms(task.arrival_ns),
            deadline_ms=_num(cls.deadline_ms.value) if cls.deadline_ms is not None else "",
            deadline_met="false" if deadline_ns is not None and deadline_ns < self.end_ns else "",
            d_in_bytes=cls.d_in_bytes.value,
            d_out_bytes=cls.d_out_bytes.value,
        )
        return row

    def _write_state(self, path: Path) -> None:
        with path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(EDGE_STATE.header)
            for s in self._samples:
                st = s.state
                writer.writerow(
                    [
                        s.k,
                        _ms(st.t_ns),
                        "ue" if st.node.startswith(UE_NODE_PREFIX) else "host",
                        st.node,
                        st.slots,
                        st.busy_slots,
                        st.queued,
                        f"{s.utilization:.6f}",
                        f"{s.in_system_mean:.6f}",
                        _num(st.energy_j),
                        "" if st.soc is None else f"{st.soc:.6f}",
                        str(st.available).lower(),
                        f"{s.inference_utilization:.6f}",
                        _num(st.inference_energy_j),
                    ]
                )

    @staticmethod
    def _summary(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
        ok = [r for r in rows if r["status"] == "ok"]
        met = [r["deadline_met"] for r in rows if r["deadline_met"] != ""]
        latencies = [float(str(r["latency_ms"])) for r in ok]
        return {
            "tasks": len(rows),
            "tasks_ok": len(ok),
            "latency_mean_ms": round(sum(latencies) / len(latencies), 6) if latencies else None,
            "deadline_met_share": round(met.count("true") / len(met), 4) if met else None,
            "ue_energy_j": round(
                sum(float(str(r["ue_total_j"])) for r in rows if r["ue_total_j"] != ""), 9
            )
            if rows
            else None,
        }


def task_view(task: Task) -> TaskView:
    """A task as an agent that decides per task sees it."""
    cls = task.task_class
    return TaskView(
        task_id=task.task_id,
        imsi=task.ue,
        task_class=cls.name,
        d_in_bytes=cls.d_in_bytes.value,
        d_out_bytes=cls.d_out_bytes.value,
        deadline_ms=cls.deadline_ms.value if cls.deadline_ms is not None else None,
        arrival_ms=task.arrival_ns / NS_PER_MS,
    )


def _span(a: int | None, b: int | None) -> int | None:
    return b - a if a is not None and b is not None else None


def _parts(
    t: _Trace, upload_end: int | None, start: int | None, stop: int | None, result: int | None
) -> dict[str, int | None]:
    """The parts of a task's latency, in ns, from the instants that happened."""
    parts = {
        "upload_ms": _span(t.send_ns, upload_end),
        "queue_ms": _span(upload_end if t.remote else t.leave_ns, start),
        "exec_ms": _span(start, stop),
        "download_ms": _span(t.return_ns if stop is not None else None, result),
    }
    if not t.remote:
        parts["upload_ms"] = parts["download_ms"] = None
    return parts


def _ms_or_none(ns: int | None) -> float | None:
    return None if ns is None else ns / NS_PER_MS


def _ms(ns: int | None) -> str:
    return "" if ns is None else f"{ns / NS_PER_MS:.6f}"


def _num(value: float) -> str:
    return f"{value:.9g}"


def _transfer_problem(
    row: _TransferRow, trace: _Trace, n_bytes: int, start_ns: int, end_ns: int | None
) -> str | None:
    if row.imsi != trace.task.ue or row.host != trace.node:
        return (
            f"recorded for UE {row.imsi} and host {row.host}, "
            f"not UE {trace.task.ue} and host {trace.node}"
        )
    if row.n_bytes != n_bytes:
        return f"{row.n_bytes} bytes, not {n_bytes}"
    if row.t_start_ns != start_ns:
        return f"started at {row.t_start_ns} ns, not {start_ns} ns"
    if row.t_end_ns != end_ns:
        return f"ended at {row.t_end_ns} ns, but the edge model saw it end at {end_ns} ns"
    if (row.status == "ok") != (row.t_end_ns is not None):
        return f"status {row.status!r} does not match its end"
    return None
