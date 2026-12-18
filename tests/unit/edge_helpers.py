# SPDX-License-Identifier: GPL-2.0-or-later
"""Small builders for the edge tests: profiles and task classes as plain dicts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from deltasim.edge.profiles import MeasuredProfile, RadioProfile, TheoreticalProfile
from deltasim.edge.tasks import TaskClass

HYPOTHESIS = {"hypothesis": "a test value"}


def v(value: Any) -> dict[str, Any]:
    """A value with a hypothesis as its source."""
    return {"value": value, "source": HYPOTHESIS}


def task_class_data(name: str = "job", work: float = 1e9, unit: str = "cycles") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": name,
        "d_in_bytes": v(1000),
        "d_out_bytes": v(100),
        "work": {"value": work, "unit": unit, "source": HYPOTHESIS},
        "memory_bytes": v(0),
    }


def task_class(name: str = "job", work: float = 1e9, unit: str = "cycles") -> TaskClass:
    return TaskClass.model_validate(task_class_data(name, work, unit))


def measured_data(
    *, slots: int = 1, exec_ms: float = 10.0, energy_j: float = 0.05, idle_w: float = 1.0
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "board",
        "type": "device",
        "mode": "measured",
        "slots": slots,
        "idle_power_w": v(idle_w),
        "task_classes": {"job": {"exec_time_ms": v(exec_ms), "energy_j": v(energy_j)}},
    }


def measured(**kwargs: Any) -> MeasuredProfile:
    return MeasuredProfile.model_validate(measured_data(**kwargs))


def theoretical_data(
    *,
    cores: int = 4,
    slots: int = 1,
    freq_hz: float = 2e9,
    idle_w: float = 10.0,
    kappa: float | None = None,
    max_w: float | None = 50.0,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "name": "server",
        "type": "device",
        "mode": "theoretical",
        "slots": slots,
        "cores": v(cores),
        "freq_hz": v(freq_hz),
        "ops_per_cycle": {"mac": v(2)},
        "idle_power_w": v(idle_w),
    }
    if kappa is not None:
        data["kappa"] = v(kappa)
    if max_w is not None:
        data["max_power_w"] = v(max_w)
    return data


def theoretical(**kwargs: Any) -> TheoreticalProfile:
    return TheoreticalProfile.model_validate(theoretical_data(**kwargs))


def radio(
    *,
    alpha_up: float = 100.0,
    alpha_down: float = 10.0,
    beta_up: float = 1000.0,
    beta_down: float = 800.0,
    promotion_mw: float = 1200.0,
    promotion_ms: float = 200.0,
    tail_mw: float = 1000.0,
    tail_ms: float = 10_000.0,
) -> RadioProfile:
    return RadioProfile.model_validate(
        {
            "schema_version": 1,
            "name": "radio",
            "type": "radio",
            "alpha_up_mw_per_mbps": v(alpha_up),
            "alpha_down_mw_per_mbps": v(alpha_down),
            "beta_up_mw": v(beta_up),
            "beta_down_mw": v(beta_down),
            "promotion_power_mw": v(promotion_mw),
            "promotion_ms": v(promotion_ms),
            "tail_power_mw": v(tail_mw),
            "tail_ms": v(tail_ms),
        }
    )


def write_config(root: Path, folder: str, data: dict[str, Any]) -> Path:
    """Write ``data`` to root/folder/<its name>.yaml and return the path."""
    path = root / folder / f"{data['name']}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path
