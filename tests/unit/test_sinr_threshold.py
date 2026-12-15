# SPDX-License-Identifier: GPL-2.0-or-later
"""The sinr-threshold heuristic: when it switches a UE, and when it must not."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deltasim.agents import FixedSplit, SinrThreshold, registry
from deltasim.backends.replay import ReplayBackend
from deltasim.config import ConfigError, load_experiment
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.schema import ACTIONS
from deltasim.runner import run_experiment
from deltasim.types import NrMetrics, Observation, SetLteSplit, UeReport
from tests.conftest import CONFIGS, REPO

F1 = CONFIGS / "experiments" / "f1-sinr-threshold.yaml"
REPLAY = ["backend=replay", "replay.run=data/recordings/scenario-a-noop"]


def obs(t_ms: int, **sinr: float | None) -> Observation:
    """An observation with the NR SINR of each UE: ``obs(100, ue1=20, ue2=None)``."""
    ues = {
        int(key[2:]): UeReport(imsi=int(key[2:]), t_ms=t_ms, nr=NrMetrics(sinr_db=value))
        for key, value in sinr.items()
    }
    return Observation(t_ms=t_ms, kpm={}, ues=ues)


def fractions(agent: SinrThreshold, series: list[float | None]) -> list[tuple[int, float]]:
    """(step, LTE fraction) of every action the agent sends for UE 1 over the series."""
    agent.reset(seed=1)
    sent = []
    for k, sinr in enumerate(series, start=1):
        sent += [(k, a.lte_fraction) for a in agent.decide(obs(100 * k, ue1=sinr))]
    return sent


def test_defaults_leave_nr_below_10_db_and_come_back_above_14() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    assert (agent.weak_below, agent.good_above) == (10.0, 14.0)
    assert (agent.normal, agent.fallback) == (0.5, 1.0)
    assert registry.get("sinr-threshold") is SinrThreshold


def test_every_ue_gets_its_split_the_first_time_it_is_seen() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    agent.reset(seed=1)
    assert agent.decide(obs(100, ue3=None, ue1=20.0, ue2=5.0)) == [
        SetLteSplit(1, 0.5),
        SetLteSplit(2, 1.0),  # already weak
        SetLteSplit(3, 0.5),  # no SINR yet: normal split
    ]
    assert agent.decide(obs(200, ue1=20.0, ue2=5.0, ue3=None)) == []
    assert agent.decide(obs(300, ue1=20.0, ue2=5.0, ue3=None, ue4=12.0)) == [SetLteSplit(4, 0.5)]


def test_a_ue_switches_only_when_it_leaves_the_hysteresis_band() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    series = [20.0, 11.0, 10.0, 9.9, 12.0, 14.0, 14.1, 10.0, 9.0]
    assert fractions(agent, series) == [(1, 0.5), (4, 1.0), (7, 0.5), (9, 1.0)]


def test_a_sinr_hovering_around_the_threshold_does_not_ping_pong() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    series = [12.0, 10.1, 13.9, 10.5, 13.0, 11.0, 12.5, 10.2]
    assert fractions(agent, series) == [(1, 0.5)]
    no_band = SinrThreshold("sinr-threshold", {"hysteresis_db": 0})
    assert fractions(no_band, series) == [
        (1, 0.5),  # exactly at the threshold: not weak
        (2, 1.0),
        (3, 0.5),
        (4, 1.0),
        (5, 0.5),
        (6, 1.0),
        (7, 0.5),
        (8, 1.0),
    ]


def test_a_report_without_sinr_changes_nothing() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    assert fractions(agent, [5.0, None, None, 13.0, 15.0, None]) == [(1, 1.0), (5, 0.5)]


def test_the_same_report_delivered_twice_triggers_once() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    agent.reset(seed=1)
    agent.decide(obs(100, ue1=20.0))
    old = obs(200, ue1=8.0)
    assert agent.decide(old) == [SetLteSplit(1, 1.0)]
    assert agent.decide(old) == []  # e.g. obs-loss delivering the last report again


def test_a_new_episode_starts_from_scratch() -> None:
    agent = SinrThreshold("sinr-threshold", {})
    assert fractions(agent, [20.0, 5.0]) == [(1, 0.5), (2, 1.0)]
    assert fractions(agent, [5.0]) == [(1, 1.0)]  # fractions() resets


def test_other_splits() -> None:
    agent = SinrThreshold(
        "sinr-threshold",
        {"threshold_db": 20, "hysteresis_db": 1, "lte_fraction": 0.3, "fallback_lte_fraction": 0.8},
    )
    assert fractions(agent, [25.0, 18.9, 21.1]) == [(1, 0.3), (2, 0.8), (3, 0.3)]


def test_with_no_ue_ever_weak_it_sends_what_fixed_split_sends() -> None:
    xapp = SinrThreshold("sinr-threshold", {"threshold_db": -1000})
    fixed = FixedSplit("fixed-split", {})
    for agent in (xapp, fixed):
        agent.reset(seed=1)
    for k, sinr in enumerate([30.0, -5.0, None, -20.0], start=1):
        step = obs(100 * k, ue2=sinr, ue1=sinr)
        assert xapp.decide(step) == fixed.decide(step)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ("agents.0.params.threshold=3", "params.threshold: unknown; expected threshold_db,"),
        ("agents.0.params.hysteresis_db=-1", "params.hysteresis_db: -1 must be >= 0"),
        ("agents.0.params.lte_fraction=1.5", "params.lte_fraction: 1.5 must be a number between"),
        (
            "agents.0.params.fallback_lte_fraction=true",
            "params.fallback_lte_fraction: True must be a finite number",
        ),
        ("agents.0.params.threshold_db=.inf", "params.threshold_db: inf must be a finite number"),
        ("agents.0.params.threshold_db=high", "params.threshold_db: 'high' must be a finite"),
    ],
)
def test_bad_params_fail_at_load(override: str, message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_experiment(F1, [override])
    assert message in str(info.value)


def test_params_are_optional() -> None:
    assert SinrThreshold.check_params({}) == []
    assert SinrThreshold.check_params({"threshold_db": 15}) == []
    resolved = load_experiment(F1, ["agents.0.params.threshold_db=15"])
    assert resolved.agents[0].params["threshold_db"] == 15


def test_on_the_recording_it_switches_exactly_where_the_sinr_leaves_the_band(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(REPO)  # replay.run is relative to the working directory
    resolved = load_experiment(F1, REPLAY)
    seed_dir = run_experiment(resolved, None, tmp_path) / "seed-0001"
    with (seed_dir / ACTIONS.file).open() as fh:
        sent = [(int(r["k"]), int(r["imsi"]), float(r["lte_fraction"])) for r in csv.DictReader(fh)]
    assert sent == [
        *[(1, imsi, 0.5) for imsi in range(1, 7)],
        (26, 5, 1.0),
        (32, 4, 1.0),
        (40, 4, 0.5),
        (40, 5, 0.5),
        (42, 5, 1.0),
        (45, 5, 0.5),
        (65, 2, 1.0),
        (71, 2, 0.5),
        (71, 3, 1.0),
        (83, 3, 0.5),
        (96, 3, 1.0),
    ]

    # Each switch matches the SINR the agent saw at that step, and every
    # crossing of the band gave a switch: replay the same observations.
    env = EdgeAgenticEnv(ReplayBackend(REPO / resolved.replay.run, 100, resolved.sim_time_ms))
    observation, k, weak = env.reset(1, tmp_path / "unused"), 1, dict.fromkeys(range(1, 7), False)
    expected = []
    while True:
        for imsi, ue in sorted(observation.ues.items()):
            sinr = ue.nr.sinr_db
            assert sinr is not None
            if (not weak[imsi] and sinr < 10) or (weak[imsi] and sinr > 14):
                weak[imsi] = not weak[imsi]
                expected.append((k, imsi, 1.0 if weak[imsi] else 0.5))
        result = env.step([])
        if result.done:
            break
        observation, k = result.observation, k + 1
    assert sent[6:] == expected
