# SPDX-License-Identifier: GPL-2.0-or-later
"""Against the real LLM servers of docker/compose.yaml: record, record again, replay;
and Δ of each decision from the real tokens, on the author's measured profiles.

Not in CI (marker ``llm``). Start the servers, then run the test::

    uv run deltasim data fetch models/Qwen3-1.7B-Q4_K_M.gguf models/Qwen3-8B-Q4_K_M.gguf
    docker compose -f docker/compose.yaml up -d --wait llm-agent llm-shadow
    uv run pytest -m llm

From a container of the compose network, point the test at the servers by
name: DELTASIM_LLM_AGENT_URL=http://llm-agent:8080 and
DELTASIM_LLM_SHADOW_URL=http://llm-shadow:8080 (the defaults are the host's
127.0.0.1:8081 and :8082).
"""

from __future__ import annotations

import csv
import json
import os
import shutil
from pathlib import Path

import pytest

from deltasim.cli import main
from deltasim.llm import ChatClient, LlmServerError
from tests.conftest import CONFIGS, REPO
from tests.integration.test_llm_record_replay import RECORDING, comparable

pytestmark = pytest.mark.llm

AGENT_URL = os.environ.get("DELTASIM_LLM_AGENT_URL", "http://127.0.0.1:8081")
SHADOW_URL = os.environ.get("DELTASIM_LLM_SHADOW_URL", "http://127.0.0.1:8082")


@pytest.fixture(scope="module", autouse=True)
def servers() -> None:
    for url in (AGENT_URL, SHADOW_URL):
        try:
            ChatClient(timeout_s=10).models(url)
        except LlmServerError as exc:
            pytest.fail(f"{exc}\n(-m llm needs both LLM servers)")


MEASURED = {"small": "qwen3-1-7b-ryzen-5-5500", "large": "qwen3-8b-ryzen-5-5500"}
"""The LLM profiles of the author's machine, by agent."""


def write_configs(tmp_path: Path, cache: Path, timing: str = "") -> Path:
    """``timing``: what each agent entry adds, with ``{profile}`` for its LLM profile."""
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents", "profiles"):
        (configs / sub).mkdir(parents=True)
    shutil.copy(CONFIGS / "scenarios" / "scenario-a.yaml", configs / "scenarios")
    for name in (*MEASURED.values(), "ryzen-5-5500"):
        shutil.copy(CONFIGS / "profiles" / f"{name}.yaml", configs / "profiles")
    for name, model in (("small", "qwen3-1.7b"), ("large", "qwen3-8b")):
        (configs / "agents" / f"{name}.yaml").write_text(
            f"schema_version: 1\nname: {name}\nkind: tests.llm_agent:LlmTestAgent\n"
            f"params: {{model: {model}}}\n"
        )
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", tmp_path / "data")
    exp = configs / "experiments" / "llm-real.yaml"
    exp.write_text(
        f"""\
schema_version: 1
name: llm-real
backend: replay
replay: {{run: {RECORDING}}}
scenario: {{ref: scenario-a, params: {{sim_time_s: 1}}}}
agents:
  - {{ref: small{timing.format(profile=MEASURED["small"])}}}
  - {{ref: large{timing.format(profile=MEASURED["large"])}}}
llm:
  models:
    - {{name: qwen3-1.7b, file: models/Qwen3-1.7B-Q4_K_M.gguf, url: "{AGENT_URL}"}}
    - {{name: qwen3-8b, file: models/Qwen3-8B-Q4_K_M.gguf, url: "{SHADOW_URL}"}}
  cache: {cache}
seeds: [1]
output: {{root: {tmp_path / "runs"}}}
"""
    )
    return exp


def run(exp: Path, *args: str) -> Path:
    runs = exp.parents[2] / "runs" / "llm-real"
    before = set(runs.glob("*"))
    assert main(["run", str(exp), *args]) == 0
    (run_dir,) = set(runs.glob("*")) - before
    return run_dir


def calls(run_dir: Path) -> list[dict]:
    return [json.loads(x) for x in (run_dir / "seed-0001" / "llm_calls.jsonl").open()]


