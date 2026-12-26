# SPDX-License-Identifier: GPL-2.0-or-later
"""SimPy nodes: FIFO with c slots, the shared clock, energy and battery."""

from __future__ import annotations

import statistics

import pytest

from deltasim.edge.arrivals import Poisson, draw_tasks
from deltasim.edge.battery import Battery
from deltasim.edge.node import Admission, EdgeSim
from deltasim.edge.profiles import TheoreticalProfile
from deltasim.edge.tasks import Task
from tests.unit.edge_helpers import measured, task_class, theoretical_data, v

S = 1_000_000_000
MS = 1_000_000


def _run(sim: EdgeSim, node: str, tasks: list[Task]) -> list[Admission]:
    """Submit every task at its arrival instant, then run to the end."""
    admissions = []
    for task in tasks:
        sim.advance(task.arrival_ns)
        admissions.append(sim.submit(node, task))
    sim.advance(10**15)
    return admissions


def _poisson_tasks(rate_hz: float, seconds: int, seed: int = 1) -> list[Task]:
    spec = Poisson(kind="poisson", rate_hz=rate_hz)
    return draw_tasks([(1, task_class(), spec)], episode_seed=seed, until_ns=seconds * S)


@pytest.mark.parametrize("slots", [1, 3])
def test_the_end_known_at_arrival_is_the_end_simpy_gives(slots: int) -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=slots, exec_ms=23.7, energy_j=0.164, idle_w=1.391))
    tasks = _poisson_tasks(rate_hz=30 * slots, seconds=60)
    admissions = _run(sim, "n", tasks)
    records = {r.task_id: r for r in sim.pop_completed()}
    assert len(records) == len(tasks) > 1000
    assert any(r.queue_ns > 0 for r in records.values())
    for a in admissions:
        r = records[a.task_id]
        assert (a.start_ns, a.end_ns) == (r.start_ns, r.end_ns)
        assert r.end_ns - r.start_ns == 23_700_000


@pytest.mark.parametrize("slots", [1, 3])
def test_wait_is_the_queueing_delay_of_a_task_submitted_now(slots: int) -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=slots, exec_ms=23.7, energy_j=0.164, idle_w=1.391))
    waits = []
    for task in _poisson_tasks(rate_hz=35 * slots, seconds=20):
        sim.advance(task.arrival_ns)
        wait = sim.nodes["n"].wait_ns()
        admission = sim.submit("n", task)
        assert admission.start_ns is not None
        assert admission.start_ns - admission.arrival_ns == wait
        waits.append(wait)
    assert min(waits) == 0 and max(waits) > 0


