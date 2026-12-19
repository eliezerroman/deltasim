# SPDX-License-Identifier: GPL-2.0-or-later
"""The edge co-simulation in ns-3 (F2, PR 3), through the runner, as `deltasim run` runs it.

Functional checks only, on the example experiment shortened to 3 s: every task
is accounted for, the parts of each latency add up, the radios carried the
transfers, and actions of both kinds keep one numbering from the agents to
ns-3 and the edge model. Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pytest

from deltasim.backends.ns3.edge_protocol import TRANSFERS_FILE
from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, EDGE_STATE, SUMMARY, TASKS
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS

pytestmark = pytest.mark.ns3

EXAMPLE = CONFIGS / "experiments" / "f2-fixed-placement.yaml"
SHORT = ["scenario.params.sim_time_s=3"]


def run(tmp_path: Path, tree: Path, overrides: list[str]) -> Path:
    resolved = load_experiment(EXAMPLE, SHORT + overrides)
    return run_experiment(resolved, ns3_path=tree, output_root=tmp_path)


def read(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def ns3_folder(run_dir: Path) -> Path:
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    return Path(episode["ns3_workdir"])


@pytest.fixture(scope="module")
def tree() -> Path:
    path = Path(os.environ.get("DELTASIM_NS3_PATH", ""))
    if not (path / "ns3").is_file():
        pytest.skip("DELTASIM_NS3_PATH does not point to a built ns-O-RAN tree")
    return path


@pytest.fixture(scope="module")
def offloaded(tmp_path_factory: pytest.TempPathFactory, tree: Path) -> Path:
    """Every task to the MEC host, and a fixed LTE/NR split as well: both kinds of action."""
    agents = "agents=[{ref: fixed-placement, params: {target: mec}}, {ref: fixed-split}]"
    return run(tmp_path_factory.mktemp("mec"), tree, [agents])


def test_offloaded_tasks_add_up(offloaded: Path) -> None:
    (summary,) = read(offloaded / SUMMARY.file)
    assert summary["status"] == "ok"
    tasks = read(offloaded / "seed-0001" / TASKS.file)
    assert len(tasks) == int(summary["tasks"]) > 0
    assert {t["target"] for t in tasks} == {"mec"}
    ok = [t for t in tasks if t["status"] == "ok"]
    assert len(ok) == int(summary["tasks_ok"]) > 0
    assert {t["status"] for t in tasks} <= {"ok", "unfinished"}
    for t in ok:
        parts = [float(t[c]) for c in ("upload_ms", "queue_ms", "exec_ms", "download_ms")]
        assert all(p >= 0 for p in parts), t
        assert sum(parts) == pytest.approx(float(t["latency_ms"]), abs=1e-6)
        # Each transfer went over at least one radio of the UE.
        assert int(t["up_nr_tb_bytes"]) + int(t["up_lte_tb_bytes"]) > 0
        assert int(t["down_nr_tb_bytes"]) + int(t["down_lte_tb_bytes"]) > 0
        assert float(t["ue_radio_transfer_j"]) > 0 and float(t["host_incremental_j"]) > 0
    latencies = [float(t["latency_ms"]) for t in ok]
    assert float(summary["latency_mean_ms"]) == pytest.approx(
        sum(latencies) / len(latencies), abs=1e-5
    )


def test_both_kinds_of_action_keep_one_numbering(offloaded: Path) -> None:
    actions = read(offloaded / "seed-0001" / ACTIONS.file)
    # Step 1: fixed-placement sets the 6 UEs (ids 1-6), then fixed-split (ids 7-12).
    assert [(a["action_id"], a["type"]) for a in actions] == [
        (str(i), "SetPlacement" if i <= 6 else "SetLteSplit") for i in range(1, 13)
    ]
    assert {a["status"] for a in actions} == {"applied"}
    assert {a["t_dec_ms"] for a in actions} == {"105.000000"}
    applied = read(ns3_folder(offloaded) / "applied.csv")
    assert sorted(int(r["action_id"]) for r in applied) == list(range(7, 13))


def test_edge_state_covers_every_node_and_step(offloaded: Path) -> None:
    (summary,) = read(offloaded / SUMMARY.file)
    rows = read(offloaded / "seed-0001" / EDGE_STATE.file)
    nodes = {r["node"] for r in rows}
    assert nodes == {f"ue-{i}" for i in range(1, 7)} | {"mec", "cloud"}
    assert len(rows) == len(nodes) * int(summary["steps"])
    assert {r["busy_slots"] for r in rows if r["node"] == "cloud"} == {"0"}


def test_tasks_on_the_device_send_nothing(tmp_path: Path, tree: Path) -> None:
    run_dir = run(tmp_path, tree, ["agents.0.params.target=device"])
    (summary,) = read(run_dir / SUMMARY.file)
    assert summary["status"] == "ok"
    tasks = read(run_dir / "seed-0001" / TASKS.file)
    assert tasks and {t["target"] for t in tasks} == {"device"}
    assert all(t["upload_ms"] == "" and float(t["ue_compute_j"]) > 0 for t in tasks)
    radio = [c for c in TASKS.header if c.startswith(("ue_radio_", "up_", "down_"))]
    assert radio and all(t[c] == "" for t in tasks for c in radio)  # never on the air
    transfers = read(ns3_folder(run_dir) / TRANSFERS_FILE)
    assert transfers == []
