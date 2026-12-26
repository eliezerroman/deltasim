# SPDX-License-Identifier: GPL-2.0-or-later
"""Real answers of llama.cpp (build b13597, Qwen3-1.7B and Qwen3-8B), kept as a fixture.

tests/fixtures/llm/qwen3-real.jsonl holds four entries recorded by
tests/integration/test_llm_servers.py on 2026-12-26, every request with
cache_prompt: false: the first decision and the seventh of tests.llm_agent,
for each model.
"""

from __future__ import annotations

import json

from deltasim.llm import LlmAnswer, LlmCache, request_key
from deltasim.llm.service import build_request
from tests.conftest import FIXTURES
from tests.llm_agent import FRACTIONS, SCHEMA

CACHE = FIXTURES / "llm" / "qwen3-real.jsonl"
SHA = {
    "qwen3-1.7b": "d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5",
    "qwen3-8b": "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785",
}


def entries() -> list[dict]:
    return [json.loads(line) for line in CACHE.read_text(encoding="utf-8").splitlines()]


def test_every_stored_key_is_the_key_of_its_request() -> None:
    for entry in entries():
        assert entry["model_sha256"] == SHA[entry["model"]]
        assert request_key(entry["model_sha256"], entry["request"]) == entry["key"]


def test_the_agent_builds_the_request_that_was_recorded() -> None:
    first = entries()[0]
    body = build_request(
        "qwen3-1.7b",
        [
            {"role": "system", "content": "t=100 ms, UEs [1, 2, 3, 4, 5, 6]"},
            {"role": "user", "content": f"TARGET {FRACTIONS}"},
        ],
        seed=100_001,
        max_tokens=32,
        schema=SCHEMA,
        sampling={"temperature": 0.7},
        extra={"chat_template_kwargs": {"enable_thinking": False}},
    )
    assert body == first["request"]
    assert LlmCache(CACHE, "replay").lookup(request_key(SHA["qwen3-1.7b"], body)) == first


def test_real_answers_are_valid_and_carry_usage_and_timings() -> None:
    for entry in entries():
        response = entry["response"]
        answer = LlmAnswer.from_response(entry["model"], entry["key"], response, True, True)
        assert answer.invalid is None and answer.finish_reason == "stop"
        assert answer.data["target"] in FRACTIONS.split(",")
        # prompt_n counts only what the server processed; cache_n, what its slot reused
        timings = response["timings"]
        assert answer.prompt_tokens == timings["prompt_n"] + timings["cache_n"]
        assert answer.completion_tokens == response["timings"]["predicted_n"]
        assert response["system_fingerprint"] == "b13597-cbaade73f"
        assert response["model"].endswith(".gguf")
    # cache_prompt: false, so no request reused the prompt of the one before it
    cached = [e["response"]["usage"]["prompt_tokens_details"]["cached_tokens"] for e in entries()]
    assert cached == [0, 0, 0, 0]
    assert all(e["response"]["timings"]["cache_n"] == 0 for e in entries())
