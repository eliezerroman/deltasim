# SPDX-License-Identifier: GPL-2.0-or-later
"""A run that asks an LLM, recorded against a server and replayed without one.

The replay backend delivers the reference recording, so this runs in CI
without ns-3; the fake server of tests/llm_server.py stands for llama.cpp.
Every output of the replay must equal the recording's, except the wall times
and whether each answer came from the cache (ADR-0003, G3.2).
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest

from deltasim.cli import main
from tests.conftest import CONFIGS, REPO
from tests.llm_server import fake_server

RECORDING = REPO / "data" / "recordings" / "scenario-a-noop"
WALL_COLUMNS = {"wall_time_s", "wall_per_sim_s", "wall_backend_s", "wall_agents_s", "wall_ms"}
CACHE_COLUMNS = {"cache_hits", "cache_misses", "llm_cache_hits", "llm_cache_misses"}
"""Columns of the CSV files that differ between a recording and its replay, with the walls."""
DIFFER = {
    "cache",
    "wall_ms",
    "wall_time_s",
    "wall_per_sim_s",
    "wall_task_decisions_s",
    "llm",
    "llm_cache_hits",
    "llm_cache_misses",
}
"""Fields of the JSON files that differ between a recording and its replay."""


PROFILE = """\
schema_version: 1
name: fake-on-pi
type: llm
mode: measured
description: Test profile of the fake model, with round rates.
model: {file: models/fake.gguf}
device: raspberry-pi-4-fp32
power_w: {value: 6.0, source: {hypothesis: a test value}}
t0_ms: {value: 2.0, source: {hypothesis: a test value}}
prefill_tokens_per_s: {value: 1000.0, source: {hypothesis: a test value}}
decode_tokens_per_s: {value: 100.0, source: {hypothesis: a test value}}
fitted_n_in: [10, 100]
fitted_n_out: [1, 10]
"""
"""A measured profile of the fake model: a call of n_in and n_out tokens takes
2 + n_in + 10·n_out ms."""


SLOW = (
    PROFILE.replace("name: fake-on-pi", "name: fake-slow-on-pi")
    .replace("prefill_tokens_per_s: {value: 1000.0", "prefill_tokens_per_s: {value: 100.0")
    .replace("decode_tokens_per_s: {value: 100.0", "decode_tokens_per_s: {value: 10.0")
    .replace("fitted_n_in: [10, 100]\nfitted_n_out: [1, 10]\n", "")
)
"""Ten times slower: a call takes 2 + 10·n_in + 100·n_out ms, longer than a 100 ms period."""


def write_configs(tmp_path: Path, url: str, agent: str = "{ref: llm-test}") -> Path:
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents", "profiles"):
        (configs / sub).mkdir(parents=True)
    (configs / "profiles" / "fake-on-pi.yaml").write_text(PROFILE)
    (configs / "profiles" / "fake-slow-on-pi.yaml").write_text(SLOW)
    device = (CONFIGS / "profiles" / "raspberry-pi-4-fp32.yaml").read_text()
    (configs / "profiles" / "raspberry-pi-4-fp32.yaml").write_text(device)
    scenario = (CONFIGS / "scenarios" / "scenario-a.yaml").read_text()
    (configs / "scenarios" / "scenario-a.yaml").write_text(scenario)
    (configs / "agents" / "llm-test.yaml").write_text(
        "schema_version: 1\nname: llm-test\nkind: tests.llm_agent:LlmTestAgent\n"
    )
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "registry.toml").write_text(
        f'["models/fake.gguf"]\nurl = "https://example.org/fake.gguf"\nsha256 = "{"b" * 64}"\n'
        'license = "CC0-1.0"\n'
    )
    exp = configs / "experiments" / "llm-test.yaml"
    exp.write_text(
        f"""\
schema_version: 1
name: llm-test
backend: replay
replay: {{run: {RECORDING}}}
scenario: {{ref: scenario-a, params: {{sim_time_s: 3}}}}
agents: [{agent}]
llm:
  models: [{{name: m, file: models/fake.gguf, url: "{url}"}}]
  cache: {tmp_path / "cache" / "llm.jsonl"}
