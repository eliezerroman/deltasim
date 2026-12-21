# SPDX-License-Identifier: GPL-2.0-or-later
"""The edge co-simulation: the SimPy edge model in lockstep with ns-3 (F2).

:class:`EdgeCoSim` is two things in one episode: the ns-3 backend's pause
handler (``edge_protocol.PauseHandler``) and the environment's edge model
(``deltasim.env.EdgeModel``), which takes the agents' ``SetPlacement``.

Every task of the episode is drawn before it starts (``draw_tasks``), at
``edge.start_ms`` plus the drawn instants, and ns-3 is asked to pause at each
arrival (``Wake``). At every pause, in this order:

1. the SimPy clock advances to the pause;
2. the events of the pause are handled: when a task's upload ends
   (``UploadEnd``) the task is queued on its host and its result is asked for
   at the instant its execution ends (``Return``); when a result reaches its
   UE (``ResultEnd``) the task is done;
3. the tasks arriving at this instant go where the placement table says:
   onto the UE's own node (``device``), or to a host over TCP (``Send``);
4. ns-3 is asked to pause at the next arrival.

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
from collections.abc import Mapping, Sequence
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
from deltasim.timing import NS_PER_MS, AppliedAction, SentAction
from deltasim.types import EdgeView, NodeView, TaskResult

__all__ = ["EdgeCoSim", "EdgeOutcome", "ue_node"]


def ue_node(imsi: int) -> str:
    """Name of a UE's own node in the edge model: ``ue-3``."""
    return f"{UE_NODE_PREFIX}{imsi}"


@dataclass
class _Trace:
    """What happened to one task, filled in as the episode runs."""

    task: Task
    target: str
    action_id: int | None  # the SetPlacement that chose the target
    node: str  # where it runs: ue-<imsi> or a host
    leave_ns: int  # when it left its UE's queue of decisions: for a remote task, the send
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
        self.placements = PlacementTable()
        self._next = 0  # index in self.tasks of the next arrival
        self._traces: dict[int, _Trace] = {}
        self._grid_pauses = 0
        self._last_grid_ns: int | None = None
        self._last_wake_ns = -1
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

    def place(self, sent: Sequence[SentAction]) -> None:
        """Take the ``SetPlacement`` actions decided at the last grid pause."""
        if self._last_grid_ns is None:
            raise RuntimeError("placements arrive after a grid pause; ns-3 has not paused yet")
        self.placements.add(sent, t_dec_ns=self._last_grid_ns)

    def applied_actions(self) -> dict[int, AppliedAction]:
        """What became of each ``SetPlacement``, by action id (for actions.csv)."""
        return self.placements.applied(self.end_ns)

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
        return EdgeView(t_ms=now / NS_PER_MS, nodes=nodes, finished=finished)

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
        while self._next < len(self.tasks) and self.tasks[self._next].arrival_ns <= now:
            task = self.tasks[self._next]
            self._next += 1
            if task.arrival_ns < now:
                raise EdgeProtocolError(
                    f"task {task.task_id} arrived at {task.arrival_ns} ns, but ns-3 did not "
                    f"pause then (next pause at {now} ns)"
                )
            send = self._arrive(task, now)
            if send is not None:
                requests.append(send)
        if self._next < len(self.tasks):
            t_next = self.tasks[self._next].arrival_ns
            if t_next > self._last_wake_ns:
                requests.append(Wake(t_next))
                self._last_wake_ns = t_next
        if pause.reason == "grid":
            self._grid_pauses += 1
            self._last_grid_ns = now
            self._sample()
            self._grid_view = self.view()
            self._window_from = len(self._finished)
        return requests

    def _arrive(self, task: Task, now: int) -> Send | None:
        target, action_id = self.placements.target(task.ue, task.task_class.name, now)
        if target == DEVICE:
            node = ue_node(task.ue)
            trace = self._traces[task.task_id] = _Trace(task, target, action_id, node, now)
            self._admit(trace, self.sim.submit(trace.node, task))
            return None
        self._traces[task.task_id] = _Trace(task, target, action_id, target, now, send_ns=now)
        return Send(
            task.task_id,
            task.ue,
            target,
            task.task_class.d_in_bytes.value,
            task.task_class.d_out_bytes.value,
            now,
        )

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
            decision_ms=(t.leave_ns - task.arrival_ns) / NS_PER_MS,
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
                _Sample(self._grid_pauses, s, s.mean_utilization(before), in_system)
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
        transfers = self._read_transfers(workdir, problems)
        radio = self._radio(transfers, problems)
        # Ids follow arrivals (draw_tasks), and traces are made at arrival: in id order.
        rows = [self._row(trace, transfers, radio) for trace in self._traces.values()]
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

        upload_end, start, stop, result = (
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
        if not t.refused:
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
                window = (t.result_ns if t.result_ns is not None else end) - task.arrival_ns
                upload = clip(t.send_ns, t.upload_end_ns)
                download = clip(t.return_ns, t.result_ns) if t.return_ns is not None else 0
                wait_s = max(0, min(window, end - task.arrival_ns) - upload - download) / NS_PER_S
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
        }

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
