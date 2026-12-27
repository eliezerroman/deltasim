# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario B's experiments in ns-3 (PR 7), against the fake server.

Each configs/experiments/f3-b-*.yaml runs as the repository has it, shortened
to 6 s with a lighter downlink flow, its LLM servers replaced by the fake one
of tests/llm_server.py (which serves the same model files and answers an
instance of each schema). Functional checks:

- every variant ends ``ok``; the rApp's inferences run on its host and the
  device agent's on each UE, and each decision's Δ is its queue and the
  tokens of its call on the experiment's theoretical LLM profile;
- before an action places them, the tasks run on edge.initial_target (mec);
- the half of gate G3.4 that a realistic load rarely shows (ADR-0003,
  amendment of PR 7): an rApp decision that finds its node full waits in its
  queue, and the tasks that find its inference there wait until it ends. The
  MEC here is a Raspberry Pi 4 (one slot, 193 ms a task) under 4 tasks/s per
  UE, with a test LLM profile of round rates;
- the cache of tutorial 04 (data/cache/tutorial) replays its recording with
  no server: the same kpm_sha256, every answer from the cache.

Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.edge.inference import inference_cost
from deltasim.edge.loader import load_profile
from deltasim.outputs.schema import DECISIONS, SUMMARY, TASKS
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS
from tests.integration.test_edge_cosim import read
from tests.integration.test_edge_cosim import tree as tree  # a fixture, module-scoped
from tests.llm_server import fake_server

pytestmark = pytest.mark.ns3

REPO = CONFIGS.parent
SERVED = ["/models/Qwen3-1.7B-Q4_K_M.gguf", "/models/Qwen3-8B-Q4_K_M.gguf"]
SHORT = ["scenario.params.sim_time_s=6", "scenario.params.udp_interval_us=10000"]
LLM_VARIANTS = ("f3-b-rapp-cloud", "f3-b-rapp-mec", "f3-b-device")
VARIANTS = (*LLM_VARIANTS, "f3-b-fixed-placement", "f3-b-greedy-latency")

# A Raspberry Pi 4 as the MEC host, for the full node: round rates, so Δ is short.
FULL_PI = """\
schema_version: 1
name: test-qwen-on-pi
type: llm
mode: measured
model: {file: models/Qwen3-1.7B-Q4_K_M.gguf}
device: raspberry-pi-4-fp32
power_w: {value: 3.85, source: {hypothesis: a test value}}
t0_ms: {value: 2, source: {hypothesis: a test value}}
prefill_tokens_per_s: {value: 1000, source: {hypothesis: a test value}}
decode_tokens_per_s: {value: 100, source: {hypothesis: a test value}}
"""
FULL_NODE = [
    "edge.hosts.mec=raspberry-pi-4-fp32",
    "agents.0.llm_profile=test-qwen-on-pi",
    "edge.tasks.0.arrival.rate_hz=4",
]


@pytest.fixture(scope="module")
def configs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repository's configs and registry, with the test profile of the full node."""
    root = tmp_path_factory.mktemp("scenario-b")
    folder = root / "configs"
    shutil.copytree(CONFIGS, folder)
    (folder / "profiles" / "test-qwen-on-pi.yaml").write_text(FULL_PI)
    (root / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", root / "data" / "registry.toml")
    return folder


def run(tmp: Path, tree: Path, configs: Path, name: str, url: str, *sets: str) -> Path:
    overrides = [*SHORT, *sets]
    if name in LLM_VARIANTS:
        overrides += [
            f"llm.models.0.url={url}",
            f"llm.models.1.url={url}",
            f"llm.cache={tmp / 'cache.jsonl'}",
        ]
    resolved = load_experiment(configs / "experiments" / f"{name}.yaml", overrides,
                               configs_dir=configs)  # fmt: skip
    run_dir = run_experiment(resolved, ns3_path=tree, output_root=tmp, llm_cache="record")
    (summary,) = read(run_dir / SUMMARY.file)
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert summary["status"] == "ok", episode["error"]
    return run_dir


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory, tree: Path, configs: Path) -> dict[str, Path]:
    """Every variant, and the rApp on a full MEC."""
    with fake_server(model_ids=SERVED) as server:
        done = {
            name: run(tmp_path_factory.mktemp(name), tree, configs, name, server.url)
            for name in VARIANTS
        }
        done["full-node"] = run(
            tmp_path_factory.mktemp("full"), tree, configs, "f3-b-rapp-mec", server.url,
            *FULL_NODE,
        )  # fmt: skip
    return done


def ms(row: dict[str, str], column: str) -> float:
    return float(row[column])


@pytest.mark.parametrize("name", VARIANTS)
def test_every_variant_runs_and_records_its_tasks(runs: dict[str, Path], name: str) -> None:
    tasks = read(runs[name] / "seed-0001" / TASKS.file)
    assert tasks and {t["status"] for t in tasks} <= {"ok", "unfinished"}
    if name == "f3-b-device":
        # A decision takes longer than these 6 s on the UE: no task leaves its
        # agent's queue, but every UE's agent is deciding one.
        decisions = read(runs[name] / "seed-0001" / DECISIONS.file)
        assert {d["node"] for d in decisions if d["start_ms"]} == {f"ue-{i}" for i in range(1, 7)}
    else:
        assert any(t["status"] == "ok" for t in tasks)


