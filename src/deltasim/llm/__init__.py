# SPDX-License-Identifier: GPL-2.0-or-later
"""LLM servers for agents (F3): an OpenAI-compatible client and a response cache.

An experiment with an ``llm`` section (deltasim.config.llm) gets one
:class:`Llm` per run. Each agent reaches it as ``self.llm``, an
:class:`AgentLlm` that knows the agent's name::

    answer = self.llm.chat(model="qwen3-1.7b", messages=[...], seed=7, max_tokens=512,
                           schema={...})
    if answer.invalid:      # cut by the token limit, or not JSON: no retry
        return []

``deltasim run --llm-cache record`` asks the servers for answers the cache
does not have and stores them; ``replay`` (the default) only reads the cache
and stops the episode on a request it does not have. Every call, from the
cache or not, is a line of the episode's llm_calls.jsonl.

Only the standard library is used: ``urllib`` for HTTP, ``fcntl`` for the lock.
"""

from deltasim.llm.answer import LlmAnswer
from deltasim.llm.cache import CACHE_MODES, KEY_VERSION, CacheMode, LlmCache, request_key
from deltasim.llm.client import ChatClient
from deltasim.llm.errors import CacheFileError, CacheMiss, LlmError, LlmServerError
from deltasim.llm.service import AgentLlm, Llm, LlmCall

__all__ = [
    "CACHE_MODES",
    "KEY_VERSION",
    "AgentLlm",
    "CacheFileError",
    "CacheMiss",
    "CacheMode",
    "ChatClient",
    "Llm",
    "LlmAnswer",
    "LlmCache",
    "LlmCall",
    "LlmError",
    "LlmServerError",
    "request_key",
]
