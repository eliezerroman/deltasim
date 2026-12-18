# SPDX-License-Identifier: GPL-2.0-or-later
"""Task classes load with clear errors; arrivals are reproducible and independent."""

from __future__ import annotations

import statistics
from itertools import pairwise
from pathlib import Path

import pytest

from deltasim.config import ConfigError
from deltasim.edge.arrivals import Periodic, Poisson, arrival_instants, draw_tasks
from deltasim.edge.loader import load_task_class
from deltasim.edge.tasks import Task, TaskClass
from tests.conftest import CONFIGS
from tests.unit.edge_helpers import task_class, task_class_data, v, write_config

S = 1_000_000_000


def test_the_mobilenetv2_task_class_loads() -> None:
    tc = load_task_class(CONFIGS / "task-classes" / "mobilenetv2-224.yaml")
    assert tc.d_in_bytes.value == 224 * 224 * 3
    assert (tc.work.value, tc.work.unit) == (300e6, "mac")
    assert tc.deadline_ms is None


def test_a_missing_field_is_named(tmp_path: Path) -> None:
    data = task_class_data()
    del data["d_out_bytes"]
    with pytest.raises(ConfigError) as err:
        load_task_class(write_config(tmp_path, "task-classes", data))
    assert err.value.problems == ["d_out_bytes: Field required"]
    assert str(err.value).startswith(str(tmp_path / "task-classes" / "job.yaml"))


def test_an_unknown_work_unit_is_refused(tmp_path: Path) -> None:
    data = task_class_data()
    data["work"]["unit"] = "gops"
    with pytest.raises(ConfigError) as err:
        load_task_class(write_config(tmp_path, "task-classes", data))
    assert err.value.problems == ["work.unit: Input should be 'cycles', 'flop' or 'mac'"]


def test_a_misspelt_field_gets_a_suggestion(tmp_path: Path) -> None:
    data = task_class_data()
    data["deadline"] = v(10)
    with pytest.raises(ConfigError) as err:
        load_task_class(write_config(tmp_path, "task-classes", data))
    assert err.value.problems == [
        "deadline: Extra inputs are not permitted; did you mean 'deadline_ms'?"
    ]


def test_the_name_must_match_the_file(tmp_path: Path) -> None:
    path = write_config(tmp_path, "task-classes", task_class_data())
    path = path.rename(path.with_name("other.yaml"))
    with pytest.raises(ConfigError, match="differs from the file name"):
        load_task_class(path)


def test_deadline_is_absolute() -> None:
    data = task_class_data()
    data["deadline_ms"] = v(50)
    task = Task(task_id=0, ue=1, task_class=TaskClass.model_validate(data), arrival_ns=7)
    assert task.deadline_ns == 7 + 50_000_000
    assert Task(0, 1, task_class(), 7).deadline_ns is None


# ---------------------------------------------------------------- arrivals


def test_periodic_arrivals_are_exact() -> None:
    spec = Periodic(kind="periodic", rate_hz=10, offset_ms=5)
    got = arrival_instants(spec, episode_seed=1, ue=1, task_class="job", until_ns=S)
    assert got == [5_000_000 + k * 100_000_000 for k in range(10)]
    third = Periodic(kind="periodic", rate_hz=3)  # 1/3 s does not divide into ns
    got = arrival_instants(third, episode_seed=1, ue=1, task_class="job", until_ns=10 * S)
    assert got[3] == S and got[29] == 9_666_666_667 and len(got) == 30


def test_poisson_arrivals_are_reproducible() -> None:
    spec = Poisson(kind="poisson", rate_hz=5)
    kwargs = {"ue": 2, "task_class": "job", "until_ns": 60 * S}
    assert arrival_instants(spec, episode_seed=3, **kwargs) == arrival_instants(
        spec, episode_seed=3, **kwargs
    )
    assert arrival_instants(spec, episode_seed=3, **kwargs) != arrival_instants(
        spec, episode_seed=4, **kwargs
    )


def test_poisson_mean_rate_and_interval() -> None:
    spec = Poisson(kind="poisson", rate_hz=20)
    got = arrival_instants(spec, episode_seed=1, ue=1, task_class="job", until_ns=1000 * S)
    assert len(got) == pytest.approx(20_000, rel=0.03)
    gaps = [(b - a) / S for a, b in pairwise(got)]
    assert statistics.fmean(gaps) == pytest.approx(1 / 20, rel=0.03)
    assert statistics.stdev(gaps) == pytest.approx(1 / 20, rel=0.05)  # exponential: sd = mean


def test_streams_are_independent() -> None:
    """Adding a UE or a task class never changes another stream's arrivals."""
    spec = Poisson(kind="poisson", rate_hz=5)
    a, b = task_class("a"), task_class("b")
    alone = draw_tasks([(1, a, spec)], episode_seed=9, until_ns=30 * S)
    more = draw_tasks([(1, a, spec), (2, a, spec), (1, b, spec)], episode_seed=9, until_ns=30 * S)
    ue1_a = [t.arrival_ns for t in more if (t.ue, t.task_class.name) == (1, "a")]
    assert ue1_a == [t.arrival_ns for t in alone]
    ue2_a = [t.arrival_ns for t in more if (t.ue, t.task_class.name) == (2, "a")]
    assert ue2_a != ue1_a


def test_tasks_are_ordered_with_ids() -> None:
    spec = Periodic(kind="periodic", rate_hz=2)
    tasks = draw_tasks(
        [(2, task_class("b"), spec), (1, task_class("b"), spec), (1, task_class("a"), spec)],
        episode_seed=1,
        until_ns=S,
    )
    assert [(t.task_id, t.arrival_ns, t.ue, t.task_class.name) for t in tasks] == [
        (0, 0, 1, "a"),
        (1, 0, 1, "b"),
        (2, 0, 2, "b"),
        (3, S // 2, 1, "a"),
        (4, S // 2, 1, "b"),
        (5, S // 2, 2, "b"),
    ]


def test_the_same_stream_twice_is_refused() -> None:
    spec = Periodic(kind="periodic", rate_hz=2)
    with pytest.raises(ValueError, match="twice"):
        draw_tasks([(1, task_class(), spec), (1, task_class(), spec)], episode_seed=1, until_ns=S)
