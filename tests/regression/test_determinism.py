# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G0: same configuration and seed give the same KPMs; another seed does not.

Run inside the container:  pytest -m ns3 tests/regression -s
It also prints the wall time per episode, which G0 must record.

The comparison is between runs made in the same environment, because compiler
and libm versions could change the last digit of a float. The reference hashes
of test_reference_kpm.py were the same on every machine measured so far.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.runner import run_experiment

pytestmark = pytest.mark.ns3

SIM_TIME_S = 2  # short on purpose: G0 checks determinism, not performance


def _episode(run_dir: Path) -> dict[str, str]:
    with (run_dir / "summary.csv").open() as fh:
        return next(csv.DictReader(fh))


def test_same_seed_same_kpms_other_seed_other_kpms(
    tmp_path: Path, f0_config: Path, ns3_path: Path
) -> None:
    def run(seed: int, tag: str) -> dict[str, str]:
        resolved = load_experiment(
            f0_config, [f"seeds=[{seed}]", f"scenario.params.sim_time_s={SIM_TIME_S}"]
        )
        return _episode(run_experiment(resolved, ns3_path, tmp_path / tag))

    first, second, other = run(1, "a"), run(1, "b"), run(2, "c")

    assert first["status"] == second["status"] == other["status"] == "ok"
    assert first["kpm_sha256"] == second["kpm_sha256"], "same seed, different KPMs"
    assert first["kpm_sha256"] != other["kpm_sha256"], "seed is not reaching ns-3"

    report = {
        "sim_time_s": float(first["sim_time_s"]),
        "wall_time_s": [float(r["wall_time_s"]) for r in (first, second, other)],
        "wall_per_sim_s": [float(r["wall_per_sim_s"]) for r in (first, second, other)],
    }
    print("\nG0 timing:", json.dumps(report))
