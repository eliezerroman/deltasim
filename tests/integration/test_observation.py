# SPDX-License-Identifier: GPL-2.0-or-later
"""The typed observation against a real ns-O-RAN build.

What an agent observes must agree with what ns-O-RAN wrote and with what the
agents did: UE 3 is set to 90 % LTE, and its observed ``pdcp.lte_share`` must
show it.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim.agents.base import Agent
from deltasim.config import load_experiment
from deltasim.env import EdgeAgenticEnv
from deltasim.kpm import find_kpm_dir
from deltasim.kpm_columns import describe
from deltasim.observation import ALWAYS_ZERO, IMSI, TIMESTAMP
from deltasim.outputs.schema import ACTIONS
from deltasim.runner import make_agents, make_backend, run_episode, scenario_ues
from deltasim.types import Action, Observation
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

F1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"
OVERRIDES = ["seeds=[1]", "scenario.params.sim_time_s=2", "agents.0.params.per_ue={3: 0.9}"]
NR_PACKETS = "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)"
THROUGHPUT_KBPS = "DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)"


class Recorder(Agent):
    """Keeps every observation; never acts."""

    def __init__(self) -> None:
        super().__init__("recorder", {})
        self.seen: list[Observation] = []

    def decide(self, obs: Observation) -> Sequence[Action]:
        self.seen.append(obs)
        return []


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def share(observations: list[Observation], imsi: int) -> float:
    """LTE share of the UE's packets after the first action (t >= 200 ms)."""
    lte = nr = 0
    for obs in observations:
        if obs.t_ms >= 200:
            pdcp = obs.ues[imsi].pdcp
            assert pdcp.lte_packets is not None and pdcp.nr_packets is not None
            lte += pdcp.lte_packets
            nr += pdcp.nr_packets
    return lte / (lte + nr)


def test_observation_matches_ns3_and_actions(tmp_path: Path, ns3_path: Path) -> None:
    resolved = load_experiment(F1, OVERRIDES)
    recorder = Recorder()
    env = EdgeAgenticEnv(make_backend(resolved, ns3_path))
    result = run_episode(
        env,
        [*make_agents(resolved), recorder],
        1,
        tmp_path,
        resolved.control_period_ms,
        scenario_ues(resolved),
    )
    assert result["status"] == "ok", result
    seen = recorder.seen
    assert [o.t_ms for o in seen] == list(range(100, 2000, 100))

    # Every UE and both cells report at every step, and each report is of this step.
    for obs in seen:
        assert sorted(obs.ues) == [1, 2, 3, 4, 5, 6]
        assert all(ue.t_ms == obs.t_ms for ue in obs.ues.values())
        assert {c: (r.rat, r.t_ms, r.active_ues) for c, r in obs.cells.items()} == {
            1: ("lte", obs.t_ms, 6),
            2: ("nr", obs.t_ms, 6),
        }
        for ue in obs.ues.values():
            assert ue.nr.sinr_db is not None and -20 < ue.nr.sinr_db < 100
            assert ue.lte.sinr_db is None  # ns-O-RAN reports -inf for LTE: not reported

    # The typed values are the numbers ns-O-RAN wrote, converted as documented.
    (cu_up,) = tmp_path.glob("ns3/*/cu-up-cell-1.txt")
    by_step = {(int(r["timestamp"]), int(r["ueImsiComplete"])): r for r in rows(cu_up)}
    for obs in seen:
        for imsi, ue in obs.ues.items():
            row = by_step[(obs.t_ms, imsi)]
            assert ue.pdcp.lte_packets == int(row["txPdcpPduLteRlc"])
            assert ue.pdcp.nr_packets == int(row[NR_PACKETS])
            assert ue.pdcp.tx_mbps == float(row[THROUGHPUT_KBPS]) / 1000
            assert ue.raw["cu-up.lte"]["txPdcpPduLteRlc"] == ue.pdcp.lte_packets

    # What the reference pages claim about the columns holds in this run too.
    files = {f.name: f for f in describe(find_kpm_dir(tmp_path))}
    assert sum(len(f.columns) for f in files.values()) == 125
    for column in files["du-cell-2.txt"].columns:
        if column.use == f"not typed: {ALWAYS_ZERO.short}":
            assert column.values == "always 0", column
    for column in files["cu-up-cell-2.txt"].columns:
        if column.name not in (TIMESTAMP, IMSI):
            assert column.values == "empty", column

    # What the agents did shows in what they observe.
    applied = {(a["imsi"], a["lte_fraction"], a["status"]) for a in rows(tmp_path / ACTIONS.file)}
    assert ("3", "0.9", "applied") in applied
    assert share(seen, 3) == pytest.approx(0.9, abs=0.03)
    for imsi in (1, 2, 4, 5, 6):
        assert share(seen, imsi) == pytest.approx(0.5, abs=0.05)
