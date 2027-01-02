# SPDX-License-Identifier: GPL-2.0-or-later
"""A sweep of scenario A on ns-3, stopped in the middle and resumed, gives the reference hashes.

Two seeds of 10 s at once, as in tests/regression/test_reference_kpm.py, but
through deltasim sweep: stopped while ns-3 runs, no ns-3 is left, and the
resumed sweep's table has the reference KPM hashes. About 2 min.

Run inside the container:  pytest -m ns3 tests/integration/test_sweep_ns3.py
"""

from __future__ import annotations

import csv
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from deltasim.cli import main
from tests.conftest import CONFIGS, REPO
from tests.regression.test_reference_kpm import REFERENCE_10_S

pytestmark = pytest.mark.ns3


def processes_in(folder: Path) -> list[str]:
    """The processes working in ``folder`` (ns-3 runs in its run's folder)."""
    found = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
        except OSError:
            continue  # ended, or not ours
        if cwd.startswith(str(folder)):
            found.append(f"{pid}: {command}")
    return found


def test_a_stopped_sweep_of_scenario_a_resumes_to_the_reference_hashes(
    tmp_path: Path, ns3_path: Path
) -> None:
    path = tmp_path / "a.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "name": "a",
                "experiment": str(CONFIGS / "experiments" / "f0-noop.yaml"),
                "set": {"scenario.params.sim_time_s": 10},
                "seeds": sorted(REFERENCE_10_S),
                "output": {"root": str(tmp_path / "runs")},
            }
        )
    )
    args = [str(path), "--jobs", "2", "--ns3-path", str(ns3_path)]
    sweep = subprocess.Popen(
        [sys.executable, "-m", "deltasim", "sweep", *args],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.monotonic() + 60
    while len(processes_in(tmp_path)) < 2:  # both ns-3 are running
        assert time.monotonic() < deadline and sweep.poll() is None
        time.sleep(0.2)
    sweep.send_signal(signal.SIGTERM)  # what docker stop sends
    out, _ = sweep.communicate(timeout=60)
    assert sweep.returncode == 128 + signal.SIGTERM, out
    assert "Stopped by SIGTERM" in out
    assert not processes_in(tmp_path)

    assert main(["sweep", *args]) == 0
    assert main(["collect", str(tmp_path / "runs" / "a")]) == 0
    with (tmp_path / "runs" / "a" / "results.csv").open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    print("\nwall_time_s:", [float(r["wall_time_s"]) for r in rows])
    assert {int(r["seed"]): r["kpm_sha256"] for r in rows} == REFERENCE_10_S
