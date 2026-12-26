# SPDX-License-Identifier: GPL-2.0-or-later
"""The LLM agents of F3 and their shadows in ns-3 (PR 6), against the fake server.

Scenario A with the edge, shortened to 3 s, tasks every 250 ms at every UE
and every action 20 ms late (action-delay). The rApp (llm-rapp-split, with
the repository's prompt) decides every 500 ms on no node, and the device
agent (llm-device) on every UE, each with its two shadows. The fake server
of tests/llm_server.py answers an instance of each schema; the round LLM
profiles give Δ = t_0 + n_in + 10·n_out ms. Functional checks:

- each decision has its two shadows; the observation shadow of the rApp
  asks at the step of t_apply, the one of the device agent at t_leave, the
  pause ns-3 is woken for when the task leaves its UE;
- the shadows change nothing in the network: with and without them, the
  same KPM, actions and tasks;
- a replay of the recording, with no server, gives the same shadows.

Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, DECISIONS, SHADOWS, SUMMARY, TASKS
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS
from tests.integration.test_decisions_ns3 import PROFILE
from tests.integration.test_edge_cosim import SHORT, read
from tests.integration.test_edge_cosim import tree as tree  # a fixture, module-scoped
from tests.integration.test_llm_record_replay import comparable
from tests.llm_server import fake_server

pytestmark = pytest.mark.ns3

SERVED = ["/models/fake.gguf", "/models/fake-big.gguf"]

EXPERIMENT = """\
schema_version: 1
name: llm-agents
backend: ns3
scenario: {{ref: scenario-a, params: {{sim_time_s: 3}}}}
agents:
  - ref: llm-rapp-split
    params: {{model: small}}
    period_ms: 500
    llm_profile: fake-on-ryzen
    shadows: {shadows}
  - ref: llm-device
    params: {{model: small}}
    llm_profile: fake-on-pi
    runs_on: device
    shadows: {shadows}
degradations:
  - {{ref: action-delay, params: {{delay_ms: 20}}}}
llm:
  models:
    - {{name: small, file: models/fake.gguf, url: "{url}"}}
    - {{name: big, file: models/fake-big.gguf, url: "{url}"}}
  cache: {cache}
edge:
  ue_profile: raspberry-pi-4-fp32
  radio: {{nr: nr-mmwave-narayanan2021, lte: lte-huang2012}}
  hosts: {{mec: xeon-e5645, cloud: xeon-e5645}}
  start_ms: 1000
  tasks:
    - {{task_class: mobilenetv2-224, arrival: {{kind: periodic, rate_hz: 4}}, ues: all}}
seeds: [1]
output: {{root: runs}}
"""
BOTH = "[{use: observation}, {use: model, model: big}]"


@pytest.fixture(scope="module")
def configs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repository's configs, with the fake model's profiles, and the registry."""
    root = tmp_path_factory.mktemp("llm-agents")
    folder = root / "configs"
    shutil.copytree(CONFIGS, folder)
    profiles = folder / "profiles"
    (profiles / "fake-on-ryzen.yaml").write_text(
        PROFILE.format(name="fake-on-ryzen", device="ryzen-5-5500", power="", t0=2)
    )
    power = "power_w: {value: 6.0, source: {hypothesis: a test value}}\n"
    (profiles / "fake-on-pi.yaml").write_text(
        PROFILE.format(name="fake-on-pi", device="raspberry-pi-4-fp32", power=power, t0=62)
    )
    (root / "data").mkdir()
    (root / "data" / "registry.toml").write_text(
        "".join(
            f'["models/{name}"]\nurl = "https://example.org/{name}"\n'
            f'sha256 = "{c * 64}"\nlicense = "CC0-1.0"\n\n'
            for name, c in (("fake.gguf", "b"), ("fake-big.gguf", "c"))
        )
    )
    return folder


def run(tmp_path: Path, tree: Path, configs: Path, url: str, mode: str, shadows: str) -> Path:
    exp = configs / "experiments" / "llm-agents.yaml"
    cache = configs.parent / "cache" / "llm.jsonl"
    exp.write_text(EXPERIMENT.format(url=url, cache=cache, shadows=shadows))
    resolved = load_experiment(exp, SHORT, configs_dir=configs)
    run_dir = run_experiment(resolved, ns3_path=tree, output_root=tmp_path, llm_cache=mode)
    (summary,) = read(run_dir / SUMMARY.file)
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert summary["status"] == "ok", episode["error"]
    return run_dir


