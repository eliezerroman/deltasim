# SPDX-License-Identifier: GPL-2.0-or-later
"""``deltasim validate`` checks profiles and task classes like experiments."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.cli import main
from tests.conftest import CONFIGS
from tests.unit.edge_helpers import measured_data, task_class_data, v, write_config


@pytest.mark.parametrize(
    "path",
    sorted((CONFIGS / "profiles").glob("*.yaml"))
    + sorted((CONFIGS / "task-classes").glob("*.yaml")),
    ids=lambda p: p.stem,
)
def test_every_shipped_edge_file_validates(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(path)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith(f"{path}: ok (")
    assert "DOIs not checked" not in out  # inside the repository they are
    assert err == ""


def test_a_broken_profile_exits_2_with_the_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = measured_data()
    data["idle_power_w"] = {"value": 1.0}
    path = write_config(tmp_path, "profiles", data)
    assert main(["validate", str(path)]) == 2
    _, err = capsys.readouterr()
    assert err.startswith(f"configuration error in {path}:\n  - idle_power_w has no source")


def test_outside_the_repository_dois_are_not_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = task_class_data()
    data["memory_bytes"] = {"value": 1, "source": {"doi": "10.9999/x", "where": "p. 1"}}
    path = write_config(tmp_path, "task-classes", data)
    assert main(["validate", str(path)]) == 0
    out, _ = capsys.readouterr()
    assert "DOIs not checked: there is no docs/references.bib above this file" in out


def test_a_warning_does_not_fail(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = measured_data(exec_ms=20.6, energy_j=0.3677, idle_w=1.391)
    data["power_ceiling_w"] = v(10)
    path = write_config(tmp_path, "profiles", data)
    write_config(tmp_path, "task-classes", task_class_data())
    assert main(["validate", str(path)]) == 0
    _, err = capsys.readouterr()
    assert err.startswith(f"warning in {path}: task class 'job': the device would draw 17.85 W")


def test_set_and_run_are_for_experiments(capsys: pytest.CaptureFixture[str]) -> None:
    path = CONFIGS / "profiles" / "xeon-e5645.yaml"
    assert main(["validate", str(path), "--set", "slots=4"]) == 2
    assert main(["run", str(path)]) == 2
    _, err = capsys.readouterr()
    assert "--set works on experiment files only" in err
    assert "is not an experiment" in err


@pytest.mark.parametrize(
    ("name", "said"),
    [("f2-fixed-placement", False), ("f3-b-rapp-mec", True)],
)
def test_validate_says_where_tasks_run_before_any_action(
    name: str, said: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["validate", str(CONFIGS / "experiments" / f"{name}.yaml")]) == 0
    line = "  until an action places them, tasks run on mec\n"
    assert (line in capsys.readouterr().out) is said  # silent for the default, device
