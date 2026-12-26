# SPDX-License-Identifier: GPL-2.0-or-later
"""Δ from tokens in ns-3 (F3, PR 4): an rApp on the MEC and a device agent on every UE.

Scenario A with the edge, shortened to 3 s, and tasks every 250 ms at every
UE. Both agents ask the fake server of tests/llm_server.py, on round LLM
profiles: a call of n_in tokens in and n_out out takes t_0 + n_in + 10·n_out
ms. The rApp runs on the MEC (2 slots) and takes about 440 ms per decision;
the device agent runs on each UE (1 slot) and takes 100 ms per task, sending
every other task to the MEC, so its inference waits for the UE's previous
local task (193 ms on the Raspberry Pi 4). Functional checks:

- Δ = queue + t_0 + prefill + decode, from the tokens of the cache;
- each action's t_apply follows the time model, and each task leaves its UE
  when its decision ends;
- inferences wait for tasks, and tasks for inferences;
- with d_obs = 10 ms each inference enters its node 10 ms after t_dec, at a
  pause ns-3 is woken for;
- a replay of the recording, with no server, gives the same files.

Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deltasim.config import load_experiment
from deltasim.outputs.schema import ACTIONS, DECISIONS, SUMMARY, TASKS
from deltasim.runner import run_experiment
from tests.conftest import CONFIGS
from tests.integration.test_edge_cosim import SHORT, read
from tests.integration.test_edge_cosim import tree as tree  # a fixture, module-scoped
from tests.integration.test_llm_record_replay import comparable
from tests.llm_server import fake_server

pytestmark = pytest.mark.ns3

PROFILE = """\
schema_version: 1
name: {name}
type: llm
mode: measured
model: {{file: models/fake.gguf}}
device: {device}
{power}t0_ms: {{value: {t0}, source: {{hypothesis: a test value}}}}
prefill_tokens_per_s: {{value: 1000, source: {{hypothesis: a test value}}}}
decode_tokens_per_s: {{value: 100, source: {{hypothesis: a test value}}}}
"""

EXPERIMENT = """\
schema_version: 1
name: llm-edge
backend: ns3
scenario: {{ref: scenario-a, params: {{sim_time_s: 3}}}}
agents:
  - {{ref: llm-rapp, period_ms: 500, decision_ms: profile, llm_profile: fake-on-xeon,
     runs_on: mec}}
  - {{ref: llm-device, decision_ms: profile, llm_profile: fake-on-pi, runs_on: device}}
llm:
  models: [{{name: m, file: models/fake.gguf, url: "{url}"}}]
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


@pytest.fixture(scope="module")
def configs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The repository's configs, the two agents and their LLM profiles, and the registry."""
    root = tmp_path_factory.mktemp("llm-edge")
    folder = root / "configs"
    shutil.copytree(CONFIGS, folder)
    (folder / "agents" / "llm-rapp.yaml").write_text(
        "schema_version: 1\nname: llm-rapp\nkind: tests.llm_agent:LlmTestAgent\n"
    )
    (folder / "agents" / "llm-device.yaml").write_text(
        "schema_version: 1\nname: llm-device\nkind: tests.llm_agent:LlmTaskTestAgent\n"
    )
    profiles = folder / "profiles"
    (profiles / "fake-on-xeon.yaml").write_text(
        PROFILE.format(name="fake-on-xeon", device="xeon-e5645", power="", t0=400)
    )
    power = "power_w: {value: 6.0, source: {hypothesis: a test value}}\n"
    (profiles / "fake-on-pi.yaml").write_text(
        PROFILE.format(name="fake-on-pi", device="raspberry-pi-4-fp32", power=power, t0=62)
    )
    (root / "data").mkdir()
    (root / "data" / "registry.toml").write_text(
        f'["models/fake.gguf"]\nurl = "https://example.org/fake.gguf"\nsha256 = "{"b" * 64}"\n'
        'license = "CC0-1.0"\n'
    )
    return folder