seeds: [1]
output: {{root: {tmp_path / "runs"}}}
"""
    )
    return exp


def run(exp: Path, *args: str) -> Path:
    before = set((exp.parents[2] / "runs" / "llm-test").glob("*"))
    assert main(["run", str(exp), *args]) == 0
    (run_dir,) = set((exp.parents[2] / "runs" / "llm-test").glob("*")) - before
    return run_dir


def assert_same(recorded: Path, replayed: Path) -> None:
    files = sorted(p.relative_to(recorded) for p in recorded.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(replayed) for p in replayed.rglob("*") if p.is_file())
    for name in files:
        if name.name != "manifest.json":
            assert comparable(recorded / name) == comparable(replayed / name), name
    assert (recorded / "config.resolved.yaml").read_text() == (
        replayed / "config.resolved.yaml"
    ).read_text()


def comparable(path: Path) -> Any:
    """The file's content without what differs between a recording and its replay."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".csv":
        rows = list(csv.DictReader(io.StringIO(text)))
        return [{k: v for k, v in r.items() if k not in WALL_COLUMNS | CACHE_COLUMNS} for r in rows]
    if path.suffix == ".jsonl":
        lines = [json.loads(line) for line in text.splitlines()]
        return [{k: v for k, v in line.items() if k not in DIFFER} for line in lines]
    if path.suffix == ".json":
        return {k: v for k, v in json.loads(text).items() if k not in DIFFER}
    return text


def test_a_replay_reproduces_the_recording(tmp_path: Path) -> None:
    with fake_server() as server:
        exp = write_configs(tmp_path, server.url)
        recorded = run(exp, "--llm-cache", "record")
        calls = server.chats
        again = run(exp, "--llm-cache", "record")
        assert server.chats == calls  # the second recording found every answer
    assert calls == 29  # one per decision with UEs in 3 s of the recording
    replayed = run(exp)  # --llm-cache replay is the default; no server now

    assert (recorded / "seed-0001" / "llm_calls.jsonl").is_file()
    assert_same(recorded, replayed)

    lines = [json.loads(x) for x in (recorded / "seed-0001" / "llm_calls.jsonl").open()]
    assert [x["cache"] for x in lines] == ["miss"] * calls
    assert [x["invalid"] for x in lines].count("length") == calls // 7
    assert {
        x["cache"] for x in map(json.loads, (replayed / "seed-0001/llm_calls.jsonl").open())
    } == {"hit"}

    rec, rep, second = (
        json.loads((d / "manifest.json").read_text()) for d in (recorded, again, replayed)
    )
    assert rec["config_sha256"] == rep["config_sha256"] == second["config_sha256"]
    assert rec["llm"]["cache_mode"] == "record" and second["llm"]["cache_mode"] == "replay"
    assert (rec["llm"]["cache_misses"], rep["llm"]["cache_hits"], second["llm"]["cache_hits"]) == (
        calls,
        calls,
        calls,
    )
    assert rec["llm"]["cache"]["start"] is None
    assert (
        second["llm"]["cache"]["start"]
        == second["llm"]["cache"]["end"]
        == rec["llm"]["cache"]["end"]
    )
    assert rec["llm"]["models"][0]["served"] == ["/models/fake.gguf"]
    episode = json.loads((recorded / "seed-0001" / "episode.json").read_text())
    assert episode["llm"] == {"calls": calls, "cache_hits": 0, "cache_misses": calls}


def test_a_replay_miss_fails_the_episode_and_names_the_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with fake_server() as server:
        exp = write_configs(tmp_path, server.url)
        run(exp, "--llm-cache", "record", "--set", "scenario.params.sim_time_s=1")
    assert main(["run", str(exp)]) == 1  # 3 s now: the answers after 1 s are missing
    err = capsys.readouterr().err
    assert "CacheMiss" in err and "no answer for agent 'llm-test' at step 10 (t=1000 ms)" in err


def test_run_errors_before_anything_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exp = write_configs(tmp_path, "http://127.0.0.1:9")
    assert main(["run", str(exp)]) == 2
    assert "does not exist; record it first with --llm-cache record" in capsys.readouterr().err
    assert main(["run", str(exp), "--llm-cache", "record"]) == 2
    assert "--llm-cache record needs every LLM server" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()
    f0 = CONFIGS / "experiments" / "f0-noop.yaml"
    assert main(["run", str(f0), "--llm-cache", "record"]) == 2
    assert "has no llm section, so it asks no LLM" in capsys.readouterr().err


def test_validate_shows_the_models_and_the_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exp = write_configs(tmp_path, "http://127.0.0.1:9")
    assert main(["validate", str(exp)]) == 0
    out = capsys.readouterr().out
    assert "  m: models/fake.gguf (SHA-256 bbbbbbbbbbbb...) at http://127.0.0.1:9" in out
    assert "llm.jsonl, not recorded yet (record it with --llm-cache record)" in out


