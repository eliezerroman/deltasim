# SPDX-License-Identifier: GPL-2.0-or-later
"""EdgeCoSim against a scripted ns-3: pauses, requests, tasks.csv and edge_state.csv.

``FakeNs3`` plays ns-3's side of the edge protocol with fixed transfer times:
grid pauses every T, a pause at every requested wake and at the end of every
transfer, and ``edge_transfers.csv`` at the end. Every request the co-simulation
returns is checked by the real ``EdgeLink``, as in a run.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from deltasim import runner
from deltasim.backends.ns3.edge_protocol import (
    PAUSE_FILE,
    RESULT_HEADER_BYTES,
    TASK_HEADER_BYTES,
    TRANSFERS_FILE,
    EdgeLink,
    EdgeProtocolError,
    Event,
    Pause,
    Request,
    ResultEnd,
    Return,
    Send,
    UploadEnd,
    Wake,
)
from deltasim.config import load_experiment
from deltasim.edge.cosim import EdgeCoSim, EdgeOutcome
from deltasim.edge.profiles import BatterySpec
from deltasim.edge.radio import Transfer, radio_energy
from deltasim.edge.resolved import edge_models, edge_setup
from deltasim.edge.sources import Sourced
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.schema import ACTIONS, EDGE_STATE, EDGE_SUMMARY_COLUMNS, SUMMARY, TASKS
from deltasim.timing import Delays, SentAction
from deltasim.types import (
    Action,
    EdgeView,
    Observation,
    PlaceTask,
    SetPlacement,
    StepResult,
    TaskView,
)
from tests.conftest import CONFIGS
from tests.unit.test_edge_config import EDGE, experiment
from tests.unit.test_runner import ScriptedBackend

MS = 1_000_000
T_NS = 100 * MS
END_NS = 2_000 * MS  # sim_time_s: 2 in the test experiment

Decide = Callable[[int, int], Sequence[SetPlacement]]


def make_cosim(tmp_path: Path, **edge: object) -> EdgeCoSim:
    """Tasks of MobileNetV2 every 100 ms from 1000 ms (periodic) at UEs 1 and 2."""
    section = {
        **EDGE,
        "tasks": [
            {
                "task_class": "mobilenetv2-224",
                "arrival": {"kind": "periodic", "rate_hz": 10},
                "ues": [1, 2],
            }
        ],
        **edge,
    }
    resolved = load_experiment(experiment(tmp_path, section), configs_dir=CONFIGS)
    assert resolved.edge is not None
    return EdgeCoSim(resolved.edge, edge_models(resolved.edge), resolved.sim_time_ms)


@dataclass
class _Row:
    task_id: int
    direction: str
    imsi: int
    host: str
    n_bytes: int
    start: int
    end: int | None


@dataclass
class FakeNs3:
    """ns-3's side of the edge protocol, with fixed upload and download times."""

    cosim: EdgeCoSim
    folder: Path
    up_ns: int = 30 * MS
    down_ns: int = 10 * MS
    tb: dict[str, tuple[int, int]] = field(
        default_factory=lambda: {"up": (3, 1), "down": (1, 1)}
    )  # NR and LTE transport-block bytes per byte of the transfer
    pauses: list[Pause] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    rows: list[_Row] = field(default_factory=list)
    views: list[EdgeView] = field(default_factory=list)  # obs.edge at each grid pause

    def run(self, decide: Decide | None = None, seed: int = 1) -> None:
        """One episode; ``decide`` gives the SetPlacement actions of each grid pause."""
        self.cosim.reset(seed)
        action_id = 0
        for k, now in self.drive():
            view = self.cosim.grid_view()
            assert view is not None
            self.views.append(view)
            batch = []
            for a in decide(k, now) if decide else []:
                action_id += 1
                batch.append(SentAction(k, "fp", a, Delays(agent_ms=a.delay_ms), action_id))
            if batch:
                self.cosim.place(batch)

    def drive(self) -> Iterator[tuple[int, int]]:
        """Run the episode; yield (k, t_ns) at each grid pause, once the handler answered."""
        link = EdgeLink(edge_setup(self.cosim.edge))
        grid = set(range(T_NS + 5 * MS, END_NS, T_NS))
        wakes: set[int] = set()
        events: dict[int, list[Event]] = defaultdict(list)
        sent: dict[int, Send] = {}
        now, k = -1, 0
        while True:
            future = [t for t in grid | wakes | set(events) if now < t < END_NS]
            if not future:
                break
            now = min(future)
            happening = events.pop(now, [])
            reason = "grid" if now in grid else ("event" if happening else "wake")
            pause = Pause(len(self.pauses) + 1, now, reason, tuple(happening))  # type: ignore[arg-type]
            self._write_pause(pause)
            assert link.read_pause(self.folder) == pause
            self.pauses.append(pause)
            requests = link.check(self.cosim(pause))  # raises on a request ns-3 would refuse
            self.requests += requests
            for r in requests:
                if isinstance(r, Wake):
                    wakes.add(r.t_ns)
                elif isinstance(r, Send):
                    sent[r.task_id] = r
                    end = self._transfer(r.task_id, "up", r.imsi, r.host, r.d_in, r.t_ns)
                    if end is not None:
                        events[end].append(UploadEnd(r.task_id, r.host, end))
                elif isinstance(r, Return):
                    s = sent[r.task_id]
                    end = self._transfer(r.task_id, "down", s.imsi, s.host, s.d_out, r.t_ns)
                    if end is not None:
                        events[end].append(ResultEnd(r.task_id, end))
            if reason == "grid":
                k += 1
                yield k, now
                # What the runner scheduled at this grid pause, as Ns3Backend.step writes it.
                for r in link.check(self.cosim.pending()):
                    assert isinstance(r, Wake)
                    self.requests.append(r)
                    wakes.add(r.t_ns)
        self._write_transfers()

    def _write_pause(self, pause: Pause) -> None:
        lines = [f"pause,{pause.seq},{pause.t_ns},{pause.reason}"]
        for e in pause.events:
            if isinstance(e, UploadEnd):
                lines.append(f"upload_end,{e.task_id},{e.host},{e.t_ns}")
            else:
                lines.append(f"result_end,{e.task_id},{e.t_ns}")
        (self.folder / PAUSE_FILE).write_text("\n".join(lines) + "\n")

    def _transfer(
        self, task_id: int, direction: str, imsi: int, host: str, body: int, start: int
    ) -> int | None:
        if start >= END_NS:
            return None  # never started: no row, as in ns-3
        header = TASK_HEADER_BYTES if direction == "up" else RESULT_HEADER_BYTES
        end = start + (self.up_ns if direction == "up" else self.down_ns)
        end_or_none = end if end < END_NS else None
        self.rows.append(_Row(task_id, direction, imsi, host, header + body, start, end_or_none))
        return end_or_none

    def _write_transfers(self) -> None:
        with (self.folder / TRANSFERS_FILE).open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(
                [
                    "task_id",
                    "direction",
                    "imsi",
                    "host",
                    "bytes",
                    "t_start_ns",
                    "t_end_ns",
                    "nr_tb_bytes",
                    "lte_tb_bytes",
                    "status",
                ]
            )
            for r in self.rows:
                nr, lte = self.tb[r.direction]
                w.writerow(
                    [
                        r.task_id,
                        r.direction,
                        r.imsi,
                        r.host,
                        r.n_bytes,
                        r.start,
                        "" if r.end is None else r.end,
                        nr * r.n_bytes,
                        lte * r.n_bytes,
                        "ok" if r.end is not None else "unfinished",
                    ]
                )