def run(tmp_path: Path, ns3_path: Path, configs: Path, url: str, mode: str, *sets: str) -> Path:
    exp = configs / "experiments" / "llm-edge.yaml"
    exp.write_text(EXPERIMENT.format(url=url, cache=configs.parent / "cache" / "llm.jsonl"))
    resolved = load_experiment(exp, [*SHORT, *sets], configs_dir=configs)
    run_dir = run_experiment(resolved, ns3_path=ns3_path, output_root=tmp_path, llm_cache=mode)
    (summary,) = read(run_dir / SUMMARY.file)
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert summary["status"] == "ok", episode["error"]
    return run_dir


@pytest.fixture(scope="module")
def recorded(
    tmp_path_factory: pytest.TempPathFactory, tree: Path, configs: Path
) -> tuple[Path, Path]:
    """The run recorded against the fake server, and its replay with no server."""
    with fake_server() as server:
        first = run(tmp_path_factory.mktemp("record"), tree, configs, server.url, "record")
    again = run(tmp_path_factory.mktemp("replay"), tree, configs, server.url, "replay")
    return first, again


def ms(row: dict[str, str], column: str) -> float:
    return float(row[column])


def test_the_decision_time_is_the_queue_and_the_tokens(recorded: tuple[Path, Path]) -> None:
    run_dir = recorded[0] / "seed-0001"
    decisions = read(run_dir / DECISIONS.file)
    calls = [json.loads(x) for x in (run_dir / "llm_calls.jsonl").open()]
    asked = [d for d in decisions if d["calls"] != "0"]  # the rApp asks only once it sees UEs
    assert len(asked) == len(calls) > 0
    assert all(d["decision_ms"] == "0.000000" for d in decisions if d["calls"] == "0")
    assert {d["status"] for d in decisions} == {"ok"}
    t0 = {"mec": 400.0}
    for d, call in zip(asked, calls, strict=True):
        assert call["agent"] == d["agent"]
        n_in, n_out = call["usage"]["prompt_tokens"], call["usage"]["completion_tokens"]
        assert (int(d["n_in"]), int(d["n_out"]), d["calls"]) == (n_in, n_out, "1")
        assert ms(d, "t0_ms") == t0.get(d["node"], 62.0)
        assert ms(d, "prefill_ms") == pytest.approx(n_in, abs=1e-6)
        assert ms(d, "decode_ms") == pytest.approx(10 * n_out, abs=1e-6)
        parts = ms(d, "queue_ms") + ms(d, "t0_ms") + ms(d, "prefill_ms") + ms(d, "decode_ms")
        assert ms(d, "decision_ms") == pytest.approx(parts, abs=1e-6)
        assert ms(d, "end_ms") - ms(d, "t_enter_ms") == pytest.approx(ms(d, "decision_ms"))
        assert ms(d, "t_enter_ms") == ms(d, "t_dec_ms")  # no d_obs
    rapp = [d for d in decisions if d["agent"] == "llm-rapp"]
    device = [d for d in decisions if d["agent"] == "llm-device"]
    assert {d["node"] for d in rapp} == {"mec"}
    assert all(d["node"] == f"ue-{d['imsi']}" for d in device)
    assert len(device) == len(read(run_dir / TASKS.file))


def test_actions_and_tasks_take_effect_when_their_decision_ends(
    recorded: tuple[Path, Path],
) -> None:
    run_dir = recorded[0] / "seed-0001"
    decisions = {d["decision_id"]: d for d in read(run_dir / DECISIONS.file)}
    actions = read(run_dir / ACTIONS.file)
    splits = [a for a in actions if a["type"] == "SetLteSplit"]
    assert splits and {a["status"] for a in splits} <= {"applied", "episode_ended"}
    for a in splits:
        d = decisions[a["decision_id"]]
        assert float(a["decision_ms"]) == pytest.approx(ms(d, "decision_ms"), abs=1e-6)
        assert ms(a, "t_apply_ms") == pytest.approx(ms(d, "end_ms"), abs=1e-6)
        if a["status"] == "applied":
            assert a["t_applied_ms"] == a["t_apply_ms"]
    by_task = {d["task_id"]: d for d in decisions.values() if d["task_id"]}
    tasks = read(run_dir / TASKS.file)
    assert tasks and {t["target"] for t in tasks} == {"device", "mec"}
    for t in tasks:
        d = by_task[t["task_id"]]
        if t["leave_ms"]:
            assert ms(t, "leave_ms") == pytest.approx(ms(d, "end_ms"), abs=1e-6)
            assert ms(t, "decision_ms") == pytest.approx(ms(d, "decision_ms"), abs=1e-6)