def test_an_agent_without_llm_section_gets_a_clear_error(tmp_path: Path) -> None:
    from tests.llm_agent import LlmTestAgent

    with pytest.raises(RuntimeError, match="asks an LLM, but the experiment has no llm section"):
        _ = LlmTestAgent("x", {}).llm


def test_the_decision_time_comes_from_the_tokens_and_replays(tmp_path: Path) -> None:
    """decision_ms: profile without runs_on: Δ = Σ(t_0 + n_in/r_p + n_out/r_d), no queue."""
    agent = "{ref: llm-test, period_ms: 300, decision_ms: profile, llm_profile: fake-on-pi}"
    with fake_server() as server:
        exp = write_configs(tmp_path, server.url, agent)
        recorded = run(exp, "--llm-cache", "record")
    replayed = run(exp)
    assert_same(recorded, replayed)

    with (recorded / "seed-0001" / "decisions.csv").open() as fh:
        decisions = list(csv.DictReader(fh))
    lines = [json.loads(x) for x in (recorded / "seed-0001" / "llm_calls.jsonl").open()]
    asked = [d for d in decisions if d["calls"] == "1"]
    assert len(asked) == len(lines) > 0
    for d, call in zip(asked, lines, strict=True):
        n_in, n_out = call["usage"]["prompt_tokens"], call["usage"]["completion_tokens"]
        assert (int(d["n_in"]), int(d["n_out"])) == (n_in, n_out)
        assert float(d["decision_ms"]) == pytest.approx(2 + n_in + 10 * n_out, abs=1e-6)
        assert (d["node"], d["queue_ms"], d["t_enter_ms"]) == ("", "0.000000", d["t_dec_ms"])
        assert float(d["energy_j"]) == pytest.approx((6.0 - 2.643) * float(d["decision_ms"]) / 1000)
    # each action carries the Δ of its decision
    with (recorded / "seed-0001" / "actions.csv").open() as fh:
        actions = list(csv.DictReader(fh))
    by_id = {d["decision_id"]: d for d in decisions}
    assert actions and all(
        float(a["decision_ms"]) == pytest.approx(float(by_id[a["decision_id"]]["decision_ms"]))
        for a in actions
    )
    with (recorded / "summary.csv").open() as fh:
        (summary,) = list(csv.DictReader(fh))
    assert int(summary["decisions"]) == len(decisions)
    assert summary["llm_cache_misses"] == str(len(lines))
    manifest = json.loads((recorded / "manifest.json").read_text())
    assert list(manifest["llm"]["profiles"]) == ["fake-on-pi"]


def test_a_busy_agent_skips_steps_and_replays(tmp_path: Path) -> None:
    """Δ longer than the period: the steps that come while the agent decides are skipped."""
    agent = "{ref: llm-test, decision_ms: profile, llm_profile: fake-slow-on-pi}"
    with fake_server() as server:
        exp = write_configs(tmp_path, server.url, agent)
        recorded = run(exp, "--llm-cache", "record")
    replayed = run(exp)
    assert_same(recorded, replayed)

    with (recorded / "seed-0001" / "decisions.csv").open() as fh:
        decisions = list(csv.DictReader(fh))
    busy = [d for d in decisions if d["status"] == "busy"]
    decided = [d for d in decisions if d["status"] != "busy"]
    assert busy and decided
    assert [int(d["k"]) for d in decisions] == list(range(1, len(decisions) + 1))  # every step
    last = None
    for d in decisions:
        if d["status"] == "busy":
            assert last is not None and float(d["t_enter_ms"]) < float(last["end_ms"])
            assert d["reason"].startswith(f"busy with decision {last['decision_id']} at step ")
            assert (d["calls"], d["actions"], d["end_ms"], d["agent_wait_ms"]) == ("0", "0", "", "")
        else:
            if last is not None:  # free again: it decides at its next step
                assert float(d["t_enter_ms"]) >= float(last["end_ms"])
            assert float(d["decision_ms"]) > 100 and d["calls"] == "1"
            last = d
    lines = [json.loads(x) for x in (recorded / "seed-0001" / "llm_calls.jsonl").open()]
    assert len(lines) == len(decided)  # a skipped step asks nothing
    with (recorded / "summary.csv").open() as fh:
        (summary,) = list(csv.DictReader(fh))
    assert (summary["decisions"], summary["skipped_steps"]) == (str(len(decided)), str(len(busy)))
    assert summary["invalid_answers"] == "0"
