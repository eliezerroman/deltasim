# SPDX-License-Identifier: GPL-2.0-or-later
"""An agent for the tests of deltasim sweep: it takes wall time, and can fail.

A replay of 3 s takes a fraction of a second, too short to stop a sweep in
the middle of a run. ``SlowAgent`` sleeps ``wall_ms`` of wall time in each
decision and sends nothing; with ``fail_at_ms`` it raises at that time of the
episode, so the run fails. :func:`write_sweep` writes a sweep file of it.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from deltasim.agents import Agent
from deltasim.types import Action, Observation
from tests.conftest import CONFIGS, REPO


class SlowAgent(Agent):
    """Params: ``wall_ms`` (default 0), ``fail_at_ms`` (default none), and any others, unused."""

    def decide(self, obs: Observation) -> Sequence[Action]:
        fail_at = self.params.get("fail_at_ms")
        if fail_at is not None and obs.t_ms >= fail_at:
            raise RuntimeError(f"failing at t={obs.t_ms} ms, as asked")
        time.sleep(self.params.get("wall_ms", 0) / 1000)
        return []


def write_sweep(
    tmp_path: Path,
    *,
    wall_ms: int = 0,
    labels: Sequence[str] = ("a", "b"),
    variants: dict[str, Any] | None = None,
    seeds: Sequence[int] = (1,),
) -> Path:
    """A sweep of the replay of scenario A (3 s) with ``SlowAgent``, one point per label.

    The sweep's folder is ``tmp_path/runs/slow``.
    """
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents"):
        (configs / sub).mkdir(parents=True, exist_ok=True)
    scenario = (CONFIGS / "scenarios" / "scenario-a.yaml").read_text()
    (configs / "scenarios" / "scenario-a.yaml").write_text(scenario)
    (configs / "agents" / "slow.yaml").write_text(
        "schema_version: 1\nname: slow\nkind: tests.sweep_agent:SlowAgent\n"
    )
    experiment = configs / "experiments" / "slow.yaml"
    experiment.write_text(
        f"""\
schema_version: 1
name: slow
backend: replay
replay: {{run: {REPO / "data" / "recordings" / "scenario-a-noop"}}}
scenario: {{ref: scenario-a, params: {{sim_time_s: 3}}}}
agents: [{{ref: slow}}]
seeds: [1]
output: {{root: {tmp_path / "plain-runs"}}}
"""
    )
    sweep = {
        "schema_version": 1,
        "name": "slow",
        "experiment": str(experiment),
        "set": {"agents.0.params.wall_ms": wall_ms},
        "factors": {"agents.0.params.label": list(labels)},
        "seeds": list(seeds),
        "output": {"root": str(tmp_path / "runs")},
    }
    if variants:
        sweep["variants"] = variants
    path = tmp_path / "sweep.yaml"
    path.write_text(yaml.safe_dump(sweep, sort_keys=False))
    return path
