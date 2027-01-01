# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario A still gives its reference KPM hashes (docs/explanation/performance.md).

The hashes were measured before DeltaSim patched ns-O-RAN (ns3/patches), on a
desktop (container, release build) and a cloud VM (native, debug build). The
patches must make ns-3 faster without changing what it computes, so with them
the same episodes must give the same hashes. This takes about 1-3 min.

Run inside the container:  pytest -m ns3 tests/regression -s
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.runner import run_experiment

pytestmark = pytest.mark.ns3

REFERENCE_10_S = {
    1: "b1c7e6677d4ba2dd17c8d2e8c5477441dd9d433db7aae27986b730a6f22481b0",
    2: "b4dfce299f35d99e0093119631c23d534de1f8f1de29fc3bfaa0c02f35423aac",
}


def test_ten_seconds_of_scenario_a_give_the_reference_hashes(
    tmp_path: Path, f0_config: Path, ns3_path: Path
) -> None:
    seeds = sorted(REFERENCE_10_S)
    resolved = load_experiment(f0_config, [f"seeds={seeds}", "scenario.params.sim_time_s=10"])
    run_dir = run_experiment(resolved, ns3_path, tmp_path)

    with (run_dir / "summary.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert [r["status"] for r in rows] == ["ok"] * len(seeds)
    patches = json.loads((run_dir / "manifest.json").read_text())["ns3_tree"]["patches"]
    print("\npatches:", json.dumps(patches))
    print("wall_time_s:", [float(r["wall_time_s"]) for r in rows])
    assert {int(r["seed"]): r["kpm_sha256"] for r in rows} == REFERENCE_10_S
