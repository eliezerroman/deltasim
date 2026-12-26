# SPDX-License-Identifier: GPL-2.0-or-later
"""What an agent gets back from :meth:`deltasim.llm.AgentLlm.chat`."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

Check = Callable[[Any], "str | None"]
"""The agent's own check of a parsed answer: why it is not a valid answer, or None."""

__all__ = ["Check", "LlmAnswer", "chat_completion_problem"]


def chat_completion_problem(response: Any) -> str | None:
    """Why ``response`` is not a chat completion with a message, or None."""
    if not isinstance(response, dict):
        return f"the answer is a {type(response).__name__}, not a JSON object"
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return "the answer has no choices"
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return "the first choice has no message"
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        return "the message's content is not text"
    return None


@dataclass(frozen=True)
class LlmAnswer:
    """One answer, from the server or from the cache.

    Its validity follows ADR-0003, decision 7, and is computed from the stored
    response at every use, so a fix of these rules also applies to a replay of
    an older cache:

    - ``length``: the server stopped at the token limit (``finish_reason``),
      so the answer is cut;
    - ``json``: a schema was asked and the content is not JSON;
    - otherwise, what the agent's own ``check`` says of the parsed JSON, such
      as ``not one value per UE`` or ``target 'x' is not a node``: only the
      agent knows its targets, and a server need not enforce every part of a
      schema.

    An invalid answer is not asked again; the agent falls back.
    """

    model: str
    key: str
    content: str
    data: Any
    """The content read as JSON when a schema was asked and it is valid, else None."""
    invalid: str | None
    """Why the answer is invalid (``length``, ``json`` or the agent's reason), or None."""
    finish_reason: str | None
    usage: Mapping[str, Any]
    """As the server sent it: ``prompt_tokens``, ``completion_tokens``, ...
    Δ (F3, PR 4) uses ``prompt_tokens``. ``cached_tokens`` is 0: every
    request turns off the server's reuse of the previous prompt."""
    from_cache: bool
    """False when the server was asked during this call (record)."""
    response: Mapping[str, Any]
    """The whole response, as stored in the cache."""

    @property
    def prompt_tokens(self) -> int | None:
        value = self.usage.get("prompt_tokens")
        return value if isinstance(value, int) else None

    @property
    def completion_tokens(self) -> int | None:
        value = self.usage.get("completion_tokens")
        return value if isinstance(value, int) else None

    @classmethod
    def from_response(
        cls,
        model: str,
        key: str,
        response: Mapping[str, Any],
        json_expected: bool,
        from_cache: bool,
        check: Check | None = None,
    ) -> LlmAnswer:
        choice = response["choices"][0]
        content = choice["message"].get("content") or ""
        finish_reason = choice.get("finish_reason")
        invalid: str | None = None
        data = None
        if finish_reason == "length":
            invalid = "length"
        elif json_expected:
            try:
                data = json.loads(content)
            except ValueError:
                invalid = "json"
            else:
                invalid = check(data) if check is not None else None
        usage = response.get("usage")
        return cls(
            model=model,
            key=key,
            content=content,
            data=data,
            invalid=invalid,
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            usage=usage if isinstance(usage, dict) else {},
            from_cache=from_cache,
            response=response,
        )