def test_inferences_and_tasks_wait_for_each_other(recorded: tuple[Path, Path]) -> None:
    run_dir = recorded[0] / "seed-0001"
    decisions = read(run_dir / DECISIONS.file)
    tasks = read(run_dir / TASKS.file)
    # An inference waits for the UE's local task: its start is that task's end.
    local_ends = {(t["imsi"], t["end_ms"]) for t in tasks if t["target"] == "device"}
    waited = [d for d in decisions if d["imsi"] and ms(d, "queue_ms") > 0]
    assert waited and all((d["imsi"], d["start_ms"]) in local_ends for d in waited)
    # A task waits at the MEC while an rApp inference holds one of its two slots.
    inferences = [(ms(d, "start_ms"), ms(d, "end_ms")) for d in decisions if d["node"] == "mec"]
    at_mec = [t for t in tasks if t["target"] == "mec" and t["start_ms"]]
    held = [
        t
        for t in at_mec
        if ms(t, "queue_ms") > 0
        and any(s <= ms(t, "upload_end_ms") and ms(t, "start_ms") <= e for s, e in inferences)
    ]
    assert held
    state = [r for r in read(run_dir / "edge_state.csv") if r["node"] == "mec"]
    assert float(state[-1]["inference_energy_j"]) > 0


def test_a_replay_with_no_server_gives_the_same_files(recorded: tuple[Path, Path]) -> None:
    first, again = recorded
    files = sorted(
        p.relative_to(first) for p in first.rglob("*") if p.is_file() and "ns3" not in p.parts
    )
    assert files == sorted(
        p.relative_to(again) for p in again.rglob("*") if p.is_file() and "ns3" not in p.parts
    )
    for name in files:
        if name.name not in ("manifest.json", "episode.json"):
            assert comparable(first / name) == comparable(again / name), name
    (a,), (b,) = read(first / SUMMARY.file), read(again / SUMMARY.file)
    assert a["kpm_sha256"] == b["kpm_sha256"]


def test_with_d_obs_each_inference_enters_its_node_late(
    tmp_path: Path, ns3_path: Path, configs: Path
) -> None:
    with fake_server() as server:
        run_dir = run(
            tmp_path,
            ns3_path,
            configs,
            server.url,
            "record",
            "agents.0.params={act: false}",  # an rApp on a node sends no late SetLteSplit
            "degradations=[{ref: obs-delay, params: {delay_ms: 10}}]",
        )
    decisions = read(run_dir / "seed-0001" / DECISIONS.file)
    assert {d["agent"] for d in decisions} == {"llm-rapp", "llm-device"}
    for d in decisions:
        assert ms(d, "t_enter_ms") == pytest.approx(ms(d, "t_dec_ms") + 10, abs=1e-6)
        assert ms(d, "start_ms") >= ms(d, "t_enter_ms")
    by_task = {d["task_id"]: d for d in decisions if d["task_id"]}
    for t in read(run_dir / "seed-0001" / TASKS.file):
        if t["leave_ms"]:
            d = by_task[t["task_id"]]
            assert ms(t, "leave_ms") == pytest.approx(ms(d, "end_ms"), abs=1e-6)
            assert ms(t, "leave_ms") >= ms(t, "arrival_ms") + 10 + 100 - 1e-6
