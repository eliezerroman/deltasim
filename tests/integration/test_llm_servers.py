# SPDX-License-Identifier: GPL-2.0-or-later
"""Against the real LLM servers of docker/compose.yaml: record, record again, replay.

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


def write_configs(tmp_path: Path, cache: Path) -> Path:
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents"):
        (configs / sub).mkdir(parents=True)
    shutil.copy(CONFIGS / "scenarios" / "scenario-a.yaml", configs / "scenarios")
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
agents: [{{ref: small}}, {{ref: large}}]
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
