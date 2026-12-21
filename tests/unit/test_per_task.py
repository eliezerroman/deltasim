# SPDX-License-Identifier: GPL-2.0-or-later
"""The per-task mode: PlaceTask, TaskAgent and the experiment checks."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from deltasim.agents import Agent, NoOpAgent, TaskAgent
from deltasim.config import ConfigError, load_experiment
from deltasim.types import Observation, PlaceTask, TaskView
from tests.conftest import CONFIGS
from tests.unit.test_edge_config import EDGE, experiment


class AlwaysMec(TaskAgent):
    """Sends every task to the host named mec."""

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        return PlaceTask(task.task_id, "mec")


# -- the action and the agent -------------------------------------------------


def test_place_task_fields() -> None:
    a = PlaceTask(7, "device", delay_ms=12.5)
    assert (a.task_id, a.target, a.delay_ms) == (7, "device", 12.5)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((-1, "mec"), "task_id must be an integer >= 0"),
        ((True, "mec"), "task_id must be an integer >= 0"),
        ((1.0, "mec"), "task_id must be an integer >= 0"),
        ((1, ""), "target must be 'device' or the name of a host"),
        ((1, None), "target must be 'device' or the name of a host"),
    ],
)
def test_place_task_rejects_bad_values(args: tuple[Any, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PlaceTask(*args)


def test_a_task_agent_decides_per_task_and_takes_no_grid_actions() -> None:
    agent = AlwaysMec("always-mec", {})
    assert (Agent.decision_mode, NoOpAgent.decision_mode) == ("policy", "policy")
    assert agent.decision_mode == "per_task"
    assert agent.decide(Observation(t_ms=5, kpm={})) == []
    task = TaskView(3, 2, "mobilenetv2-224", 602_112, 4_000, None, 1_000.0)
    assert agent.decide_task(task, Observation(t_ms=5, kpm={})) == PlaceTask(3, "mec")


def test_a_task_agent_must_decide_tasks() -> None:
    class Incomplete(TaskAgent):
        pass

    with pytest.raises(TypeError, match="decide_task"):
        Incomplete("incomplete", {})  # type: ignore[abstract]


# -- the experiment checks ----------------------------------------------------


def configs_with_task_agents(tmp_path: Path, *names: str) -> Path:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    for name in names:
        (configs / "agents" / f"{name}.yaml").write_text(
            f"schema_version: 1\nname: {name}\nkind: tests.unit.test_per_task:AlwaysMec\n"
        )
    return configs


def test_a_task_agent_with_the_edge_loads(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "always-mec")
    path = experiment(tmp_path, agents=[{"ref": "noop"}, {"ref": "always-mec"}])
    resolved = load_experiment(path, configs_dir=configs)
    assert [a.name for a in resolved.agents] == ["noop", "always-mec"]


def test_a_task_agent_needs_the_edge(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "always-mec")
    path = experiment(tmp_path, edge=None, agents=[{"ref": "always-mec"}])
    with pytest.raises(ConfigError) as info:
        load_experiment(path, configs_dir=configs)
    assert (
        "agents.0: 'always-mec' decides where each task runs (per task), which needs an "
        "edge section" in str(info.value)
    )


def test_at_most_one_agent_decides_per_task(tmp_path: Path) -> None:
    configs = configs_with_task_agents(tmp_path, "mec-a", "mec-b")
    path = experiment(tmp_path, EDGE, agents=[{"ref": "mec-a"}, {"ref": "mec-b"}])
    with pytest.raises(ConfigError) as info:
        load_experiment(path, configs_dir=configs)
    assert "agents.0 ('mec-a'), agents.1 ('mec-b') decide per task; at most one agent may" in str(
        info.value
    )
