# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario B's LLM agents against the real servers (PR 7): short runs in ns-3.

The rApp on the MEC (f3-b-rapp-mec, 20 s: one decision of about 17 s that
takes effect) and the agent of each UE (f3-b-device, 25 s: each UE's first
task decided in about 19 s, and a second decision under way at the end), both
with their two shadows, in ``record``. No answer may be invalid, and each
decision's Δ comes from its real tokens.

Not in CI (marker ``llm``), and it needs ns-3, so it runs in the container,
on the network of the servers::

    docker compose -f docker/compose.yaml up -d --wait llm-agent llm-shadow
    docker compose -f docker/compose.yaml run --rm \\
        -e DELTASIM_LLM_AGENT_URL=http://llm-agent:8080 \\
        -e DELTASIM_LLM_SHADOW_URL=http://llm-shadow:8080 \\
        test pytest -m llm tests/integration/test_scenario_b_llm.py

On the host, without ns-3, it is skipped.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import DECISIONS, SHADOWS, SUMMARY
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS, REPO
from tests.integration.test_edge_cosim import read
from tests.integration.test_edge_cosim import tree as tree  # a fixture, module-scoped
from tests.integration.test_llm_servers import AGENT_URL, SHADOW_URL
from tests.integration.test_llm_servers import servers as servers  # autouse

pytestmark = pytest.mark.llm

LIGHT = "scenario.params.udp_interval_us=10000"  # a lighter downlink flow, for the wall time


def run(tmp_path: Path, tree: Path, name: str, sim_time_s: int) -> Path:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", tmp_path / "data")
    overrides = [
        f"scenario.params.sim_time_s={sim_time_s}",
        LIGHT,
        f"llm.models.0.url={AGENT_URL}",
        f"llm.models.1.url={SHADOW_URL}",
        f"llm.cache={tmp_path / 'cache.jsonl'}",
    ]
    resolved = load_experiment(
        configs / "experiments" / f"{name}.yaml", overrides, configs_dir=configs
    )
    run_dir = run_experiment(resolved, ns3_path=tree, output_root=tmp_path, llm_cache="record")
    (summary,) = read(run_dir / SUMMARY.file)
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert summary["status"] == "ok", episode["error"]
    return run_dir / "seed-0001"


def check(episode: Path, agent: str) -> list[dict[str, str]]:
    """Every answer valid, every call costed, every shadow asked or past the end."""
    decisions = [d for d in read(episode / DECISIONS.file) if d["calls"] != "0"]
    assert decisions and {d["agent"] for d in decisions} == {agent}
    assert {d["status"] for d in decisions} == {"ok"}, [d["reason"] for d in decisions]
    calls = [json.loads(x) for x in (episode / "llm_calls.jsonl").open()]
    asked = [c for c in calls if c["agent"] == agent]
    assert len(asked) == len(decisions)
    for d, c in zip(decisions, asked, strict=True):
        assert (int(d["n_in"]), int(d["n_out"])) == (
            c["usage"]["prompt_tokens"],
            c["usage"]["completion_tokens"],
        )
        assert float(d["prefill_ms"]) > 0 and float(d["decode_ms"]) > 0
    shadows = read(episode / SHADOWS.file)
    assert len(shadows) == 2 * len(decisions)
    assert {s["status"] for s in shadows if s["use"] == "model"} == {"ok"}
    assert {s["status"] for s in shadows if s["use"] == "observation"} <= {"ok", "episode_ended"}
    return decisions


def test_the_rapp_on_the_mec(tmp_path: Path, tree: Path) -> None:
    decisions = check(run(tmp_path, tree, "f3-b-rapp-mec", 20), "llm-rapp-placement")
    assert {d["node"] for d in decisions} == {"mec"}
    first = decisions[0]
    assert float(first["end_ms"]) < 20_000  # it takes effect in the run
    assert 12_000 < float(first["decision_ms"]) < 25_000  # about 17 s on the Xeon


def test_the_agent_of_each_ue(tmp_path: Path, tree: Path) -> None:
    decisions = check(run(tmp_path, tree, "f3-b-device", 25), "llm-device")
    assert {d["node"] for d in decisions} == {f"ue-{i}" for i in range(1, 7)}
    done = [d for d in decisions if d["end_ms"] and float(d["end_ms"]) < 25_000]
    assert done and all(float(d["decision_ms"]) > 14_000 for d in done)  # about 19 s
