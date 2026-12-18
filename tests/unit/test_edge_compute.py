# SPDX-License-Identifier: GPL-2.0-or-later
"""Time and energy of a task: measured tables, CMOS and linear power models."""

from __future__ import annotations

import pytest

from deltasim.edge.compute import (
    EdgeModelError,
    full_load_power_w,
    task_cost,
    work_cycles,
)
from deltasim.edge.loader import load_device_profile, load_task_class
from deltasim.edge.profiles import MeasuredProfile
from tests.conftest import CONFIGS
from tests.unit.edge_helpers import measured, measured_data, task_class, theoretical, v

MOBILENET = CONFIGS / "task-classes" / "mobilenetv2-224.yaml"


def test_measured_mode_reproduces_the_table() -> None:
    profile = load_device_profile(CONFIGS / "profiles" / "jetson-nano-tensorrt.yaml")
    cost = task_cost(profile, load_task_class(MOBILENET))
    assert cost.exec_ns == 23_700_000
    assert cost.total_energy_j == pytest.approx(0.164)
    assert cost.incremental_energy_j == pytest.approx(0.164 - 1.391 * 0.0237)
    assert full_load_power_w(profile, load_task_class(MOBILENET)) == pytest.approx(0.164 / 0.0237)


def test_measured_average_power_works_like_energy() -> None:
    by_energy = measured(exec_ms=10, energy_j=0.05, idle_w=1.0)
    data = measured_data(exec_ms=10, idle_w=1.0)
    data["task_classes"]["job"] = {"exec_time_ms": v(10), "power_w": v(5.0)}
    by_power = MeasuredProfile.model_validate(data)
    assert task_cost(by_power, task_class()) == task_cost(by_energy, task_class())  # 0.05 J/10 ms


def test_theoretical_time_is_w_over_n_f_k() -> None:
    profile = theoretical(cores=4, slots=2, freq_hz=2e9)  # 2 cores per task, k = 2 MAC/cycle
    assert task_cost(profile, task_class(work=8e9, unit="cycles")).exec_ns == 2 * 10**9
    assert task_cost(profile, task_class(work=8e9, unit="mac")).exec_ns == 10**9
    assert work_cycles(profile, task_class(work=8e9, unit="mac")) == 4e9


def test_halving_the_frequency_doubles_time_and_quarters_cmos_energy() -> None:
    """E = κ·W·f² (burd1996processor): the energy of a task goes with f²."""
    job = task_class(work=3e9, unit="cycles")
    fast = task_cost(theoretical(freq_hz=2e9, kappa=1e-27, max_w=None), job)
    slow = task_cost(theoretical(freq_hz=1e9, kappa=1e-27, max_w=None), job)
    assert slow.exec_ns == 2 * fast.exec_ns
    assert slow.incremental_energy_j == pytest.approx(fast.incremental_energy_j / 4)
    assert fast.incremental_energy_j == pytest.approx(1e-27 * 3e9 * (2e9) ** 2)


def test_linear_power_reaches_p_max_with_every_slot_busy() -> None:
    profile = theoretical(cores=8, slots=4, idle_w=60.0, max_w=200.0)
    cost = task_cost(profile, task_class())
    assert cost.task_power_w == pytest.approx((200 - 60) / 4)
    assert cost.idle_share_w == pytest.approx(60 / 4)
    assert 60 + 4 * cost.task_power_w == pytest.approx(200)
    assert full_load_power_w(profile) == pytest.approx(200)


def test_missing_measurement_is_explained() -> None:
    with pytest.raises(EdgeModelError) as err:
        task_cost(measured(), task_class("resnet50"))
    assert str(err.value) == (
        "profile 'board' has no measurement for task class 'resnet50'. Add it under"
        " task_classes, or use mode: theoretical with freq_hz and kappa or max_power_w"
    )


def test_missing_ops_per_cycle_is_explained() -> None:
    with pytest.raises(EdgeModelError, match=r"no ops_per_cycle\.flop"):
        task_cost(theoretical(), task_class(unit="flop"))


def test_a_tiny_task_still_takes_one_nanosecond() -> None:
    profile = theoretical(freq_hz=5e9)
    assert task_cost(profile, task_class(work=1, unit="cycles")).exec_ns == 1
