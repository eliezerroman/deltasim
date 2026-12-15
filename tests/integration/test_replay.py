# SPDX-License-Identifier: GPL-2.0-or-later
"""Replay against ns-3: an agent sees exactly what it saw in the run that was recorded."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim.agents.base import Agent
from deltasim.config import load_experiment
from deltasim.config.schema import ResolvedExperiment
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.manifest import canonical_config
from deltasim.outputs.schema import ACTIONS
from deltasim.runner import make_agents, make_backend, run_episode, scenario_ues
from deltasim.types import Action, Observation
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

F1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"
OVERRIDES = ["seeds=[1]", "scenario.params.sim_time_s=2", "agents.0.params.per_ue={3: 0.9}"]


class Recorder(Agent):
    """Keeps every observation; never acts."""

    def __init__(self) -> None:
        super().__init__("recorder", {})
        self.seen: list[Observation] = []

    def decide(self, obs: Observation) -> Sequence[Action]:
        self.seen.append(obs)
        return []


def episode(resolved: ResolvedExperiment, ns3_path: Path | None, seed_dir: Path) -> Recorder:
    recorder = Recorder()
    seed_dir.mkdir(parents=True)
    result = run_episode(
        EdgeAgenticEnv(make_backend(resolved, ns3_path)),
        [*make_agents(resolved), recorder],
        1,
        seed_dir,
        resolved.control_period_ms,
        scenario_ues(resolved),
    )
    assert result["status"] == "ok", result
    return recorder


def decisions(seed_dir: Path) -> list[tuple[str, ...]]:
    with (seed_dir / ACTIONS.file).open() as fh:
        return [tuple(row[:7]) for row in csv.reader(fh)][1:]  # up to delay_ms


def test_replay_shows_what_ns3_showed(tmp_path: Path, ns3_path: Path) -> None:
    # Record: a 2 s ns-3 run, laid out as `deltasim run` writes it.
    recorded = load_experiment(F1, OVERRIDES)
    run = tmp_path / "recording"
    live = episode(recorded, ns3_path, run / "seed-0001")
    (run / "config.resolved.yaml").write_text(canonical_config(recorded))

    # Replay it with the same agents.
    replayed = load_experiment(F1, [*OVERRIDES, "backend=replay", f"replay.run={run}"])
    again = episode(replayed, None, tmp_path / "replay" / "seed-0001")

    assert len(live.seen) == 19
    for before, after in zip(live.seen, again.seen, strict=True):
        assert after.t_ms == before.t_ms
        assert after.kpm == before.kpm, f"raw rows differ at t = {before.t_ms} ms"
        assert after.ues == before.ues and after.cells == before.cells
    assert decisions(tmp_path / "replay" / "seed-0001") == decisions(run / "seed-0001")
