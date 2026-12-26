# SPDX-License-Identifier: GPL-2.0-or-later
"""The HTTP client and the validity of answers (ADR-0003, decision 7)."""

from __future__ import annotations

import socket

import pytest

from deltasim.llm import ChatClient, LlmAnswer, LlmServerError
from deltasim.llm.service import build_request
from tests.llm_server import FINGERPRINT, answer_for, fake_server

MESSAGES = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hello"}]


def test_chat_sends_the_body_and_returns_the_completion() -> None:
    body = build_request("m", MESSAGES, seed=3, max_tokens=16)
    with fake_server() as server:
        response, wall_ms = ChatClient().chat(server.url, body)
    assert server.requests == [body]
    assert response == answer_for(body)
    assert response["system_fingerprint"] == FINGERPRINT
    assert wall_ms >= 0


def test_models_lists_the_served_ids() -> None:
    with fake_server(model_ids=["/models/a.gguf", "b"]) as server:
        assert ChatClient().models(server.url) == ["/models/a.gguf", "b"]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"status": 500}, "HTTP 500: "),
        ({"status": 400}, "fake failure"),
        ({"raw": b"<html>"}, "the answer is not JSON"),
        ({"raw": b"[1]"}, "the answer is a list, not a JSON object"),
        ({"raw": b'{"choices": []}'}, "the answer has no choices"),
        ({"raw": b'{"choices": [{"text": "x"}]}'}, "the first choice has no message"),
    ],
)
def test_server_failures_are_llm_server_errors(kwargs: dict, message: str) -> None:
    body = build_request("m", MESSAGES, seed=1, max_tokens=8)
    with fake_server(**kwargs) as server, pytest.raises(LlmServerError, match=message):
        ChatClient().chat(server.url, body)


def test_a_server_that_is_not_there() -> None:
    with socket.socket() as s:  # a port nobody listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(LlmServerError, match=r"cannot connect .*up -d --wait llm-agent llm-shadow"):
        ChatClient(timeout_s=5).chat(f"http://127.0.0.1:{port}", {"messages": []})


def test_a_host_name_that_is_not_known_here(monkeypatch: pytest.MonkeyPatch) -> None:
    def unknown(*args: object, **kwargs: object) -> None:
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    with pytest.raises(LlmServerError) as info:
        ChatClient(timeout_s=5).models("http://llm-agent:8080")
    message = str(info.value)
    assert "the host name 'llm-agent' is not known here" in message
    assert "--set llm.models.0.url=http://127.0.0.1:8081" in message
    assert "up -d" not in message  # the servers may well be running


def test_a_server_that_does_not_answer_in_time() -> None:
    with socket.socket() as s:  # accepts the connection, never answers
        s.bind(("127.0.0.1", 0))
        s.listen()
        url = f"http://127.0.0.1:{s.getsockname()[1]}"
        with pytest.raises(LlmServerError, match=r"no answer in 0.2 s \(llm.timeout_s\)"):
            ChatClient(timeout_s=0.2).chat(url, {"messages": []})


def test_the_client_ignores_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    with fake_server() as server:
        ChatClient().chat(server.url, build_request("m", MESSAGES, seed=1, max_tokens=8))
        assert server.chats == 1


def answer(user: str, schema: bool) -> LlmAnswer:
    body = build_request(
        "m",
        [{"role": "user", "content": user}],
        seed=4,
        max_tokens=8,
        schema={"type": "object"} if schema else None,
    )
    return LlmAnswer.from_response("m", "k", answer_for(body), schema, from_cache=True)


def test_a_valid_json_answer() -> None:
    a = answer("hi", schema=True)
    assert (a.invalid, a.data, a.finish_reason) == (None, {"echo": "hi", "seed": 4}, "stop")
    assert (a.prompt_tokens, a.completion_tokens) == (11, 4)


def test_an_answer_cut_by_the_token_limit_is_invalid() -> None:
    a = answer("CUT here", schema=True)
    assert (a.invalid, a.data, a.finish_reason) == ("length", None, "length")


def test_an_answer_that_is_not_json_is_invalid_only_with_a_schema() -> None:
    assert answer("NOT JSON", schema=True).invalid == "json"
    free = answer("NOT JSON", schema=False)
    assert (free.invalid, free.data, free.content) == (None, None, "Sure! Here is my answer.")


def test_build_request_puts_every_field_in_the_body() -> None:
    body = build_request(
        "qwen3-1.7b",
        (MESSAGES[0], MESSAGES[1]),
        seed=7,
        max_tokens=64,
        schema={"type": "object"},
        sampling={"temperature": 0.7, "top_k": 20},
        extra={"chat_template_kwargs": {"enable_thinking": False}},
    )
    assert body == {
        "model": "qwen3-1.7b",
        "messages": MESSAGES,
        "seed": 7,
        "max_tokens": 64,
        "cache_prompt": False,
        "temperature": 0.7,
        "top_k": 20,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": {"type": "object"}},
        },
    }


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"messages": []}, "messages: a non-empty list"),
        ({"messages": [{"content": "x"}]}, "messages: a non-empty list"),
        ({"seed": 1.5}, "seed: an integer"),
        ({"seed": True}, "seed: an integer"),
        ({"max_tokens": 0}, "max_tokens: a positive integer"),
        ({"sampling": {"seed": 3}}, "sampling: 'seed' is set by chat"),
        ({"extra": {"response_format": {}}}, "extra: 'response_format' is set by chat"),
        ({"extra": {"cache_prompt": True}}, "extra: 'cache_prompt' is set by chat"),
        (
            {"sampling": {"t": 1}, "extra": {"t": 2}},
            r"extra: 't' is set by chat\(\) itself or twice",
        ),
        ({"sampling": {"temperature": float("nan")}}, "cannot be sent as JSON"),
        ({"extra": {"x": object()}}, "cannot be sent as JSON"),
    ],
)
def test_build_request_refuses_bad_values(kwargs: dict, message: str) -> None:
    args = {"messages": MESSAGES, "seed": 1, "max_tokens": 8, **kwargs}
    with pytest.raises(ValueError, match=message):
        build_request("m", **args)
