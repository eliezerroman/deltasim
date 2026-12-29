# SPDX-License-Identifier: GPL-2.0-or-later
"""The response cache: a stable key, append-only lines, the first answer wins."""

from __future__ import annotations

import gzip
import json
import multiprocessing
from pathlib import Path
from typing import Any

import pytest

from deltasim.llm import KEY_VERSION, CacheFileError, LlmCache, request_key
from deltasim.llm.cache import canonical

SHA = "d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5"
REQUEST = {
    "model": "qwen3-1.7b",
    "messages": [
        {"role": "system", "content": "You place tasks."},
        {"role": "user", "content": "Tarefa 7: onde roda? Δ = 3 ms"},
    ],
    "seed": 100007,
    "max_tokens": 512,
    "temperature": 0.7,
    "chat_template_kwargs": {"enable_thinking": False},
}
GOLDEN_KEY = "c702b0b8ddb0da219b70bbb02ac731578a11538f2b5d45caa85e9ab1e02304aa"


def test_the_key_is_fixed() -> None:
    """A change here invalidates every published cache: bump KEY_VERSION instead."""
    assert KEY_VERSION == 1
    assert request_key(SHA, REQUEST) == GOLDEN_KEY


def test_the_key_ignores_the_order_of_fields() -> None:
    reordered = dict(reversed(list(REQUEST.items())))
    assert request_key(SHA, reordered) == GOLDEN_KEY


@pytest.mark.parametrize(
    "change",
    [
        {"seed": 100008},
        {"max_tokens": 511},
        {"temperature": 0.71},
        {"model": "qwen3-8b"},
        {"chat_template_kwargs": {"enable_thinking": True}},
        {"messages": [{"role": "user", "content": "Tarefa 7"}]},
        {"response_format": {"type": "json_object"}},
    ],
)
def test_every_field_changes_the_key(change: dict[str, Any]) -> None:
    assert request_key(SHA, {**REQUEST, **change}) != GOLDEN_KEY


def test_the_model_file_changes_the_key() -> None:
    assert request_key("0" * 64, REQUEST) != GOLDEN_KEY


def entry(key: str, text: str = "ok", **extra: Any) -> dict[str, Any]:
    return {"key": key, "request": {}, "response": {"text": text}, **extra}


def test_record_appends_and_replay_reads(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "cache.jsonl"
    cache = LlmCache(path, "record")
    assert path.is_file() and len(cache) == 0
    assert cache.lookup("a") is None
    cache.store(entry("a", "Ação"))
    cache.store(entry("b"))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["key"] for line in lines] == ["a", "b"]
    assert lines[0] == canonical(entry("a", "Ação"))  # UTF-8, no escapes
    replay = LlmCache(path, "replay")
    assert len(replay) == 2
    assert replay.lookup("a") == entry("a", "Ação")
    assert replay.lookup("c") is None
    with pytest.raises(RuntimeError, match="only --llm-cache record writes"):
        replay.store(entry("c"))


def test_the_first_answer_for_a_key_wins(tmp_path: Path) -> None:
    path = tmp_path / "cache.jsonl"
    one, two = LlmCache(path, "record"), LlmCache(path, "record")
    assert one.lookup("a") is None and two.lookup("a") is None  # both ask the server
    first = one.store(entry("a", "first"))
    assert two.store(entry("a", "second")) == first  # the stored one counts
    assert len(path.read_text().splitlines()) == 1
    path.write_text(path.read_text() + canonical(entry("a", "later")) + "\n")
    assert LlmCache(path, "replay").lookup("a") == first


def test_record_sees_what_another_run_appended(tmp_path: Path) -> None:
    path = tmp_path / "cache.jsonl"
    reader, writer = LlmCache(path, "record"), LlmCache(path, "record")
    writer.store(entry("x"))
    assert reader.lookup("x") == entry("x")


def test_replay_needs_the_file(tmp_path: Path) -> None:
    with pytest.raises(CacheFileError, match="does not exist; record it first"):
        LlmCache(tmp_path / "none.jsonl", "replay")


def test_a_published_cache_that_is_missing_names_its_download(tmp_path: Path) -> None:
    path = tmp_path / "data" / "cache" / "llm" / "x.jsonl.gz"
    with pytest.raises(
        CacheFileError, match=r"download it with deltasim data fetch cache/llm/x\.jsonl\.gz"
    ):
        LlmCache(path, "replay")


def test_replay_reads_gzip(tmp_path: Path) -> None:
    path = tmp_path / "cache.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write(canonical(entry("a")) + "\n")
    assert LlmCache(path, "replay").lookup("a") == entry("a")
    with pytest.raises(CacheFileError, match=r"a \.jsonl\.gz is only replayed"):
        LlmCache(path, "record")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"key": "a", "response": {}}\nnot json\n', "line 2 is not an entry"),
        ('{"key": 3, "response": {}}\n', "line 1 is not an entry"),
        ('{"key": "a"}\n', "line 1 is not an entry"),
        ('{"key": "a", "response": {}}\n{"key": "b", "resp', "line 2 is cut"),
    ],
)
@pytest.mark.parametrize("mode", ["record", "replay"])
def test_a_broken_line_stops_the_reading(
    tmp_path: Path, text: str, message: str, mode: str
) -> None:
    path = tmp_path / "cache.jsonl"
    path.write_text(text)
    with pytest.raises(CacheFileError, match=message):
        LlmCache(path, mode)  # type: ignore[arg-type]


def test_an_unknown_mode_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="use record or replay"):
        LlmCache(tmp_path / "c.jsonl", "write")  # type: ignore[arg-type]


def _record_many(path: str, label: str, keys: int) -> None:
    cache = LlmCache(Path(path), "record")
    for i in range(keys):
        key = f"k{i:04d}"
        if cache.lookup(key) is None:
            cache.store(entry(key, label, pad="x" * 2000))  # long lines, to interleave


def test_two_processes_record_into_one_file(tmp_path: Path) -> None:
    path = tmp_path / "cache.jsonl"
    context = multiprocessing.get_context("fork")
    workers = [context.Process(target=_record_many, args=(str(path), label, 300)) for label in "ab"]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=60)
        assert w.exitcode == 0
    lines = path.read_text().splitlines()
    keys = [json.loads(line)["key"] for line in lines]  # every line is whole JSON
    assert sorted(keys) == [f"k{i:04d}" for i in range(300)]  # each key once
