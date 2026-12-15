# SPDX-License-Identifier: GPL-2.0-or-later
"""One short lockstep episode against a real ns-O-RAN build."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import OBSERVATIONS, STEPS
from deltasim.runner import run_experiment

pytestmark = pytest.mark.ns3


def test_one_episode_completes(tmp_path: Path, f0_config: Path, ns3_path: Path) -> None:
    resolved = load_experiment(f0_config, ["seeds=[1]", "scenario.params.sim_time_s=1"])
    run_dir = run_experiment(resolved, ns3_path, tmp_path)

    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["status"] == "ok", manifest["episodes"]

    with (run_dir / "seed-0001" / STEPS.file).open() as fh:
        steps = list(csv.DictReader(fh))
    # ns-3 stops at simTime, so the last period is never delivered: 1 s / 100 ms - 1
    assert len(steps) == 9
    assert all(s["t_ms"] == s["kpm_t_ms"] for s in steps), "lockstep lost a period"

    with (run_dir / "seed-0001" / OBSERVATIONS.file).open() as fh:
        observations = list(csv.DictReader(fh))
    assert list(observations[0]) == OBSERVATIONS.header
    assert len(observations) == 9 * 6  # every step, every UE
    assert all(o["report_t_ms"] == o["t_ms"] == o["delivered.report_t_ms"] for o in observations)
    assert all(o["nr.sinr_db"] == o["delivered.nr.sinr_db"] != "" for o in observations)

    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert set(episode["kpm_files_sha256"]) >= {"du-cell-2.txt", "cu-up-cell-1.txt"}
