# SPDX-License-Identifier: GPL-2.0-or-later
"""The ControlBridge applies each action at t_dec + delay, in lockstep (F1 spike).

Decision instants are t_dec = k*T + 5 ms; with T = 100 ms the actions sent in
the n-th call to step() were decided at n*100 + 5 ms.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from deltasim.backends.ns3 import Ns3Backend
from deltasim.config import load_experiment
from deltasim.types import Action

pytestmark = pytest.mark.ns3

MS = 1_000_000  # ns


def nr_lte_packets(cu_up: Path, imsi: int) -> dict[int, tuple[int, int]]:
    """{timestamp_ms: (packets over LTE RLC, packets over NR RLC)} for one UE."""
    out = {}
    with cu_up.open() as fh:
        for row in csv.DictReader(fh):
            if int(row["ueImsiComplete"]) == imsi:
                nr = int(row["DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)"])
                out[int(row["timestamp"])] = (int(row["txPdcpPduLteRlc"]), nr)
    return out


def test_actions_applied_at_their_instant(tmp_path: Path, f0_config: Path, ns3_path: Path) -> None:
    resolved = load_experiment(f0_config, ["seeds=[1]", "scenario.params.sim_time_s=2"])
    backend = Ns3Backend(ns3_path, resolved.program, resolved.ns3_args, resolved.control_period_ms)
    backend.start(1, tmp_path / "run")
    sent = {
        3: [
            Action("qos_split", target=1, value=1.0, delay_ms=500),  # all over LTE
            Action("qos_split", target=2, value=0.0),  # all over NR, at once
            Action("qos_split", target=3, value=0.2, delay_ms=5000),  # after the end
        ]
    }
    n, done = 0, False
    while not done:
        n += 1
        done = backend.step(sent.get(n, [])).done
    info = backend.close()
    assert info.workdir is not None

    with (info.workdir / "applied.csv").open() as fh:
        applied = {int(r["action_id"]): r for r in csv.DictReader(fh)}
    assert set(applied) == {1, 2, 3}

    a1, a2, a3 = applied[1], applied[2], applied[3]
    assert int(a1["t_dec_ns"]) == 305 * MS
    assert int(a1["t_apply_ns"]) == int(a1["t_applied_ns"]) == 805 * MS
    assert a1["status"] == "applied"
    assert int(a2["t_applied_ns"]) == 305 * MS and a2["status"] == "applied"
    assert a3["status"] == "episode_ended" and a3["t_applied_ns"] == ""
    assert int(a3["t_obs_ms"]) == 300

    # The network really changed, and only from t_apply on. A report stamped t
    # counts the period (t - 100 ms, t], so the first clean one is the second
    # after t_apply.
    ue1 = nr_lte_packets(info.workdir / "cu-up-cell-1.txt", 1)
    assert ue1[800][1] > 0, "UE 1 stopped using NR before its action was due"
    assert all(ue1[t][1] == 0 for t in ue1 if t >= 1000), "UE 1 still used NR after 805 ms"
    assert all(ue1[t][0] > 0 for t in ue1 if 1000 <= t <= 1800)
    ue2 = nr_lte_packets(info.workdir / "cu-up-cell-1.txt", 2)
    assert ue2[300][0] > 0, "UE 2 stopped using LTE before its action"
    assert all(ue2[t][0] == 0 for t in ue2 if t >= 500), "UE 2 still used LTE after 305 ms"