@pytest.mark.parametrize("name", LLM_VARIANTS)
def test_each_decision_costs_its_queue_and_its_tokens_where_it_runs(
    runs: dict[str, Path], configs: Path, name: str
) -> None:
    episode = runs[name] / "seed-0001"
    decisions = [d for d in read(episode / DECISIONS.file) if d["calls"] != "0"]
    assert decisions
    profile_name = "qwen3-1-7b-raspberry-pi-4" if name == "f3-b-device" else "qwen3-1-7b-xeon-e5645"
    profile = load_profile(configs / "profiles" / f"{profile_name}.yaml")
    device = load_profile(configs / "profiles" / f"{profile.device}.yaml")
    size = 1282439264  # Qwen3-1.7B-Q4_K_M.gguf in data/registry.toml
    for d in decisions:
        if name == "f3-b-device":
            assert d["node"] == f"ue-{d['imsi']}"
        else:
            assert d["node"] == name.removeprefix("f3-b-rapp-")
        if d["status"] == "episode_ended" and not d["end_ms"]:
            continue
        cost = inference_cost(profile, device, [(int(d["n_in"]), int(d["n_out"]))], size)
        assert ms(d, "prefill_ms") == pytest.approx(cost.prefill_ns / 1e6, abs=1e-6)
        assert ms(d, "decode_ms") == pytest.approx(cost.decode_ns / 1e6, abs=1e-6)
        assert ms(d, "t0_ms") == 0.0  # the theoretical mode
        parts = ms(d, "queue_ms") + ms(d, "prefill_ms") + ms(d, "decode_ms")
        assert ms(d, "decision_ms") == pytest.approx(parts, abs=1e-6)


@pytest.mark.parametrize("name", ["f3-b-rapp-cloud", "f3-b-rapp-mec"])
def test_tasks_run_on_the_mec_until_an_action_places_them(runs: dict[str, Path], name: str) -> None:
    episode = runs[name] / "seed-0001"
    tasks = read(episode / TASKS.file)
    unplaced = [t for t in tasks if t["action_id"] == ""]
    assert unplaced and {t["target"] for t in unplaced} == {"mec"}
    placed = [t for t in tasks if t["action_id"] != ""]
    actions = {a["action_id"]: a for a in read(episode / "actions.csv")}
    for t in placed:  # each placed task arrived after its action took effect
        assert ms(t, "arrival_ms") > ms(actions[t["action_id"]], "t_apply_ms")


def test_a_decision_that_finds_its_node_full_waits_and_holds_the_tasks(
    runs: dict[str, Path],
) -> None:
    episode = runs["full-node"] / "seed-0001"
    decisions = [d for d in read(episode / DECISIONS.file) if d["node"] == "mec" and d["start_ms"]]
    waited = [d for d in decisions if ms(d, "queue_ms") > 0]
    assert waited  # the decision queued behind the tasks on the MEC
    tasks = [t for t in read(episode / TASKS.file) if t["target"] == "mec" and t["upload_end_ms"]]
    held = 0
    for d in decisions:
        start, end = ms(d, "start_ms"), ms(d, "end_ms")
        for t in tasks:
            reached = ms(t, "upload_end_ms")
            if start < reached < end:  # it found the inference on the single slot
                assert t["start_ms"] == "" or ms(t, "start_ms") >= end
                held += 1
    assert held > 0


TUTORIAL_CACHE = REPO / "data" / "cache" / "tutorial" / "f3-b-rapp-mec-30s.jsonl"
TUTORIAL_KPM = "8cae1125ada0afe1000cee3627523fb9961cb0982ff432ccc157ca7d400954ff"
"""The kpm_sha256 of the recording (docs/tutorials/04-scenario-b-from-the-cache.md)."""


def test_the_cache_of_tutorial_04_replays_its_recording(tmp_path: Path, tree: Path) -> None:
    """f3-b-rapp-mec for 30 s, as the tutorial runs it: no server, the same network."""
    cache = tmp_path / TUTORIAL_CACHE.name
    shutil.copy(TUTORIAL_CACHE, cache)
    overrides = ["scenario.params.sim_time_s=30", f"llm.cache={cache}"]
    resolved = load_experiment(CONFIGS / "experiments" / "f3-b-rapp-mec.yaml", overrides)
    run_dir = run_experiment(resolved, ns3_path=tree, output_root=tmp_path)  # replay
    (summary,) = read(run_dir / SUMMARY.file)
    assert summary["status"] == "ok"
    assert summary["kpm_sha256"] == TUTORIAL_KPM
    assert (summary["llm_cache_hits"], summary["llm_cache_misses"]) == ("5", "0")
    assert (summary["decisions"], summary["invalid_answers"]) == ("2", "0")
    assert cache.read_bytes() == TUTORIAL_CACHE.read_bytes()  # a replay writes nothing
