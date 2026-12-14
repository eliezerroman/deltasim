# SPDX-License-Identifier: GPL-2.0-or-later
"""The fixed-split baseline against a real ns-O-RAN build: actions, outcome, determinism."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, OUTCOME, SUMMARY
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

F1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"
SHORT = ["seeds=[1]", "scenario.params.sim_time_s=2"]
NR_PACKETS = "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)"


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def run(config: Path, overrides: list[str], ns3_path: Path, root: Path) -> tuple[Path, dict]:
    run_dir = run_experiment(load_experiment(config, SHORT + overrides), ns3_path, root)
    (summary,) = rows(run_dir / SUMMARY.file)
    assert summary["status"] == "ok", summary
    return run_dir / "seed-0001", summary


def lte_share(seed_dir: Path, imsi: int) -> float:
    """Share of the UE's PDCP packets sent over LTE after the first action (t >= 200 ms)."""
    (cu_up,) = seed_dir.glob("ns3/*/cu-up-cell-1.txt")
    lte = nr = 0
    for r in rows(cu_up):
        if int(r["ueImsiComplete"]) == imsi and int(r["timestamp"]) >= 200:
            lte += int(r["txPdcpPduLteRlc"])
            nr += int(r[NR_PACKETS])
    return lte / (lte + nr)


def test_fixed_split_baseline(tmp_path: Path, f0_config: Path, ns3_path: Path) -> None:
    _, noop = run(f0_config, [], ns3_path, tmp_path)
    half_dir, half = run(F1, [], ns3_path, tmp_path)
    ue3_dir, ue3 = run(F1, ["agents.0.params.per_ue={3: 0.9}"], ns3_path, tmp_path)

    # 0.5 is ns-3's default: the 50/50 baseline is the same network as doing nothing.
    assert half["kpm_sha256"] == noop["kpm_sha256"]
    assert ue3["kpm_sha256"] != noop["kpm_sha256"]

    # One action per UE, decided at the first step (t_dec = 105 ms) and applied at once.
    actions = rows(ue3_dir / ACTIONS.file)
    assert [(a["imsi"], a["lte_fraction"]) for a in actions] == [
        ("1", "0.5"),
        ("2", "0.5"),
        ("3", "0.9"),
        ("4", "0.5"),
        ("5", "0.5"),
        ("6", "0.5"),
    ]
    assert {(a["k"], a["agent"], a["t_applied_ms"], a["status"]) for a in actions} == {
        ("1", "fixed-split", "105.000000", "applied")
    }
    assert lte_share(ue3_dir, 3) == pytest.approx(0.9, abs=0.03)
    assert lte_share(ue3_dir, 1) == pytest.approx(0.5, abs=0.05)
    assert lte_share(half_dir, 3) == pytest.approx(0.5, abs=0.05)

    # The outcome is measured at the UEs: every UE, every period, and plausible totals.
    outcome = rows(ue3_dir / OUTCOME.file)
    assert len(outcome) == 6 * 20  # 6 UEs x 2 s / 100 ms
    assert 0.9 < float(ue3["dl_delivery"]) <= 1.0
    assert float(ue3["dl_throughput_mbps"]) > 0
    assert float(ue3["dl_delay_ms"]) > 0
