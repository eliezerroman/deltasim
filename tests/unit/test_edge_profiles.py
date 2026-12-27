# SPDX-License-Identifier: GPL-2.0-or-later
"""Device and radio profiles: schema, clear errors, power ceiling and fingerprint."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from deltasim.config import ConfigError
from deltasim.edge.compute import ceiling_warnings
from deltasim.edge.loader import check_edge_file, load_device_profile, load_profile
from deltasim.edge.profiles import (
    MeasuredLlmProfile,
    MeasuredProfile,
    RadioProfile,
    TheoreticalLlmProfile,
    TheoreticalProfile,
    fingerprint,
)
from tests.conftest import CONFIGS, REPO
from tests.unit.edge_helpers import measured_data, theoretical_data, v, write_config

LIBRARY = {
    "jetson-nano-tensorrt": MeasuredProfile,
    "jetson-nano-cpu": MeasuredProfile,
    "raspberry-pi-4-fp32": MeasuredProfile,
    "raspberry-pi-4-int8": MeasuredProfile,
    "coral-dev-board": MeasuredProfile,
    "tinker-edge-r": MeasuredProfile,
    "xeon-e5430": TheoreticalProfile,
    "xeon-e5507": TheoreticalProfile,
    "xeon-e5645": TheoreticalProfile,
    "example-theoretical": TheoreticalProfile,
    "ryzen-5-5500": TheoreticalProfile,
    "qwen3-1-7b-ryzen-5-5500": MeasuredLlmProfile,
    "qwen3-8b-ryzen-5-5500": MeasuredLlmProfile,
    "example-llm-theoretical": TheoreticalLlmProfile,
    "qwen3-1-7b-xeon-e5645": TheoreticalLlmProfile,
    "qwen3-1-7b-raspberry-pi-4": TheoreticalLlmProfile,
    "lte-huang2012": RadioProfile,
    "nr-mmwave-narayanan2021": RadioProfile,
}


@pytest.mark.parametrize(("name", "kind"), LIBRARY.items())
def test_the_library_loads_without_warnings(name: str, kind: type) -> None:
    path = CONFIGS / "profiles" / f"{name}.yaml"
    check = check_edge_file(path, root=REPO)  # study values checked against their files
    assert isinstance(check.model, kind)
    assert check.warnings == []


def test_the_library_is_complete() -> None:
    assert {p.stem for p in (CONFIGS / "profiles").glob("*.yaml")} == set(LIBRARY)


def _problems(tmp_path: Path, data: dict[str, Any]) -> list[str]:
    with pytest.raises(ConfigError) as err:
        load_profile(write_config(tmp_path, "profiles", data))
    return err.value.problems


def test_a_measured_class_without_time_is_explained(tmp_path: Path) -> None:
    data = measured_data()
    data["task_classes"]["resnet50"] = {"energy_j": v(1.0)}
    assert _problems(tmp_path, data) == [
        "task class 'resnet50' has no exec_time_ms. Add it under task_classes,"
        " or use mode: theoretical with freq_hz and kappa or max_power_w"
    ]


def test_energy_or_power_but_not_both(tmp_path: Path) -> None:
    data = measured_data()
    data["task_classes"]["job"]["power_w"] = v(5.0)
    assert _problems(tmp_path, data) == [
        "task_classes.job: give energy_j (energy of one task) or power_w (average power"
        " during it), not both and not neither"
    ]


def test_a_task_below_idle_power_is_refused(tmp_path: Path) -> None:
    data = measured_data(exec_ms=100, energy_j=0.05, idle_w=1.0)  # 0.5 W < 1 W
    (problem,) = _problems(tmp_path, data)
    assert "task class 'job': the task's average power (0.5 W) is below idle_power_w" in problem


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"kappa": 1e-28}, "give kappa (CMOS power) or max_power_w (linear power), not both"),
        ({"max_w": None}, "give kappa (CMOS power) or max_power_w (linear power), not both"),
        ({"cores": 6, "slots": 4}, "slots (4) must divide cores (6)"),
        ({"max_w": 5.0}, "max_power_w (5 W) is below idle_power_w (10 W)"),
    ],
)
def test_theoretical_profiles_must_be_consistent(
    tmp_path: Path, changes: dict[str, Any], expected: str
) -> None:
    (problem,) = _problems(tmp_path, theoretical_data(**changes))
    assert problem.startswith(f"(top level): {expected}")


def test_type_and_mode_are_checked(tmp_path: Path) -> None:
    data = measured_data()
    data["type"] = "gpu"
    assert _problems(tmp_path, data) == ["type: must be device, radio or llm, not 'gpu'"]
    data = measured_data()
    data["mode"] = "estimated"
    assert _problems(tmp_path, data) == ["mode: must be measured or theoretical, not 'estimated'"]
    with pytest.raises(ConfigError, match="a device profile is needed here"):
        load_device_profile(CONFIGS / "profiles" / "lte-huang2012.yaml")


def test_battery_soc_limits(tmp_path: Path) -> None:
    data = theoretical_data()
    data["battery"] = {"capacity_wh": v(10), "initial_soc": v(0.1), "min_soc": v(0.2)}
    (problem,) = _problems(tmp_path, data)
    assert problem.startswith("battery: min_soc (0.2) must be below initial_soc (0.1)")


def test_power_above_the_ceiling_warns() -> None:
    """DeepEdgeBench's TF-TRT time (Fig. 4) with its energy (Fig. 5) gives 17.8 W."""
    data = measured_data(exec_ms=20.6, energy_j=0.3677, idle_w=1.391)
    data["power_ceiling_w"] = v(10)
    (warning,) = ceiling_warnings(MeasuredProfile.model_validate(data))
    assert warning.startswith("task class 'job': the device would draw 17.85 W")
    tensorrt = load_device_profile(CONFIGS / "profiles" / "jetson-nano-tensorrt.yaml")
    assert ceiling_warnings(tensorrt) == []  # 6.92 W


def test_ceiling_of_a_theoretical_profile_uses_every_slot() -> None:
    data = theoretical_data(cores=4, slots=2, max_w=None, kappa=1e-27, idle_w=1.0)
    data["power_ceiling_w"] = v(20)  # 1 W + 2 slots x 1e-27 x 2 cores x (2e9)^3 = 33 W
    (warning,) = ceiling_warnings(TheoreticalProfile.model_validate(data))
    assert warning.startswith("every slot busy: the device would draw 33 W")


def test_fingerprint_ignores_key_order_and_number_spelling(tmp_path: Path) -> None:
    source = CONFIGS / "profiles" / "xeon-e5645.yaml"
    data = yaml.safe_load(source.read_text())
    reordered = dict(reversed(list(data.items())))
    reordered["freq_hz"] = {"source": data["freq_hz"]["source"], "value": 2400000000}
    copy = tmp_path / "profiles" / source.name
    copy.parent.mkdir()
    copy.write_text(yaml.safe_dump(reordered, sort_keys=False))
    original = load_profile(source)
    assert fingerprint(load_profile(copy)) == fingerprint(original)

    reordered["idle_power_w"]["value"] = 64
    copy.write_text(yaml.safe_dump(reordered, sort_keys=False))
    assert fingerprint(load_profile(copy)) != fingerprint(original)


def test_a_measured_class_needs_its_task_class_file(tmp_path: Path) -> None:
    path = write_config(tmp_path, "profiles", measured_data())
    with pytest.raises(ConfigError) as err:
        check_edge_file(path)
    expected = tmp_path / "task-classes" / "job.yaml"
    assert err.value.problems == [f"task_classes.job: there is no task class file {expected}"]