def test_fifo_with_two_slots_by_hand() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=2, exec_ms=10, energy_j=0.05))
    job = task_class()
    got = []
    for i, t_ms in enumerate([0, 0, 0, 5, 12]):
        sim.advance(t_ms * MS)
        a = sim.submit("n", Task(i, 1, job, t_ms * MS))
        got.append((a.start_ns // MS, a.end_ns // MS))
    assert got == [(0, 10), (0, 10), (10, 20), (10, 20), (20, 30)]
    state = sim.state()["n"]
    assert (state.busy_slots, state.queued) == (2, 1)  # at 12 ms: tasks 2 and 3 run, 4 waits


def test_littles_law() -> None:
    """∫N dt equals the sum of the times in the node (little1961proof), so L = λW."""
    sim = EdgeSim()
    sim.add_node("n", measured(slots=2, exec_ms=23.7, energy_j=0.164, idle_w=1.391))
    tasks = _poisson_tasks(rate_hz=60, seconds=120)
    _run(sim, "n", tasks)
    records = sim.pop_completed()
    state = sim.state()["n"]
    horizon = state.t_ns
    mean_in_node = state.in_system_ns / horizon  # L
    rate = len(records) / horizon  # λ, per ns
    mean_time = statistics.fmean(r.end_ns - r.arrival_ns for r in records)  # W
    assert state.in_system_ns == sum(r.end_ns - r.arrival_ns for r in records)
    assert mean_in_node == pytest.approx(rate * mean_time, rel=1e-12)


def test_mean_wait_matches_m_d_1() -> None:
    """M/D/1: Wq = rho·s / (2(1 − rho)) (kleinrock1975queueing)."""
    service_s = 0.0237
    rate = 0.5 / service_s  # load rho = 0.5
    sim = EdgeSim()
    sim.add_node("n", measured(slots=1, exec_ms=23.7, energy_j=0.164, idle_w=1.391))
    _run(sim, "n", _poisson_tasks(rate_hz=rate, seconds=1500))
    waits = [r.queue_ns / S for r in sim.pop_completed()]
    assert statistics.fmean(waits) == pytest.approx(0.5 * service_s / (2 * 0.5), rel=0.05)


def test_node_energy_is_idle_plus_incremental() -> None:
    profile = measured(slots=2, exec_ms=23.7, energy_j=0.164, idle_w=1.391)
    sim = EdgeSim()
    sim.add_node("n", profile)
    _run(sim, "n", _poisson_tasks(rate_hz=50, seconds=30))
    records = sim.pop_completed()
    sim.advance(sim.now_ns + 2 * S)  # idle for 2 s after the last task
    state = sim.state()["n"]
    expected = 1.391 * state.t_ns / S + sum(r.incremental_energy_j for r in records)
    assert state.energy_j == pytest.approx(expected, rel=1e-9)
    total_busy = sum(r.end_ns - r.start_ns for r in records)
    assert state.busy_slot_ns == total_busy


def test_utilization_between_two_states() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=2, exec_ms=10, energy_j=0.05))
    before = sim.state()["n"]
    sim.submit("n", Task(0, 1, task_class(), 0))
    sim.advance(5 * MS)
    assert sim.state()["n"].utilization == 0.5
    sim.advance(20 * MS)
    after = sim.state()["n"]
    assert after.mean_utilization(before) == pytest.approx(10 / (2 * 20))
    assert after.utilization == 0


def test_advance_runs_events_at_the_instant_and_never_goes_back() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(exec_ms=10, energy_j=0.05))
    sim.submit("n", Task(0, 1, task_class(), 0))
    sim.advance(0)
    assert sim.next_event_ns() == 10 * MS
    sim.advance(10 * MS)  # the task ends exactly here
    assert [r.task_id for r in sim.pop_completed()] == [0]
    assert sim.next_event_ns() is None
    with pytest.raises(ValueError, match="cannot go back"):
        sim.advance(5 * MS)
    with pytest.raises(ValueError, match="already exists"):
        sim.add_node("n", measured())


def test_battery_soc_and_unavailable_device() -> None:
    data = theoretical_data(cores=1, slots=1, freq_hz=1e9, idle_w=3.6, max_w=7.2)
    data["battery"] = {"capacity_wh": v(0.01), "initial_soc": v(1.0), "min_soc": v(0.5)}
    profile = TheoreticalProfile.model_validate(data)  # 36 J; idle drains 10 % per second
    sim = EdgeSim()
    sim.add_node("n", profile)
    sim.advance(2 * S)
    state = sim.state()["n"]
    assert state.soc == pytest.approx(0.8)
    assert state.available
    sim.submit("n", Task(0, 1, task_class(work=1e9), 2 * S))  # 1 s at 7.2 W: 7.2 J
    sim.advance(3 * S)
    assert sim.state()["n"].soc == pytest.approx(0.6)
    sim.advance(4 * S + S // 2)
    refused = sim.submit("n", Task(1, 1, task_class(), 4 * S + S // 2))
    assert (refused.accepted, refused.reason) == (False, "battery")
    assert not sim.state()["n"].available


def test_battery_is_linear() -> None:
    battery = Battery(capacity_j=100, initial_soc=0.9, min_soc=0.1)
    assert battery.soc(0) == 0.9
    assert battery.soc(40) == pytest.approx(0.5)
    assert battery.available(79) and not battery.available(80)
    assert battery.soc(1000) == 0.0


def test_a_node_without_battery_is_always_available() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured())
    state = sim.state()["n"]
    assert (state.soc, state.available) == (None, True)


# ---------------------------------------------------------------- inference jobs (F3)


def test_jobs_and_tasks_share_one_fifo_queue() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=1, exec_ms=10, energy_j=0.05, idle_w=1.0))
    job = sim.submit_job("n", 7, 30 * MS, power_w=4.0)
    task = sim.submit("n", Task(0, 1, task_class(), 0))
    sim.advance(5 * MS)
    second = sim.submit_job("n", 8, 2 * MS, power_w=4.0)
    assert (job.start_ns, job.end_ns) == (0, 30 * MS)
    assert (task.start_ns, task.end_ns) == (30 * MS, 40 * MS)  # behind the job
    assert (second.start_ns, second.end_ns) == (40 * MS, 42 * MS)
    assert job.cost is None and job.task_id == 7
    sim.advance(100 * MS)
    jobs = {r.job_id: r for r in sim.nodes["n"].inferences}
    assert [(r.start_ns, r.end_ns) for r in jobs.values()] == [(0, 30 * MS), (40 * MS, 42 * MS)]
    assert [r.task_id for r in sim.pop_completed()] == [0]  # jobs are not tasks
    assert jobs[7].incremental_energy_j == pytest.approx(4.0 * 0.030)


