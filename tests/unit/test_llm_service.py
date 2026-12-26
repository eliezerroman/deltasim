# SPDX-License-Identifier: GPL-2.0-or-later
"""The service of one run: record asks the servers, replay never does, every call is logged."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from deltasim.config.llm import ResolvedLlm, ResolvedLlmModel
from deltasim.llm import CacheFileError, CacheMiss, ChatClient, Llm, LlmServerError
from deltasim.llm.service import describe_cache
from deltasim.outputs.schema import LLM_CALLS
from tests.llm_server import FakeServer, fake_server

SHA = "a" * 64
SCHEMA = {"type": "object", "properties": {"target": {"type": "string"}}}


class NoClient(ChatClient):
    """A replay must never reach a server."""

    def chat(self, url: str, body: Any) -> Any:
        raise AssertionError("replay asked a server")

    def models(self, url: str) -> list[str]:
        raise AssertionError("replay asked a server")


def spec(tmp_path: Path, url: str = "http://127.0.0.1:9", **kw: Any) -> ResolvedLlm:
    model = ResolvedLlmModel(name="m", file="models/fake.gguf", sha256=SHA, url=url)
    return ResolvedLlm(models=[model], cache=tmp_path / "cache.jsonl", **kw)


def ask(llm: Llm, user: str, agent: str = "a", seed: int = 1) -> Any:
    return llm.for_agent(agent).chat(
        "m",
        [{"role": "user", "content": user}],
        seed=seed,
        max_tokens=32,
        schema=SCHEMA,
        sampling={"temperature": 0.7},
        extra={"chat_template_kwargs": {"enable_thinking": False}},
    )


def record(tmp_path: Path, server: FakeServer) -> Llm:
    return Llm(spec(tmp_path, server.url), "record")


def test_record_asks_once_then_replay_reads(tmp_path: Path) -> None:
    with fake_server() as server:
        llm = record(tmp_path, server)
        first = ask(llm, "TARGET mec,cloud", seed=3)
        again = ask(llm, "TARGET mec,cloud", seed=3)
        assert server.chats == 1
    assert (first.from_cache, again.from_cache) == (False, True)
    assert first.data == again.data == {"target": "cloud"}
    assert (llm.calls, llm.hits, llm.misses) == (2, 1, 1)
    replay = Llm(spec(tmp_path), "replay", client=NoClient())
    answer = ask(replay, "TARGET mec,cloud", seed=3)
    assert answer.from_cache and answer.response == first.response and answer.key == first.key


def test_the_stored_entry_has_the_request_as_sent(tmp_path: Path) -> None:
    with fake_server() as server:
        ask(record(tmp_path, server), "hi")
        sent = server.requests[0]
    (line,) = (tmp_path / "cache.jsonl").read_text().splitlines()
    entry = json.loads(line)
    assert entry["request"] == sent
    assert sent["model"] == "m" and sent["chat_template_kwargs"] == {"enable_thinking": False}
    assert (entry["v"], entry["model"], entry["model_sha256"]) == (1, "m", SHA)
    assert entry["response"]["choices"][0]["message"]["content"] == '{"echo": "hi", "seed": 1}'
    assert set(entry) == {
        "key", "v", "model", "model_sha256", "request", "response", "wall_ms", "recorded_utc"
    }  # fmt: skip


def test_a_replay_miss_names_the_agent_the_step_and_the_key(tmp_path: Path) -> None:
    with fake_server() as server:
        ask(record(tmp_path, server), "hi")
    replay = Llm(spec(tmp_path), "replay", client=NoClient())
    replay.at(step=12, t_ms=1200.0)
    with pytest.raises(CacheMiss) as info:
        ask(replay, "something else", agent="rapp")
    message = str(info.value)
    assert "no answer for agent 'rapp' at step 12 (t=1200 ms), model 'm', key " in message
    assert "--llm-cache record" in message
    replay.at(step=3, t_ms=250.5, task_id=17)
    with pytest.raises(CacheMiss, match=r"at step 3 \(t=250.5 ms, task 17\)"):
        ask(replay, "and another")


def test_replay_needs_the_cache_file(tmp_path: Path) -> None:
    with pytest.raises(CacheFileError, match="does not exist; record it first"):
        Llm(spec(tmp_path), "replay", client=NoClient())


def test_record_checks_the_servers_first(tmp_path: Path) -> None:
    with (
        fake_server(model_ids=["/models/other.gguf"]) as server,
        pytest.raises(LlmServerError) as info,
    ):
        record(tmp_path, server)
    message = str(info.value)
    assert "llm.models.0 ('m'): the server at" in message
    assert "runs /models/other.gguf, not fake.gguf" in message
    assert "point llm.models.0.url at the server of that file" in message
    assert "docs/how-to/record-llm-answers.md" in message
    assert not (tmp_path / "cache.jsonl").exists()  # nothing written before the check


def test_record_needs_every_server_to_answer(tmp_path: Path) -> None:
    with pytest.raises(LlmServerError, match=r"llm.models.0 \('m'\): .*cannot connect"):
        Llm(spec(tmp_path, "http://127.0.0.1:9"), "record")


def test_a_server_that_serves_the_model_by_name_is_accepted(tmp_path: Path) -> None:
    with fake_server(model_ids=["m"]) as server:
        assert record(tmp_path, server).served == {"m": ["m"]}


def test_a_server_failure_while_recording_stops_and_keeps_the_cache(tmp_path: Path) -> None:
    with fake_server() as server:
        llm = record(tmp_path, server)
        ask(llm, "one")
        server.status = 503
        with pytest.raises(LlmServerError, match="HTTP 503"):
            ask(llm, "two")
    assert len((tmp_path / "cache.jsonl").read_text().splitlines()) == 1


def test_an_unknown_model_is_refused(tmp_path: Path) -> None:
    with fake_server() as server:
        llm = record(tmp_path, server)
        with pytest.raises(ValueError, match=r"model 'x', which is not in llm.models \(m\)"):
            llm.for_agent("a").chat("x", [{"role": "user", "content": "y"}], seed=1, max_tokens=8)
        assert llm.for_agent("a").models == ["m"]


def test_every_call_is_a_line_of_llm_calls(tmp_path: Path) -> None:
    calls = tmp_path / "llm_calls.jsonl"
    with fake_server() as server:
        llm = record(tmp_path, server)
        llm.begin_episode(calls)
        llm.at(step=4, t_ms=400.0)
        ask(llm, "hi", agent="rapp")
        ask(llm, "hi", agent="rapp")
        llm.at(step=5, t_ms=512.25, task_id=9)
        ask(llm, "CUT", agent="device")
        ask(llm, "NOT JSON", agent="device")
        counts = llm.end_episode()
    assert counts == {"calls": 4, "cache_hits": 1, "cache_misses": 3}
    lines = [json.loads(line) for line in calls.read_text().splitlines()]
    assert all(list(line) == LLM_CALLS.header for line in lines)
    assert [(c["step"], c["t_ms"], c["task_id"], c["agent"]) for c in lines] == [
        (4, 400.0, None, "rapp"),
        (4, 400.0, None, "rapp"),
        (5, 512.25, 9, "device"),
        (5, 512.25, 9, "device"),
    ]
    assert [c["cache"] for c in lines] == ["miss", "hit", "miss", "miss"]
    assert [c["invalid"] for c in lines] == [None, None, "length", "json"]
    first = lines[0]
    assert first["messages"] == [{"role": "user", "content": "hi"}]
    assert first["content"] == '{"echo": "hi", "seed": 1}'
    assert first["usage"]["prompt_tokens"] == 11
    assert first["server_model"] == "m" and first["server_timings"]["prompt_ms"] == 1.5
    assert first["key"] == lines[1]["key"] != lines[2]["key"]


def test_the_manifest_section(tmp_path: Path) -> None:
    with fake_server() as server:
        llm = record(tmp_path, server)
        ask(llm, "hi")
        ask(llm, "hi")
        section = llm.manifest()
    assert section["cache_mode"] == "record" and section["key_version"] == 1
    assert (section["calls"], section["cache_hits"], section["cache_misses"]) == (2, 1, 1)
    cache = section["cache"]
    assert cache["start"] is None and cache["entries_start"] == 0
    assert cache["end"]["bytes"] > 0 and len(cache["end"]["sha256"]) == 64
    assert cache["entries_end"] == 1
    assert section["models"] == [
        {"name": "m", "file": "models/fake.gguf", "sha256": SHA, "url": server.url,
         "served": ["/models/fake.gguf"]}
    ]  # fmt: skip
    replay = Llm(spec(tmp_path), "replay", client=NoClient())
    assert replay.manifest()["cache"]["start"] == cache["end"]
    assert replay.manifest()["models"][0]["served"] is None


def test_describe_cache(tmp_path: Path) -> None:
    assert "not recorded yet" in describe_cache(spec(tmp_path))
    with fake_server() as server:
        ask(record(tmp_path, server), "hi")
    assert describe_cache(spec(tmp_path)).endswith("cache.jsonl, 1 answer(s)")
    (tmp_path / "cache.jsonl").write_text("broken\n")
    assert "cannot be read: " in describe_cache(spec(tmp_path))