def test_real_servers_record_and_replay(tmp_path: Path) -> None:
    first = write_configs(tmp_path / "a", tmp_path / "a.jsonl")
    second = write_configs(tmp_path / "b", tmp_path / "b.jsonl")
    recorded = run(first, "--llm-cache", "record")
    again = run(second, "--llm-cache", "record")  # a new cache: every answer asked again
    replayed = run(first)

    one, two, three = calls(recorded), calls(again), calls(replayed)
    assert len(one) == 18  # 9 decisions with UEs in 1 s, one call per agent each
    assert {c["model"] for c in one} == {"qwen3-1.7b", "qwen3-8b"}
    assert all(c["cache"] == "miss" for c in one + two)
    assert all(c["cache"] == "hit" for c in three)
    # The same server build gives the same answer to the same request, whatever it
    # answered before: no request reuses the prompt of the one before it.
    assert [c["content"] for c in one] == [c["content"] for c in two]
    assert [c["usage"]["completion_tokens"] for c in one] == [
        c["usage"]["completion_tokens"] for c in two
    ]
    for c in one + two:
        assert c["server_timings"]["cache_n"] == 0
        assert c["server_timings"]["prompt_n"] == c["usage"]["prompt_tokens"]
    for c in one:
        assert c["usage"]["prompt_tokens"] > c["usage"]["completion_tokens"] > 0
        assert c["invalid"] is None or c["invalid"] == "length"

    for name in ("seed-0001/actions.csv", "seed-0001/llm_calls.jsonl", "summary.csv"):
        assert comparable(recorded / name) == comparable(replayed / name), name
    manifest = json.loads((recorded / "manifest.json").read_text())
    served = {m["name"]: m["served"] for m in manifest["llm"]["models"]}
    assert served == {
        "qwen3-1.7b": ["/models/Qwen3-1.7B-Q4_K_M.gguf"],
        "qwen3-8b": ["/models/Qwen3-8B-Q4_K_M.gguf"],
    }
    entry = json.loads((tmp_path / "a.jsonl").read_text().splitlines()[0])
    assert entry["response"]["system_fingerprint"] == "b13597-cbaade73f"


