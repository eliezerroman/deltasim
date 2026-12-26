# SPDX-License-Identifier: GPL-2.0-or-later
"""HTTP client of an OpenAI-compatible server: ``POST /v1/chat/completions``.

Standard library only. The client connects directly and ignores
HTTP(S)_PROXY: the LLM servers run on this machine or on its network, and a
proxy meant for the internet would only get in the way.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

from deltasim.llm.answer import chat_completion_problem
from deltasim.llm.errors import SERVERS_UP, LlmServerError

__all__ = ["ChatClient"]


class ChatClient:
    """Sends requests and returns decoded answers; every failure is :class:`LlmServerError`.

    Args:
        timeout_s: how long to wait for one answer.
    """

    def __init__(self, timeout_s: float = 600.0) -> None:
        self.timeout_s = timeout_s
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def chat(self, url: str, body: Mapping[str, Any]) -> tuple[dict[str, Any], float]:
        """(the chat completion, wall time in ms) of ``body`` sent to the server at ``url``."""
        started = time.perf_counter()
        response = self._call(f"{url}/v1/chat/completions", body)
        wall_ms = (time.perf_counter() - started) * 1000
        problem = chat_completion_problem(response)
        if problem:
            raise LlmServerError(f"{url}/v1/chat/completions: {problem}")
        return response, wall_ms

    def models(self, url: str) -> list[str]:
        """The ids ``GET /v1/models`` lists: llama.cpp gives the model file's path."""
        answer = self._call(f"{url}/v1/models", None)
        data = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(data, list):
            raise LlmServerError(f"{url}/v1/models: the answer has no data list")
        return [str(m["id"]) for m in data if isinstance(m, dict) and "id" in m]

    def _call(self, url: str, body: Mapping[str, Any] | None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with self._opener.open(request, timeout=self.timeout_s) as r:
                raw = r.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:500].decode(errors="replace")
            raise LlmServerError(f"{url}: HTTP {exc.code}: {detail}") from None
        except TimeoutError:
            raise LlmServerError(
                f"{url}: no answer in {self.timeout_s:g} s (llm.timeout_s)"
            ) from None
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError):
                raise LlmServerError(
                    f"{url}: no answer in {self.timeout_s:g} s (llm.timeout_s)"
                ) from None
            if isinstance(reason, socket.gaierror):
                host = urllib.parse.urlsplit(url).hostname
                raise LlmServerError(
                    f"{url}: the host name {host!r} is not known here ({reason}). "
                    "The names of docker/compose.yaml's services are known only in its "
                    "containers; from the host, use 127.0.0.1 and the port the server "
                    "publishes, e.g. --set llm.models.0.url=http://127.0.0.1:8081"
                ) from None
            raise LlmServerError(
                f"{url}: cannot connect ({reason}); start the LLM servers with {SERVERS_UP}"
            ) from None
        try:
            return json.loads(raw)
        except ValueError:
            raise LlmServerError(f"{url}: the answer is not JSON: {raw[:200]!r}") from None