def every_ue_to(target: str, delay_ms: float = 0.0, at_k: int = 1) -> Decide:
    def decide(k: int, t_ns: int) -> list[SetPlacement]:
        return [SetPlacement(i, target, delay_ms=delay_ms) for i in (1, 2)] if k == at_k else []

    return decide


def finish(cosim: EdgeCoSim, folder: Path) -> tuple[EdgeOutcome, list[dict[str, str]]]:
    out = cosim.finish(folder, folder)
    with (folder / TASKS.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert rows == [] or list(rows[0]) == TASKS.header
    return out, rows


def state_rows(folder: Path) -> list[dict[str, str]]:
    with (folder / EDGE_STATE.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == EDGE_STATE.header
    return rows


def f(row: dict[str, str], column: str) -> float:
    return float(row[column])


# -- where tasks run ----------------------------------------------------------------


def test_without_actions_every_task_runs_on_its_ue(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run()
    assert not [r for r in ns3.requests if isinstance(r, Send | Return)]
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    assert len(rows) == 20  # 10 per UE, at 1000, 1100, ..., 1900 ms
    cost = cosim.sim.nodes["ue-1"].cost(cosim.models.task_classes["mobilenetv2-224"])
    for r in rows:
        assert (r["target"], r["action_id"], r["status"]) == ("device", "", "ok")
        assert r["upload_ms"] == r["download_ms"] == r["result_ms"] == ""
        assert f(r, "queue_ms") + f(r, "exec_ms") == pytest.approx(f(r, "latency_ms"))
        assert f(r, "exec_ms") == pytest.approx(cost.exec_ns / MS)
        assert f(r, "ue_compute_j") == pytest.approx(cost.total_energy_j)
        assert f(r, "ue_total_j") == pytest.approx(cost.total_energy_j)
        assert r["host_incremental_j"] == r["ue_wait_j"] == ""
    assert outcome.summary["tasks"] == outcome.summary["tasks_ok"] == 20


def test_offloaded_tasks_go_to_the_host_and_back(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(every_ue_to("mec"))
    task = cosim.models.task_classes["mobilenetv2-224"]
    first = next(r for r in ns3.requests if isinstance(r, Send))
    assert first == Send(0, 1, "mec", task.d_in_bytes.value, task.d_out_bytes.value, 1_000 * MS)
    returns = [r for r in ns3.requests if isinstance(r, Return)]
    assert len(returns) == 20
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    host_cost = cosim.sim.nodes["mec"].cost(task)
    idle_ue = cosim.models.ue_profile.idle_power_w.value
    for r in rows:
        assert (r["target"], r["status"]) == ("mec", "ok")
        assert r["action_id"] in ("1", "2")  # the SetPlacement of its UE
        parts = [f(r, c) for c in ("upload_ms", "queue_ms", "exec_ms", "download_ms")]
        assert all(p >= 0 for p in parts)
        assert sum(parts) == pytest.approx(f(r, "latency_ms"))
        assert (parts[0], parts[3]) == (30.0, 10.0)  # the fake's transfer times
        assert parts[2] == pytest.approx(host_cost.exec_ns / MS)
        assert f(r, "host_incremental_j") == pytest.approx(host_cost.incremental_energy_j)
        wait_s = (parts[1] + parts[2]) / 1000
        assert f(r, "ue_wait_j") == pytest.approx(idle_ue * wait_s)
        assert r["ue_compute_j"] == ""
        ue = [f(r, c) for c in TASKS.header if c.startswith("ue_") and c != "ue_total_j" and r[c]]
        assert f(r, "ue_total_j") == pytest.approx(sum(ue))
        assert int(r["up_nr_tb_bytes"]) == 3 * (TASK_HEADER_BYTES + task.d_in_bytes.value)


def test_with_an_initial_target_tasks_go_there_before_any_action(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path, initial_target="mec")
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(every_ue_to("device", at_k=15))  # applied at 1500 ms
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    before = [r for r in rows if f(r, "arrival_ms") <= 1500]
    after = [r for r in rows if f(r, "arrival_ms") > 1500]
    assert before and after
    assert {(r["target"], r["action_id"]) for r in before} == {("mec", "")}
    assert {r["target"] for r in after} == {"device"}
    assert cosim.view().initial_target == "mec"


def test_each_arrival_gets_one_wake_and_its_own_pause(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(every_ue_to("cloud"))
    wakes = [r.t_ns for r in ns3.requests if isinstance(r, Wake)]
    arrivals = sorted({t.arrival_ns for t in cosim.tasks})
    assert wakes == arrivals  # once each, in order
    paused_at = {p.t_ns for p in ns3.pauses}
    assert set(arrivals) <= paused_at
    assert [p.reason for p in ns3.pauses].count("grid") == 19  # 105, 205, ..., 1905 ms


def test_an_action_holds_for_arrivals_strictly_after_it_is_applied(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    # Decided at the grid pause of 905 ms; applied at 1000 ms, when tasks 0 and 1 arrive.
    ns3.run(every_ue_to("mec", delay_ms=95, at_k=9))
    _, rows = finish(cosim, tmp_path)
    assert [(r["task_id"], r["target"]) for r in rows[:4]] == [
        ("0", "device"),
        ("1", "device"),
        ("2", "mec"),
        ("3", "mec"),
    ]
    applied = cosim.applied_actions()
    assert [(a.t_dec_ns, a.t_apply_ns, a.status) for a in applied.values()] == [
        (905 * MS, 1_000 * MS, "applied")
    ] * 2


# -- the end of the episode, the battery and the radios --------------------------------


def test_tasks_running_at_the_end_are_unfinished(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path, up_ns=150 * MS)  # the tasks of 1900 ms are still uploading
    ns3.run(every_ue_to("mec"))
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    last = [r for r in rows if r["arrival_ms"] == "1900.000000"]
    assert [r["status"] for r in last] == ["unfinished"] * 2
    for r in last:
        assert r["upload_end_ms"] == r["latency_ms"] == r["result_ms"] == ""
        assert f(r, "ue_radio_transfer_j") > 0  # the part of the upload before the end
        assert f(r, "ue_wait_j") == 0  # still uploading: not waiting yet
    assert outcome.summary["tasks_ok"] == 18  # those of 1800 ms are back by 2000 ms
    with (tmp_path / TRANSFERS_FILE).open() as fh:
        assert sum(r["status"] == "unfinished" for r in csv.DictReader(fh)) == 2


def flat_battery_cosim(tmp_path: Path) -> EdgeCoSim:
    """The UEs' battery is empty at 800 ms; MobileNetV2 gets a 50 ms deadline."""
    cosim = make_cosim(tmp_path)
    ue = cosim.models.ue_profile
    # Idle power alone takes it from 100 % to 99 % in 0.8 s, before the first task.
    capacity_wh = ue.idle_power_w.value * 0.8 / 3600 / 0.01
    battery = BatterySpec.model_validate(
        {
            "capacity_wh": {"value": capacity_wh, "source": {"hypothesis": "test"}},
            "initial_soc": {"value": 1.0, "source": {"hypothesis": "test"}},
            "min_soc": {"value": 0.99, "source": {"hypothesis": "test"}},
        }
    )
    deadline = Sourced[float].model_validate({"value": 50, "source": {"hypothesis": "test"}})
    task_class = cosim.models.task_classes["mobilenetv2-224"]
    models = cosim.models.__class__(
        ue_profile=ue.model_copy(update={"battery": battery}),
        radio=cosim.models.radio,
        hosts=cosim.models.hosts,
        task_classes={task_class.name: task_class.model_copy(update={"deadline_ms": deadline})},
        profiles=cosim.models.profiles,
    )
    return EdgeCoSim(cosim.edge, models, 2_000)


def test_a_flat_battery_refuses_local_tasks(tmp_path: Path) -> None:
    cosim = flat_battery_cosim(tmp_path)
    FakeNs3(cosim, tmp_path).run()
    outcome, rows = finish(cosim, tmp_path)
    assert {r["status"] for r in rows} == {"refused"}
    assert {r["deadline_met"] for r in rows} == {"false"}
    assert {r["ue_total_j"] for r in rows} == {""}
    assert outcome.summary["deadline_met_share"] == 0.0
    ue_rows = [r for r in state_rows(tmp_path) if r["node"] == "ue-1"]
    assert ue_rows[0]["available"] == "true" and ue_rows[-1]["available"] == "false"
    assert f(ue_rows[-1], "soc") <= 0.99


def test_refused_tasks_are_finished_when_refused(tmp_path: Path) -> None:
    cosim = flat_battery_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run()
    finished = [r for v in ns3.views for r in v.finished]
    arrivals = {t.task_id: t.arrival_ns for t in cosim.tasks}
    assert finished and {r.status for r in finished} == {"refused"}
    for r in finished:
        assert r.t_ms == arrivals[r.task_id] / MS
        assert (r.latency_ms, r.queue_ms, r.exec_ms, r.deadline_met) == (None, None, None, False)
    assert ns3.views[-1].ue(1).available is False


def test_bytes_are_split_between_the_radios_as_the_tb_bytes_were(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path, tb={"up": (3, 1), "down": (0, 5)})
    ns3.run(every_ue_to("mec"))
    _, rows = finish(cosim, tmp_path)
    task = cosim.models.task_classes["mobilenetv2-224"]
    up, down = TASK_HEADER_BYTES + task.d_in_bytes.value, RESULT_HEADER_BYTES + 4000
    # Every transfer of UE 1, split 3:1 up and all-LTE down, through the radio model.
    transfers = []
    for r in ns3.rows:
        if r.imsi != 1:
            continue
        assert r.end is not None
        if r.direction == "up":
            nr = round(up * 3 / 4)
            transfers += [Transfer(1, "nr", "up", r.start, r.end, nr)]
            transfers += [Transfer(1, "lte", "up", r.start, r.end, up - nr)]
        else:
            transfers += [Transfer(1, "lte", "down", r.start, r.end, down)]
    expected = radio_energy(transfers, cosim.models.radio, until_ns=END_NS)
    total = sum(e.total_j for e in expected.per_transfer)
    ue1 = [r for r in rows if r["imsi"] == "1"]
    radio_cols = ("ue_radio_transfer_j", "ue_radio_promotion_j", "ue_radio_tail_j")
    assert sum(f(r, c) for r in ue1 for c in radio_cols) == pytest.approx(total)
    assert all(f(r, "ue_radio_promotion_j") >= 0 for r in ue1)


# -- integrity ------------------------------------------------------------------------


def test_ns3_records_that_disagree_are_problems(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path, tb={"up": (0, 0), "down": (1, 1)})
    ns3.run(every_ue_to("mec"))
    path = tmp_path / TRANSFERS_FILE
    lines = path.read_text().splitlines()
    # Drop the download of task 0; move the end of the upload of task 1.
    lines = [x for x in lines if not x.startswith("0,down,")]
    i = next(i for i, x in enumerate(lines) if x.startswith("1,up,"))
    fields = lines[i].split(",")
    fields[6] = str(int(fields[6]) + 1)
    lines[i] = ",".join(fields)
    path.write_text("\n".join(lines) + "\n")
    outcome, _ = finish(cosim, tmp_path)
    assert any("task 1 up: ended at" in p for p in outcome.problems)
    assert any(p == "task 0: ns-3 recorded no down transfer" for p in outcome.problems)
    assert any("ended with no transport-block bytes" in p for p in outcome.problems)


def test_a_missed_wake_and_an_early_placement_are_errors(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    with pytest.raises(RuntimeError, match="after a grid pause"):
        cosim.place([])
    cosim(Pause(1, 105 * MS, "grid"))
    with pytest.raises(EdgeProtocolError, match="ns-3 did not pause then"):
        cosim(Pause(2, 1_005 * MS, "grid"))  # the arrival at 1000 ms was skipped


# -- edge_state.csv, Little's law, determinism ------------------------------------------


def test_edge_state_has_every_node_at_every_grid_pause(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    FakeNs3(cosim, tmp_path).run(every_ue_to("mec"))
    finish(cosim, tmp_path)
    rows = state_rows(tmp_path)
    assert {(r["node_kind"], r["node"]) for r in rows} == {
        ("ue", "ue-1"),
        ("ue", "ue-2"),
        ("host", "mec"),
        ("host", "cloud"),
    }
    assert [r["k"] for r in rows[:4]] == ["1"] * 4 and rows[0]["t_ms"] == "105.000000"
    assert len(rows) == 4 * 19
    assert {r["busy_slots"] for r in rows if r["node"] == "cloud"} == {"0"}
    assert all(0 <= f(r, "utilization") <= 1 for r in rows)


@pytest.mark.parametrize("target", ["device", "mec"])
def test_in_system_mean_agrees_with_tasks_by_littles_law(tmp_path: Path, target: str) -> None:
    cosim = make_cosim(tmp_path)
    FakeNs3(cosim, tmp_path).run(every_ue_to(target))
    _, tasks = finish(cosim, tmp_path)
    node = "ue-1" if target == "device" else "mec"
    rows = [r for r in state_rows(tmp_path) if r["node"] == node]
    t_last = f(rows[-1], "t_ms")
    # ∫ (tasks on the node) dt up to the last row, from edge_state.csv ...
    area, before = 0.0, 0.0
    for r in rows:
        area += f(r, "in_system_mean") * (f(r, "t_ms") - before)
        before = f(r, "t_ms")
    # ... equals the time each task spent on the node up to then, from tasks.csv.
    spent = 0.0
    for t in tasks:
        if target == "device" and t["imsi"] != "1":
            continue
        arrived = f(t, "arrival_ms") if target == "device" else f(t, "upload_end_ms")
        spent += max(0.0, min(f(t, "end_ms"), t_last) - min(arrived, t_last))
    assert area == pytest.approx(spent)
    assert area > 0


# -- the edge as agents see it (obs.edge) -----------------------------------------------


def ue_1_to_mec(k: int, t_ns: int) -> list[SetPlacement]:
    return [SetPlacement(1, "mec")] if k == 1 else []  # UE 2 keeps running its own tasks


def test_obs_edge_is_edge_state_at_the_same_pause(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(ue_1_to_mec)
    finish(cosim, tmp_path)
    by_k: dict[int, list[dict[str, str]]] = defaultdict(list)
    for r in state_rows(tmp_path):
        by_k[int(r["k"])].append(r)
    assert len(ns3.views) == len(by_k) == 19
    task_class = cosim.models.task_classes["mobilenetv2-224"]
    for k, view in enumerate(ns3.views, start=1):
        assert sorted(view.nodes) == sorted(r["node"] for r in by_k[k])
        assert sorted(view.hosts) == ["cloud", "mec"]
        for r in by_k[k]:
            node = view.nodes[r["node"]]
            assert view.t_ms == f(r, "t_ms")
            assert (node.kind, node.slots, node.busy_slots, node.queued) == (
                r["node_kind"],
                int(r["slots"]),
                int(r["busy_slots"]),
                int(r["queued"]),
            )
            assert node.soc is None and r["soc"] == ""
            assert str(node.available).lower() == r["available"]
            cost = cosim.sim.nodes[r["node"]].cost(task_class)
            assert node.exec_ms == {"mobilenetv2-224": cost.exec_ns / MS}
            assert node.backlog_ms >= 0
    assert ns3.views[0].ue(2) is ns3.views[0].nodes["ue-2"]


def test_obs_edge_lists_each_finished_task_once_as_tasks_csv_has_it(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run(ue_1_to_mec)
    _, rows = finish(cosim, tmp_path)
    by_id = {int(r["task_id"]): r for r in rows}
    last_grid_ms = ns3.views[-1].t_ms
    seen: list[int] = []
    before = 0.0
    for view in ns3.views:
        assert [r.t_ms for r in view.finished] == sorted(r.t_ms for r in view.finished)
        for r in view.finished:
            assert before < r.t_ms <= view.t_ms  # since the previous grid pause
            row = by_id[r.task_id]
            done = "result_ms" if r.target != "device" else "end_ms"
            assert (r.imsi, r.task_class, r.target, r.status) == (
                int(row["imsi"]),
                row["task_class"],
                row["target"],
                row["status"],
            )
            assert r.t_ms == pytest.approx(f(row, done))
            assert r.latency_ms == pytest.approx(f(row, "latency_ms"))
            assert r.decision_ms == 0.0
            for part in ("upload_ms", "queue_ms", "exec_ms", "download_ms"):
                got = getattr(r, part)
                assert (got is None) == (row[part] == "")
                assert got is None or got == pytest.approx(f(row, part))
            seen.append(r.task_id)
        before = view.t_ms
    done_by_then = [
        int(r["task_id"])
        for r in rows
        if r["status"] == "ok"
        and f(r, "result_ms" if r["target"] != "device" else "end_ms") <= last_grid_ms
    ]
    assert sorted(seen) == sorted(done_by_then)
    assert len(seen) == len(set(seen)) > 0
    assert {by_id[i]["target"] for i in seen} == {"device", "mec"}


def test_the_environment_hands_the_agents_obs_edge(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    env = EdgeAgenticEnv(EdgeScriptedBackend(cosim), edge=cosim)
    first = env.reset(1, tmp_path / "ns3")
    assert first.edge is cosim.grid_view() and first.edge is not None
    assert first.edge.t_ms == 105.0
    result = env.step([])
    assert result.observation.edge is cosim.grid_view()
    assert result.observation.edge is not None and result.observation.edge.t_ms == 205.0


def test_the_same_seed_gives_the_same_files(tmp_path: Path) -> None:
    def run(folder: Path, seed: int) -> tuple[str, str]:
        folder.mkdir()
        cosim = make_cosim(
            folder,
            tasks=[{"task_class": "mobilenetv2-224", "arrival": {"kind": "poisson", "rate_hz": 5}}],
        )
        FakeNs3(cosim, folder).run(every_ue_to("mec"), seed=seed)
        cosim.finish(folder, folder)
        return (folder / TASKS.file).read_text(), (folder / EDGE_STATE.file).read_text()

    assert run(tmp_path / "a", 1) == run(tmp_path / "b", 1)
    assert run(tmp_path / "c", 2)[0] != run(tmp_path / "a2", 1)[0]


def test_targets_and_task_classes(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    assert cosim.targets == {"device", "mec", "cloud"}
    assert cosim.task_classes == {"mobilenetv2-224"}


# -- through the runner ------------------------------------------------------------------


class EdgeScriptedBackend(ScriptedBackend):
    """The runner tests' scripted backend, with FakeNs3 playing ns-3's edge side."""

    def __init__(self, cosim: EdgeCoSim) -> None:
        super().__init__(steps=10_000)  # the episode ends with FakeNs3's last pause
        self.cosim = cosim

    def start(self, seed: int, workdir: Path) -> Observation:
        obs = super().start(seed, workdir)
        self.grid = FakeNs3(self.cosim, workdir).drive()
        next(self.grid)  # the first grid pause
        return obs

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        self.k += 1
        try:
            next(self.grid)
        except StopIteration:
            return StepResult(self._obs(), done=True)
        return StepResult(self._obs(), done=False)


def test_the_runner_runs_an_experiment_with_the_edge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: EdgeScriptedBackend(pause_handler),
    )
    section = {
        **EDGE,
        "tasks": [
            {
                "task_class": "mobilenetv2-224",
                "arrival": {"kind": "periodic", "rate_hz": 10},
                "ues": [1, 2],
            }
        ],
    }
    path = experiment(tmp_path, section, agents=[{"ref": "fixed-placement"}])
    resolved = load_experiment(path, ["agents.0.params.target=mec"], configs_dir=CONFIGS)
    run_dir = runner.run_experiment(resolved, output_root=tmp_path / "runs")
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert row["status"] == "ok"
    assert (row["tasks"], row["tasks_ok"]) == ("20", "20")
    assert float(row["latency_mean_ms"]) > 40  # 30 ms up and 10 ms down, plus the host
    assert row["deadline_met_share"] == ""  # MobileNetV2 has no deadline
    assert float(row["ue_energy_j"]) > 0
    episode = run_dir / "seed-0001"
    with (episode / ACTIONS.file).open() as fh:
        actions = list(csv.DictReader(fh))
    # fixed-placement sets the 6 UEs of the KPM fixture at the first step (105 ms).
    assert [(a["type"], a["target"], a["status"]) for a in actions] == [
        ("SetPlacement", "mec", "applied")
    ] * 6
    assert {a["t_dec_ms"] for a in actions} == {"105.000000"}
    with (episode / TASKS.file).open() as fh:
        assert {t["target"] for t in csv.DictReader(fh)} == {"mec"}
    assert (episode / EDGE_STATE.file).is_file()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["edge"]["hosts"] == {"mec": "xeon-e5645", "cloud": "xeon-e5645"}
    assert len(manifest["edge"]["fingerprints"]["mobilenetv2-224"]) == 64


def test_with_the_edge_off_there_are_no_edge_files(
    tmp_path: Path, f0_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_experiment(f0_config, ["seeds=[1]"])
    assert runner.make_edge(resolved) is None
    monkeypatch.setattr(
        runner, "make_backend", lambda resolved, ns3_path, pause_handler=None: ScriptedBackend()
    )
    run_dir = runner.run_experiment(resolved, output_root=tmp_path)
    assert not (run_dir / "seed-0001" / TASKS.file).exists()
    assert not (run_dir / "seed-0001" / EDGE_STATE.file).exists()
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert [row[c] for c in EDGE_SUMMARY_COLUMNS] == [""] * 5
    assert json.loads((run_dir / "manifest.json").read_text())["edge"] is None


# -- what runs at a scheduled instant (F3) -----------------------------------------------


def test_scheduled_callbacks_run_at_their_pause(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)
    ran: list[tuple[str, int]] = []

    def at(name: str) -> Callable[[], list[Request]]:
        def fn() -> list[Request]:
            ran.append((name, cosim.now_ns))
            if name == "first":  # scheduling from inside the handler works too
                assert cosim.schedule(cosim.now_ns + 7 * MS, at("nested"))
            return []

        return fn

    def decide(k: int, now: int) -> list[SetPlacement]:
        if k == 3:
            assert cosim.last_grid_ns == now == 305 * MS
            assert cosim.schedule(now + 42 * MS, at("first"))
            assert cosim.schedule(now + 42 * MS, at("second"))  # same instant: in order
            assert not cosim.schedule(END_NS, at("never"))  # at the end: not scheduled
        return []

    ns3.run(decide)
    assert ran == [("first", 347 * MS), ("second", 347 * MS), ("nested", 354 * MS)]
    wake_pauses = [p.t_ns for p in ns3.pauses if p.reason == "wake"]
    assert 347 * MS in wake_pauses and 354 * MS in wake_pauses
    assert [r for r in ns3.requests if isinstance(r, Wake)].count(Wake(347 * MS)) == 1


def test_a_callback_ns3_never_paused_for_is_an_error(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    cosim.reset(1)
    cosim(Pause(1, 105 * MS, "grid", ()))
    cosim.schedule(150 * MS, lambda: [])
    cosim.pending()  # ns-3 is told, but pauses later than asked
    with pytest.raises(EdgeProtocolError, match="scheduled at 150000000 ns, but ns-3 did not"):
        cosim(Pause(2, 205 * MS, "grid", ()))
    with pytest.raises(ValueError, match="before now"):
        cosim.schedule(100 * MS, lambda: [])


def test_inference_jobs_show_in_edge_state(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    ns3 = FakeNs3(cosim, tmp_path)

    def decide(k: int, now: int) -> list[SetPlacement]:
        if k <= 4:  # 50 ms of inference on mec at each of the first four grid pauses
            admission = cosim.submit_inference("mec", k, 50 * MS, power_w=10.0)
            assert (admission.start_ns, admission.end_ns) == (now, now + 50 * MS)
        return every_ue_to("mec")(k, now)

    ns3.run(decide)
    finish(cosim, tmp_path)
    mec = [r for r in state_rows(tmp_path) if r["node"] == "mec"]
    assert [float(r["inference_utilization"]) for r in mec[1:6]] == pytest.approx(
        [50 / (2 * 100)] * 4 + [0.0]
    )
    assert float(mec[-1]["inference_energy_j"]) == pytest.approx(4 * 10.0 * 0.050)
    ue = [r for r in state_rows(tmp_path) if r["node"] == "ue-1"]
    assert {r["inference_utilization"] for r in ue} == {"0.000000"}
    with pytest.raises(ValueError, match="no node 'edge'"):
        cosim.submit_inference("edge", 9, MS, 1.0)


def test_a_per_task_decision_can_be_sent_after_the_arrival(tmp_path: Path) -> None:
    """The decider answers None and sends the PlaceTask 20 ms later, from a callback."""
    cosim = make_cosim(tmp_path)
    ids = iter(range(1, 100))

    def decide(task: TaskView, view: EdgeView) -> None:
        arrival = round(task.arrival_ms * MS)

        def later() -> Sequence[Request]:
            action = PlaceTask(task.task_id, "mec", delay_ms=25)
            sent = SentAction(0, "per-task", action, Delays(agent_ms=25), next(ids))
            return cosim.decided(task.task_id, sent)

        assert cosim.schedule(arrival + 20 * MS, later)

    cosim.decide_per_task(decide)
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run()
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    arrivals = {t.task_id: t.arrival_ns for t in cosim.tasks}
    sends = {r.task_id: r.t_ns for r in ns3.requests if isinstance(r, Send)}
    assert sends == {i: t + 25 * MS for i, t in arrivals.items() if t + 20 * MS < END_NS}
    assert [int(r["task_id"]) for r in rows] == sorted(arrivals)  # in id order
    assert {r["decision_ms"] for r in rows if r["status"] == "ok"} == {"25.000000"}
    with pytest.raises(ValueError, match="task 0 is not waiting for its decision"):
        cosim.decided(0, SentAction(0, "x", PlaceTask(0, "mec"), Delays(), 99))


def test_a_task_still_undecided_at_the_end_is_unfinished(tmp_path: Path) -> None:
    cosim = make_cosim(tmp_path)
    cosim.decide_per_task(lambda task, view: None)  # never sent
    ns3 = FakeNs3(cosim, tmp_path)
    ns3.run()
    outcome, rows = finish(cosim, tmp_path)
    assert outcome.problems == []
    assert len(rows) == 20
    for r in rows:
        assert (r["status"], r["target"], r["action_id"], r["leave_ms"]) == (
            "unfinished",
            "",
            "",
            "",
        )
        assert r["d_in_bytes"] != "" and r["arrival_ms"] != ""
