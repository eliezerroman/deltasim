# SPDX-License-Identifier: GPL-2.0-or-later
"""observations.csv: what the agents received at each step, next to the truth."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim.agents import Agent
from deltasim.backends.replay import ReplayBackend
from deltasim.config import load_experiment
from deltasim.degradations import registry as degradations
from deltasim.env import EdgeAgenticEnv
from deltasim.observation import measured_ue_fields
from deltasim.outputs.schema import OBSERVATIONS
from deltasim.runner import run_episode, run_experiment
from deltasim.types import Action, Observation
from tests.conftest import CONFIGS, REPO

REPLAY_A = CONFIGS / "experiments" / "replay-a.yaml"
RECORDING = REPO / "data" / "recordings" / "scenario-a-noop"
FIELDS = measured_ue_fields()
NOISY = {"ref": "obs-noise", "params": {"field": "nr.sinr_db", "sigma": 2}}
LOSSY = {"ref": "obs-loss", "params": {"probability": 0.3}}
LATE = {"ref": "obs-delay", "params": {"delay_ms": 150}}


@pytest.fixture(autouse=True)
def in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # replay.run is relative to the working directory


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def run(tmp_path: Path, degradations: list[dict]) -> Path:
    overrides = [f"degradations={json.dumps(degradations)}"]
    return run_experiment(load_experiment(REPLAY_A, overrides), None, tmp_path) / "seed-0001"


def test_without_degradations_the_agents_get_the_truth(tmp_path: Path) -> None:
    seed_dir = run(tmp_path, [])
    log = rows(seed_dir / OBSERVATIONS.file)
    assert list(log[0]) == OBSERVATIONS.header
    assert [(r["k"], r["imsi"]) for r in log[:7]] == [
        *[("1", str(i)) for i in range(1, 7)],
        ("2", "1"),
    ]
    assert len(log) == 99 * 6  # every step, every UE
    for r in log:
        assert r["t_ms"] == str(int(r["k"]) * 100) == r["report_t_ms"] == r["delivered.report_t_ms"]
        assert r["delivered.age_ms"] == "0"
        assert all(r[f] == r[f"delivered.{f}"] for f in FIELDS), r
    sinr = [float(r["nr.sinr_db"]) for r in log]
    assert all(-20 < v < 100 for v in sinr)
    assert all(r["lte.sinr_db"] == "" for r in log)  # never reported in scenario A


def test_degraded_values_sit_next_to_the_truth(tmp_path: Path) -> None:
    seed_dir = run(tmp_path, [NOISY, LOSSY, LATE])
    log = rows(seed_dir / OBSERVATIONS.file)
    lost = json.loads((seed_dir / "episode.json").read_text())["degradations"]["obs-loss"]
    assert lost["reports"] == len(log) == 594

    fresh = [r for r in log if r["delivered.report_t_ms"] == r["report_t_ms"]]
    stale = [r for r in log if r["delivered.report_t_ms"] != r["report_t_ms"]]
    # In lockstep every UE has a new report at every step: each lost one is a stale row.
    assert len(stale) == lost["reports_lost"] > 0
    assert all(r["delivered.age_ms"] == "150" for r in log)
    for r in fresh:  # noise on the SINR only
        assert r["delivered.nr.sinr_db"] != r["nr.sinr_db"]
        assert all(r[f] == r[f"delivered.{f}"] for f in FIELDS if f != "nr.sinr_db")

    # A stale row repeats the report that last arrived, with the noise it got then;
    # before any report of the UE arrived, every delivered value is empty.
    first_delivery = {(r["imsi"], r["report_t_ms"]): r for r in fresh}
    for r in stale:
        if r["delivered.report_t_ms"] == "":
            assert all(r[f"delivered.{f}"] == "" for f in FIELDS)
            continue
        assert int(r["delivered.report_t_ms"]) < int(r["report_t_ms"])
        then = first_delivery[(r["imsi"], r["delivered.report_t_ms"])]
        assert all(r[f"delivered.{f}"] == then[f"delivered.{f}"] for f in FIELDS)


class Recorder(Agent):
    """Remembers the NR SINR it received from each UE at each step."""

    def reset(self, seed: int) -> None:
        self.seen: dict[tuple[str, str], str] = {}

    def decide(self, obs: Observation) -> Sequence[Action]:
        for imsi, ue in obs.ues.items():
            k = obs.t_ms // 100
            self.seen[(str(k), str(imsi))] = "" if ue.nr.sinr_db is None else str(ue.nr.sinr_db)
        return []


def test_the_log_holds_exactly_what_the_agent_received(tmp_path: Path) -> None:
    made = [
        degradations.get(kind)(kind, params)
        for kind, params in (
            ("obs-noise", {"field": "nr.sinr_db", "sigma": 2}),
            ("obs-loss", {"probability": 0.3}),
        )
    ]
    env = EdgeAgenticEnv(ReplayBackend(RECORDING, 100, 10_000), made)
    agent = Recorder("recorder", {})
    (tmp_path / "episode").mkdir()
    run_episode(env, [agent], 1, tmp_path / "episode", 100)
    log = rows(tmp_path / "episode" / OBSERVATIONS.file)
    written = {(r["k"], r["imsi"]): r["delivered.nr.sinr_db"] for r in log}
    assert len(written) == 99 * 6
    # Same text, so the same float to the last digit. A UE none of whose
    # reports has arrived is absent for the agent, and empty in the log.
    assert written == {key: agent.seen.get(key, "") for key in written}
    assert sum(value == "" for value in written.values()) > 0
    assert set(agent.seen) <= set(written)


def test_the_log_is_written_even_when_the_episode_fails(tmp_path: Path) -> None:
    class Broken(Agent):
        def decide(self, obs: Observation) -> Sequence[Action]:
            if obs.t_ms == 300:
                raise RuntimeError("boom")
            return []

    env = EdgeAgenticEnv(ReplayBackend(RECORDING, 100, 10_000))
    (tmp_path / "episode").mkdir()
    row = run_episode(env, [Broken("broken", {})], 1, tmp_path / "episode", 100)
    assert row["status"].startswith("error")
    log = rows(tmp_path / "episode" / OBSERVATIONS.file)
    assert {r["k"] for r in log} == {"1", "2", "3"}  # up to the step that failed