@pytest.fixture(scope="module")
def runs(
    tmp_path_factory: pytest.TempPathFactory, tree: Path, configs: Path
) -> tuple[Path, Path, Path]:
    """With both shadows: recorded and replayed with no server; and without shadows."""
    with fake_server(model_ids=SERVED) as server:
        first = run(tmp_path_factory.mktemp("rec"), tree, configs, server.url, "record", BOTH)
        alone = run(tmp_path_factory.mktemp("alone"), tree, configs, server.url, "record", "[]")
    again = run(tmp_path_factory.mktemp("replay"), tree, configs, server.url, "replay", BOTH)
    return first, again, alone


def test_every_decision_has_its_two_shadows(runs: tuple[Path, Path, Path]) -> None:
    episode = runs[0] / "seed-0001"
    decisions = {d["decision_id"]: d for d in read(episode / DECISIONS.file)}
    shadows = read(episode / SHADOWS.file)
    asked = [i for i, d in decisions.items() if d["calls"] != "0"]
    assert sorted({s["decision_id"] for s in shadows}, key=int) == asked
    assert len(shadows) == 2 * len(asked)
    for s in shadows:
        d = decisions[s["decision_id"]]
        assert s["agent"] == d["agent"] and s["shadow"] == f"{d['agent']}/{s['use']}"
        assert s["model"] == ("small" if s["use"] == "observation" else "big")
        assert s["status"] in ("ok", "invalid", "episode_ended")
    rapp = [s for s in shadows if s["agent"] == "llm-rapp-split"]
    device = [s for s in shadows if s["agent"] == "llm-device"]
    assert len(rapp) >= 4 and len(device) > 20
    assert {s["status"] for s in shadows if s["use"] == "model"} == {"ok"}
    (summary,) = read(runs[0] / SUMMARY.file)
    assert 0 <= float(summary["agreement_observation"]) <= 1
    assert 0 <= float(summary["agreement_model"]) <= 1


def test_the_observation_shadow_asks_when_the_decision_takes_effect(
    runs: tuple[Path, Path, Path],
) -> None:
    episode = runs[0] / "seed-0001"
    decisions = {d["decision_id"]: d for d in read(episode / DECISIONS.file)}
    tasks = {t["task_id"]: t for t in read(episode / TASKS.file)}
    step_ms = {int(r["k"]): float(r["t_ms"]) for r in read(episode / "steps.csv")}
    end_ms = 3000.0
    for s in read(episode / SHADOWS.file):
        d = decisions[s["decision_id"]]
        assert (s["k"], s["task_id"]) == (d["k"], d["task_id"])  # the decision's own
        if s["use"] == "model":
            assert s["t_obs_ms"] == d["t_obs_ms"]  # the agent's own observation
            continue
        if s["agent"] == "llm-rapp-split":
            t_apply = float(d["end_ms"]) + 20  # the action delay
            k = int((t_apply - 5) // 100)
            if t_apply >= end_ms:
                assert (s["status"], s["t_obs_ms"]) == ("episode_ended", "")
            else:
                assert float(s["t_obs_ms"]) == step_ms[k]  # the step of t_apply
        else:
            task = tasks[s["task_id"]]
            if s["status"] == "episode_ended":
                assert task["leave_ms"] == "" or float(task["leave_ms"]) >= end_ms
            else:
                assert s["t_obs_ms"] == task["leave_ms"]  # the edge as the task leaves
    calls = [json.loads(x) for x in (episode / "llm_calls.jsonl").open()]
    rows = read(episode / SHADOWS.file)
    for name in ("llm-rapp-split/observation", "llm-device/observation"):
        asked = sorted(c["t_ms"] for c in calls if c["agent"] == name)
        seen = sorted(float(s["t_obs_ms"]) for s in rows if s["shadow"] == name and s["t_obs_ms"])
        assert asked == seen  # each call at the instant of its observation


def test_shadows_change_nothing_in_the_network(runs: tuple[Path, Path, Path]) -> None:
    with_shadows, _, alone = (r / "seed-0001" for r in runs)
    for name in (ACTIONS.file, TASKS.file, DECISIONS.file, "edge_state.csv"):
        assert comparable(with_shadows / name) == comparable(alone / name), name
    (a,) = read(runs[0] / SUMMARY.file)
    (b,) = read(runs[2] / SUMMARY.file)
    assert a["kpm_sha256"] == b["kpm_sha256"]
    assert not (alone / SHADOWS.file).exists()


def test_a_replay_gives_the_same_shadows(runs: tuple[Path, Path, Path]) -> None:
    recorded, replayed, _ = runs
    for name in ("seed-0001/" + SHADOWS.file, "seed-0001/llm_calls.jsonl", SUMMARY.file):
        assert comparable(recorded / name) == comparable(replayed / name), name
