# SPDX-License-Identifier: GPL-2.0-or-later
"""Time and energy of a task on a device: pure functions of a profile and a task class.

Execution time t_exec:

- measured: the profile's table, per task class;
- theoretical: W / (n_t·f·k), with n_t = n/c cores per task, f the frequency
  and k the operations per cycle of the task's unit (k = 1 for cycles)
  (``mao2017survey``).

Power of a node: P(t) = P_idle + Σ p_i over the tasks running at t, where
p_i is the power one task adds:

- measured: p_i = E_task / t_exec − P_idle, or P_task − P_idle;
- CMOS: p_i = κ·n_t·f³, so its energy is κ·W_cycles·f² (``burd1996processor``);
- linear: p_i = (P_max − P_idle)/c, so P goes from P_idle to P_max as the
  slots fill (``fan2007power``, ``beloglazov2012optimal``).

A task's incremental energy is p_i·t_exec; its total energy adds its share of
the idle power, (P_idle/c)·t_exec. Times are rounded to the nearest
nanosecond, and energies use the rounded time, so a node's energy is exactly
P_idle·T plus the incremental energy of its tasks.
"""

from __future__ import annotations

from dataclasses import dataclass

from deltasim.edge.profiles import (
    DeviceProfile,
    MeasuredProfile,
    Measurement,
    TheoreticalProfile,
)
from deltasim.edge.tasks import TaskClass

NS_PER_S = 1_000_000_000


class EdgeModelError(ValueError):
    """A profile cannot run a task class (no measurement, no ops_per_cycle)."""


@dataclass(frozen=True)
class TaskCost:
    """What one task of a class costs on a device."""

    exec_ns: int
    task_power_w: float  # p_i, the power the task adds while it runs
    idle_share_w: float  # P_idle / c, its share of the idle power

    @property
    def exec_s(self) -> float:
        return self.exec_ns / NS_PER_S

    @property
    def incremental_energy_j(self) -> float:
        return self.task_power_w * self.exec_s

    @property
    def total_energy_j(self) -> float:
        return (self.task_power_w + self.idle_share_w) * self.exec_s


def work_cycles(profile: TheoreticalProfile, task_class: TaskClass) -> float:
    """W in CPU cycles of one core: W / k for FLOP or MAC."""
    work = task_class.work
    if work.unit == "cycles":
        return work.value
    k = profile.ops_per_cycle.get(work.unit)
    if k is None:
        raise EdgeModelError(
            f"profile '{profile.name}' has no ops_per_cycle.{work.unit}, needed by task class"
            f" '{task_class.name}' (work in {work.unit}); add it with its source"
        )
    return work.value / k.value


def exec_time_s(profile: DeviceProfile, task_class: TaskClass) -> float:
    """t_exec in seconds, not rounded."""
    if isinstance(profile, MeasuredProfile):
        return _measurement(profile, task_class).exec_time_ms.value / 1000
    return work_cycles(profile, task_class) / (profile.cores_per_task * profile.freq_hz.value)


def task_power_w(profile: DeviceProfile, task_class: TaskClass) -> float:
    """p_i: the power one task of the class adds to the node while it runs."""
    if isinstance(profile, MeasuredProfile):
        return _measurement(profile, task_class).task_power_w() - profile.idle_power_w.value
    return theoretical_task_power(profile)


def task_cost(profile: DeviceProfile, task_class: TaskClass) -> TaskCost:
    """Time (rounded to ns) and power of one task of the class on the device."""
    exec_ns = max(1, round(exec_time_s(profile, task_class) * NS_PER_S))
    return TaskCost(
        exec_ns=exec_ns,
        task_power_w=task_power_w(profile, task_class),
        idle_share_w=profile.idle_power_w.value / profile.slots,
    )


def full_load_power_w(profile: DeviceProfile, task_class: TaskClass | None = None) -> float:
    """P_idle + c·p_i: the node's power with every slot running the class.

    A theoretical profile draws the same with any task class, so
    ``task_class`` is needed only for a measured profile.
    """
    if isinstance(profile, MeasuredProfile):
        if task_class is None:
            raise TypeError("a measured profile needs the task class")
        p_i = task_power_w(profile, task_class)
    else:
        p_i = theoretical_task_power(profile)
    return profile.idle_power_w.value + profile.slots * p_i


def ceiling_warnings(profile: DeviceProfile) -> list[str]:
    """Warn where the node would draw more than its power ceiling.

    Not an error: a ceiling is often a specification, not a measurement. Above
    it, a time and an energy may come from different measurements, or a unit
    may be wrong.
    """
    if profile.power_ceiling_w is None:
        return []
    ceiling = profile.power_ceiling_w.value
    if isinstance(profile, MeasuredProfile):
        loads = {
            f"task class '{name}'": profile.idle_power_w.value
            + profile.slots * (m.task_power_w() - profile.idle_power_w.value)
            for name, m in profile.task_classes.items()
        }
    else:
        loads = {"every slot busy": full_load_power_w(profile)}
    return [
        f"{what}: the device would draw {power:.4g} W with every slot busy, above"
        f" power_ceiling_w ({ceiling:g} W); check that the time and the energy come from"
        " the same measurement, and their units"
        for what, power in loads.items()
        if power > ceiling
    ]


def _measurement(profile: MeasuredProfile, task_class: TaskClass) -> Measurement:
    m = profile.task_classes.get(task_class.name)
    if m is None:
        raise EdgeModelError(
            f"profile '{profile.name}' has no measurement for task class '{task_class.name}'."
            " Add it under task_classes, or use mode: theoretical with freq_hz and kappa"
            " or max_power_w"
        )
    return m


def theoretical_task_power(profile: TheoreticalProfile) -> float:
    """p_i of a theoretical device: κ·n_t·f³ (CMOS), or (P_max − P_idle)/c (linear)."""
    if profile.kappa is not None:
        return profile.kappa.value * profile.cores_per_task * profile.freq_hz.value**3
    assert profile.max_power_w is not None
    return (profile.max_power_w.value - profile.idle_power_w.value) / profile.slots
