# SPDX-License-Identifier: GPL-2.0-or-later
"""The sinr-threshold heuristic in closed loop with a real ns-O-RAN build.

These tests check that the agent works, not how well: the thresholds are
chosen to make it switch often in a 2 s run, not to help the network.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, SUMMARY
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

XAPP = CONFIGS / "experiments" / "f1-sinr-threshold.yaml"
FIXED = CONFIGS / "experiments" / "f1-fixed-split.yaml"
SHORT = ["seeds=[1]", "scenario.params.sim_time_s=2"]
# Scenario A, seed 1: the NR SINR of most UEs is around 20 dB, so this band
# makes them cross it in both directions within 2 s.
OFTEN = ["agents.0.params.threshold_db=20", "agents.0.params.hysteresis_db=1"]
NR_PACKETS = "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)"


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def run(config: Path, overrides: list[str], ns3_path: Path | None, root: Path) -> tuple[Path, dict]:
    run_dir = run_experiment(load_experiment(config, SHORT + overrides), ns3_path, root)
    (summary,) = rows(run_dir / SUMMARY.file)
    assert summary["status"] == "ok", summary
    return run_dir, summary


def decisions(run_dir: Path) -> list[tuple[str, str, str]]:
    return [
        (a["k"], a["imsi"], a["lte_fraction"]) for a in rows(run_dir / "seed-0001" / ACTIONS.file)
    ]


def test_with_no_ue_ever_weak_it_is_the_fixed_split_baseline(
    tmp_path: Path, ns3_path: Path
) -> None:
    xapp_dir, xapp = run(XAPP, ["agents.0.params.threshold_db=-1000"], ns3_path, tmp_path)
    fixed_dir, fixed = run(FIXED, [], ns3_path, tmp_path)
    assert decisions(xapp_dir) == decisions(fixed_dir)
    assert xapp["kpm_sha256"] == fixed["kpm_sha256"]


def test_each_switch_takes_effect_in_ns3(tmp_path: Path, ns3_path: Path) -> None:
    run_dir, _ = run(XAPP, OFTEN, ns3_path, tmp_path)
    actions = rows(run_dir / "seed-0001" / ACTIONS.file)
    assert {a["status"] for a in actions} == {"applied"}
    later = [a for a in actions if a["k"] != "1"]
    assert {a["lte_fraction"] for a in later} == {"0.5", "1.0"}, "no switch in both directions"

    # In every period entirely under one split, a UE on the fallback sends
    # nothing over NR, and a UE on the normal split sends over both.
    applied: dict[int, list[tuple[float, str]]] = {}
    for a in actions:
        applied.setdefault(int(a["imsi"]), []).append((float(a["t_applied_ms"]), a["lte_fraction"]))
    (cu_up,) = (run_dir / "seed-0001").glob("ns3/*/cu-up-cell-1.txt")
    checked = {"0.5": 0, "1.0": 0}
    for r in rows(cu_up):
        t, imsi = int(r["timestamp"]), int(r["ueImsiComplete"])  # period (t - 100, t]
        before = [f for t_applied, f in applied[imsi] if t_applied <= t - 100]
        if not before or any(t - 100 < t_applied <= t for t_applied, _ in applied[imsi]):
            continue
        lte, nr = int(r["txPdcpPduLteRlc"]), int(r[NR_PACKETS])
        if before[-1] == "1.0":
            assert nr == 0 and lte > 0, (t, imsi, lte, nr)
        else:
            assert nr > 0 and lte > 0, (t, imsi, lte, nr)
        checked[before[-1]] += 1
    assert min(checked.values()) >= 10, checked

    # The agent decided on what ns-3 reported: replaying this run, open loop,
    # gives the same decisions at the same steps.
    replay_dir, _ = run(
        XAPP, [*OFTEN, "backend=replay", f"replay.run={run_dir}"], None, tmp_path / "replay"
    )
    assert decisions(replay_dir) == decisions(run_dir)
