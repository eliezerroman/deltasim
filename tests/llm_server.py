# SPDX-License-Identifier: GPL-2.0-or-later
"""A fake OpenAI-compatible server for the tests: no model, no network, same answers.

It answers like llama.cpp's server, with ``usage``, ``timings`` and
``system_fingerprint``. The answer depends only on the request, so a test can
record against it and compare with a replay. The last user message steers it:

- ``CUT ...``: the answer stops at the token limit (``finish_reason: length``);
- ``NOT JSON ...``: the content is not JSON, though a schema was asked;
- ``TARGET a,b,c``: the answer picks one of the targets, from the seed.

Otherwise, with a closed schema (``additionalProperties: false``, as the
agents of deltasim.agents.llm send) it answers an instance of the schema,
drawn from the message and the seed; with any other schema
``{"echo": <message>, "seed": <seed>}``; and without one the message reversed.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FINGERPRINT = "b0-fake"


def answer_for(body: dict[str, Any]) -> dict[str, Any]:
    """The chat completion the fake server gives for ``body``."""
    user = [m["content"] for m in body["messages"] if m["role"] == "user"][-1]
    response_format = body.get("response_format")
    schema = response_format["json_schema"]["schema"] if response_format else None
    finish = "stop"
    if user.startswith("CUT"):
        content, finish = '{"echo": "cut sh', "length"
    elif user.startswith("NOT JSON"):
        content = "Sure! Here is my answer."
    elif user.startswith("TARGET"):
        targets = user.split(maxsplit=1)[1].split(",")
        content = json.dumps({"target": targets[body["seed"] % len(targets)]})
    elif schema is not None and schema.get("additionalProperties") is False:
        content = json.dumps(instance(schema, f"{user}/{body['seed']}"))
    elif schema is not None:
        content = json.dumps({"echo": user, "seed": body["seed"]})
    else:
        content = user[::-1]
    prompt = sum(len(str(m["content"]).split()) for m in body["messages"]) + 10
    completion = len(content.split())
    return {
        "id": "chatcmpl-" + hashlib.sha256(json.dumps(body).encode()).hexdigest()[:12],
        "object": "chat.completion",
        "created": 1766000000,
        "model": body.get("model", "fake.gguf"),
        "system_fingerprint": FINGERPRINT,
        "choices": [
            {
                "index": 0,
                "finish_reason": finish,
                "message": {"role": "assistant", "content": content},
            }
        ],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "prompt_tokens_details": {"cached_tokens": 0},
        },
        "timings": {"prompt_n": prompt, "prompt_ms": 1.5, "predicted_n": completion,
                    "predicted_ms": 3.25},
    }  # fmt: skip


FRACTIONS = (0.0, 0.25, 0.5, 0.75, 1.0)


def instance(schema: dict[str, Any], draw: str) -> Any:
    """A value that follows ``schema`` (the parts the agents use), drawn from ``draw``."""
    pick = int.from_bytes(hashlib.sha256(draw.encode()).digest()[:4], "big")
    if "enum" in schema:
        return schema["enum"][pick % len(schema["enum"])]
    kind = schema.get("type")
    if kind == "object":
        return {k: instance(v, f"{draw}/{k}") for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        n = schema.get("minItems", 1)
        return [instance(schema["items"], f"{draw}/{i}") for i in range(n)]
    if kind == "number":
        low, high = schema.get("minimum", 0), schema.get("maximum", 1)
        return low + (high - low) * FRACTIONS[pick % len(FRACTIONS)]
    if kind == "integer":
        return pick % 10
    if kind == "boolean":
        return pick % 2 == 0
    return f"s{pick % 100}"


@dataclass
class FakeServer:
    """A running fake server: ``url``, what it serves, and the requests it got."""

    url: str = ""
    model_ids: list[str] = field(default_factory=lambda: ["/models/fake.gguf"])
    status: int = 200
    """HTTP status of every answer; not 200 turns it into an error."""
    raw: bytes | None = None
    """When set, sent as the body of every chat answer (to test broken servers)."""
    requests: list[dict[str, Any]] = field(default_factory=list)

    @property
    def chats(self) -> int:
        return len(self.requests)


@contextmanager
def fake_server(**kwargs: Any) -> Iterator[FakeServer]:
    """Start a fake server on 127.0.0.1 for the length of a ``with`` block."""
    state = FakeServer(**kwargs)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _send(self, status: int, payload: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                data = [
                    {"id": i, "object": "model", "owned_by": "llamacpp"} for i in state.model_ids
                ]
                self._send(200, json.dumps({"object": "list", "data": data}).encode())
            elif self.path == "/health":
                self._send(200, b'{"status":"ok"}')
            else:
                self._send(404, b'{"error":"not found"}')

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))
            if self.path != "/v1/chat/completions":
                self._send(404, b'{"error":"not found"}')
                return
            with lock:
                state.requests.append(body)
            if state.status != 200:
                self._send(state.status, b'{"error":{"message":"fake failure"}}')
            elif state.raw is not None:
                self._send(200, state.raw)
            else:
                self._send(200, json.dumps(answer_for(body)).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