def test_real_tokens_give_the_measured_decision_time(tmp_path: Path) -> None:
    """Each agent decides at step 1: Δ = t_0 + n_in/r_p + n_out/r_d.

    With the 8B model a decision takes about 4 s, longer than the period of
    1 s: in 3 s, the agent is still deciding at its steps 11 and 21, which it
    skips (status busy), asking nothing (ADR-0003, decision 2). The 1.7B
    model may finish within the period, and then decides at those steps.
    """
    timing = ", period_ms: 1000, decision_ms: profile, llm_profile: {profile}"
    exp = write_configs(tmp_path, tmp_path / "c.jsonl", timing)
    longer = ("--set", "scenario.params.sim_time_s=3")
    run_dir = run(exp, "--llm-cache", "record", *longer)
    with (run_dir / "seed-0001" / "decisions.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    large = [(d["k"], d["status"]) for d in rows if d["agent"] == "large"]
    assert large == [("1", "ok"), ("11", "busy"), ("21", "busy")]
    for name in ("small", "large"):
        end = None
        for d in (d for d in rows if d["agent"] == name):
            if d["status"] == "busy":
                assert end is not None and float(d["t_enter_ms"]) < end
            else:
                end = float(d["end_ms"])
    decisions = [d for d in rows if d["calls"] == "1"]
    lines = calls(run_dir)
    assert [d["agent"] for d in decisions] == [c["agent"] for c in lines]
    assert [d["agent"] for d in decisions if d["k"] == "1"] == ["small", "large"]
    rates = {"small": (1.722, 224.0, 27.81), "large": (1.659, 49.34, 6.945)}
    for d, c in zip(decisions, lines, strict=True):
        t0, r_p, r_d = rates[d["agent"]]
        n_in, n_out = c["usage"]["prompt_tokens"], c["usage"]["completion_tokens"]
        expected = t0 + 1000 * n_in / r_p + 1000 * n_out / r_d
        assert float(d["decision_ms"]) == pytest.approx(expected, abs=1e-5)
        assert (d["node"], d["queue_ms"]) == ("", "0.000000")
        fitted = 128 <= n_in <= 512 and 16 <= n_out <= 128
        assert d["outside_fit"] == str(not fitted).lower()
    with (run_dir / "summary.csv").open() as fh:
        (summary,) = list(csv.DictReader(fh))
    assert int(summary["skipped_steps"]) == len([d for d in rows if d["status"] == "busy"])
    replayed = run(exp, *longer)
    for name in ("seed-0001/decisions.csv", "seed-0001/actions.csv", "summary.csv"):
        assert comparable(run_dir / name) == comparable(replayed / name), name


def rapp_experiment(cache: Path, root: Path) -> str:
    """The example's rApp on the replay of 7 s, against the real servers."""
    return f"""\
schema_version: 1
name: llm-real
backend: replay
replay: {{run: {RECORDING}}}
scenario: {{ref: scenario-a, params: {{sim_time_s: 7}}}}
agents:
  - ref: llm-rapp-split
    period_ms: 2000
    llm_profile: {MEASURED["small"]}
    shadows: [{{use: observation}}, {{use: model, model: qwen3-8b}}]
llm:
  models:
    - {{name: qwen3-1.7b, file: models/Qwen3-1.7B-Q4_K_M.gguf, url: "{AGENT_URL}"}}
    - {{name: qwen3-8b, file: models/Qwen3-8B-Q4_K_M.gguf, url: "{SHADOW_URL}"}}
  cache: {cache}
seeds: [1]
output: {{root: {root}}}
"""


def test_the_llm_rapp_and_its_shadows(tmp_path: Path) -> None:
    """The rApp of the example, with its prompt and both shadows, on the replay of 7 s.

    It decides every 2 s, each decision taking about 3 s on the Ryzen profile:
    at steps 1 and 41, skipping 21 and 61. The observation shadow of the first
    asks at the step of its t_apply; the second takes effect after the end of
    the episode, so its observation shadow asks nothing. Every question is
    within the fit of the profile.
    """
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", tmp_path / "data")
    exp = configs / "experiments" / "llm-real.yaml"
    exp.write_text(rapp_experiment(tmp_path / "rapp.jsonl", tmp_path / "runs"))
    recorded = run(exp, "--llm-cache", "record")
    replayed = run(exp)
    episode = recorded / "seed-0001"
    with (episode / "decisions.csv").open() as fh:
        decisions = list(csv.DictReader(fh))
    assert [(d["k"], d["status"]) for d in decisions] == [
        ("1", "ok"),
        ("21", "busy"),
        ("41", "ok"),
        ("61", "busy"),
    ]
    asked = [d for d in decisions if d["status"] == "ok"]
    assert [d["outside_fit"] for d in asked] == ["false", "false"]
    with (episode / "shadows.csv").open() as fh:
        shadows = list(csv.DictReader(fh))
    assert [(s["decision_id"], s["shadow"]) for s in shadows] == [
        (d["decision_id"], f"llm-rapp-split/{use}")
        for d in asked
        for use in ("observation", "model")
    ]
    lines = calls(recorded)
    for d, observation, model in zip(asked, shadows[::2], shadows[1::2], strict=True):
        t_apply = float(d["end_ms"])  # no action delay
        if t_apply >= 7000:
            assert (observation["status"], observation["t_obs_ms"]) == ("episode_ended", "")
        else:
            k = int((t_apply - 5) // 100)
            assert (observation["status"], observation["t_obs_ms"]) == ("ok", f"{100 * k}.000000")
            (call,) = [c for c in lines if c["agent"] == "llm-rapp-split/observation"]
            assert call["step"] == k and call["model"] == "qwen3-1.7b"
        assert (model["status"], model["t_obs_ms"], model["model"]) == (
            "ok",
            d["t_obs_ms"],
            "qwen3-8b",
        )
    assert shadows[2]["status"] == "episode_ended"  # decision 41 ends after 7 s
    agent = [c for c in lines if c["agent"] == "llm-rapp-split"]
    big = [c for c in lines if c["agent"] == "llm-rapp-split/model"]
    assert [c["messages"] for c in agent] == [c["messages"] for c in big]
    assert {c["model"] for c in big} == {"qwen3-8b"}
    for c in lines:
        assert c["server_timings"]["cache_n"] == 0
        assert c["usage"]["prompt_tokens"] > c["usage"]["completion_tokens"] > 0
    for name in ("seed-0001/shadows.csv", "seed-0001/llm_calls.jsonl", "summary.csv"):
        assert comparable(recorded / name) == comparable(replayed / name), name
    assert all(c["cache"] == "hit" for c in calls(replayed))