def test_the_end_known_at_submission_is_the_end_simpy_gives_with_jobs() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=2, exec_ms=23.7, energy_j=0.164, idle_w=1.391))
    predicted = {}
    for i, task in enumerate(_poisson_tasks(rate_hz=60, seconds=20)):
        sim.advance(task.arrival_ns)
        if i % 3 == 0:
            a = sim.submit_job("n", i, (5 + i % 7) * MS, power_w=2.0)
            predicted[("job", i)] = (a.start_ns, a.end_ns)
        a = sim.submit("n", task)
        predicted[("task", task.task_id)] = (a.start_ns, a.end_ns)
    sim.advance(10**15)
    ran = {("task", r.task_id): (r.start_ns, r.end_ns) for r in sim.pop_completed()}
    ran |= {("job", r.job_id): (r.start_ns, r.end_ns) for r in sim.nodes["n"].inferences}
    assert ran == predicted
    assert any(start > 0 for start, _ in predicted.values())


def test_the_inference_share_of_utilization_and_energy() -> None:
    sim = EdgeSim()
    sim.add_node("n", measured(slots=2, exec_ms=10, energy_j=0.05, idle_w=1.0))
    before = sim.state()["n"]
    sim.submit_job("n", 1, 20 * MS, power_w=3.0)
    sim.submit("n", Task(0, 1, task_class(), 0))
    sim.advance(5 * MS)
    middle = sim.state()["n"]
    assert (middle.busy_slots, middle.queued) == (2, 0)
    assert middle.inference_energy_j == pytest.approx(3.0 * 0.005)
    sim.advance(40 * MS)
    after = sim.state()["n"]
    assert after.inference_busy_slot_ns == 20 * MS
    assert after.mean_inference_utilization(before) == pytest.approx(20 / (2 * 40))
    assert after.mean_utilization(before) == pytest.approx(30 / (2 * 40))
    assert after.inference_energy_j == pytest.approx(3.0 * 0.020)
    # the task adds (0.05 J - 1 W x 10 ms / 2 slots) above idle: its measured energy
    task_j = sim.nodes["n"].cost(task_class()).incremental_energy_j
    assert after.energy_j == pytest.approx(1.0 * 0.040 + 3.0 * 0.020 + task_j)


def test_a_spent_battery_refuses_a_job() -> None:
    data = theoretical_data(cores=1, slots=1, freq_hz=1e9, idle_w=3.6, max_w=7.2)
    data["battery"] = {"capacity_wh": v(0.01), "initial_soc": v(1.0), "min_soc": v(0.5)}
    sim = EdgeSim()
    sim.add_node("n", TheoreticalProfile.model_validate(data))
    sim.advance(6 * S)  # idle drains 10 % per second: below 50 % after 5 s
    refused = sim.submit_job("n", 3, MS, power_w=1.0)
    assert (refused.accepted, refused.reason, refused.start_ns) == (False, "battery", None)
