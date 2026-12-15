# SPDX-License-Identifier: GPL-2.0-or-later
"""Degradations in a closed loop with a real ns-O-RAN build."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, SUMMARY
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

F1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"
SHORT = ["seeds=[1]", "scenario.params.sim_time_s=2", "agents.0.params.per_ue={3: 0.9}"]
NULL_LEVELS = (
    "degradations=[{ref: obs-noise, params: {sigma: 0}},"
    " {ref: obs-quantization, params: {step: 0}},"
    " {ref: obs-loss, params: {probability: 0}},"
    " {ref: obs-delay, params: {delay_ms: 0}},"
    " {ref: action-delay, params: {delay_ms: 0}}]"
)
LATE = [
    "degradations=[{ref: obs-delay, params: {delay_ms: 150}},"
    " {ref: action-delay, params: {delay_ms: 30}}]",
    "agents.0.decision_ms=20",
]
Row = dict[str, str]
ALL_LOST = "degradations=[{ref: obs-loss, params: {probability: 1}}]"


def rows(path: Path) -> list[Row]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def run(overrides: list[str], ns3_path: Path, root: Path) -> tuple[Row, list[Row]]:
    run_dir = run_experiment(load_experiment(F1, SHORT + overrides), ns3_path, root)
    (summary,) = rows(run_dir / SUMMARY.file)
    assert summary["status"] == "ok", summary
    return summary, rows(run_dir / "seed-0001" / ACTIONS.file)


def test_degradations_in_closed_loop(tmp_path: Path, ns3_path: Path) -> None:
    plain, plain_actions = run([], ns3_path, tmp_path)
    null, null_actions = run([NULL_LEVELS], ns3_path, tmp_path)
    lost, lost_actions = run([ALL_LOST], ns3_path, tmp_path)

    # At level zero the chain changes nothing the network sees.
    assert null["kpm_sha256"] == plain["kpm_sha256"]
    assert null_actions == plain_actions

    # With every report lost the agent never learns of a UE, so it never acts
    # and the network keeps ns-3's 50/50 default.
    assert lost_actions == []
    assert lost["kpm_sha256"] != plain["kpm_sha256"]


def test_ns3_applies_each_action_when_the_time_model_says(tmp_path: Path, ns3_path: Path) -> None:
    _, actions = run(LATE, ns3_path, tmp_path)
    # Decided at t_dec = 105 ms; d_obs 150 + Δ 20 + d_action 30 = 200 ms later.
    assert len(actions) == 6
    assert {
        (a["delay_ms"], a["obs_delay_ms"], a["decision_ms"], a["action_delay_ms"]) for a in actions
    } == {("200", "150", "20", "30")}
    assert {(a["t_dec_ms"], a["t_apply_ms"], a["t_applied_ms"], a["status"]) for a in actions} == {
        ("105.000000", "305.000000", "305.000000", "applied")
    }
