# SPDX-License-Identifier: GPL-2.0-or-later
"""Errors of the LLM client and its cache. Each stops the episode it happens in."""

from __future__ import annotations

__all__ = ["CacheFileError", "CacheMiss", "LlmError", "LlmServerError"]

SERVERS_UP = "docker compose -f docker/compose.yaml up -d --wait llm-agent llm-shadow"
"""How the reference servers are started (docker/compose.yaml)."""


class LlmError(RuntimeError):
    """Base of the errors below."""


class CacheMiss(LlmError):
    """``replay``: the cache has no answer for a request (ADR-0003, decision 6)."""


class CacheFileError(LlmError):
    """The cache file is missing (``replay``) or has a line that is not an entry."""


class LlmServerError(LlmError):
    """``record``: a server did not answer, answered an HTTP error, or not a chat completion.

    There is no retry: the episode stops, what was recorded stays in the
    cache, and running again resumes from it.
    """
