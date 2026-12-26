# SPDX-License-Identifier: GPL-2.0-or-later
"""Configuration of the LLM servers (F3): the models an experiment asks, and its cache.

::

    llm:                                         # configs/experiments/<name>.yaml
      models:
        - name: qwen3-1.7b                       # the name agents ask for
          file: models/Qwen3-1.7B-Q4_K_M.gguf    # an entry of data/registry.toml
          url: http://llm-agent:8080             # the server that runs it
      cache: data/cache/llm/scenario-b.jsonl     # the answers, recorded and replayed

The loader copies each file's SHA-256 from data/registry.toml into the
resolved config; it is part of the key of every cached answer
(deltasim.llm.cache), so an answer is never taken for another model's.

Whether a run asks the servers or only replays the cache is not
configuration: it is ``deltasim run --llm-cache record|replay`` (replay by
default), recorded in the manifest. A recording and its replay then have the
same resolved config and the same ``config_sha256``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, field_validator

from deltasim.config.base import StrictModel

__all__ = [
    "LlmModelSpec",
    "LlmSpec",
    "ModelName",
    "ResolvedLlm",
    "ResolvedLlmModel",
    "ResolvedLlmProfile",
]

ModelName = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$", max_length=128)
]
"""Sent as ``model`` in every request, so it is part of the cache key. llama.cpp
ignores it; servers that run several models (vLLM, Ollama) need their own name."""

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def check_base_url(url: str) -> str:
    """``http(s)://host[:port]``: the client adds ``/v1/chat/completions``."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{url!r} is not an http(s) URL with a host, e.g. http://llm-agent:8080")
    try:
        parts.port  # noqa: B018 - raises on a port that is not a number
    except ValueError:
        raise ValueError(f"{url!r} has a port that is not a number") from None
    if parts.path.strip("/") or parts.query or parts.fragment:
        raise ValueError(
            f"{url!r}: give only the server's base URL, e.g. http://llm-agent:8080; "
            "the client adds /v1/chat/completions"
        )
    return f"{parts.scheme}://{parts.netloc}"


class LlmModelSpec(StrictModel):
    """One model of the experiment and the server that runs it."""

    name: ModelName = Field(description="What agents ask for; sent as the request's model.")
    file: str = Field(
        description="Key of the model's file in data/registry.toml, e.g. "
        "models/Qwen3-1.7B-Q4_K_M.gguf; the loader copies its SHA-256."
    )
    url: str = Field(
        description="Base URL of the OpenAI-compatible server that runs the model, e.g. "
        "http://llm-agent:8080 inside the compose network or http://127.0.0.1:8081 outside."
    )

    @field_validator("url")
    @classmethod
    def _base_url(cls, url: str) -> str:
        return check_base_url(url)


class LlmSpec(StrictModel):
    """The experiment's ``llm`` section."""

    models: Annotated[list[LlmModelSpec], Field(min_length=1)]
    cache: Path = Field(
        description="JSONL file of the recorded answers, relative to the working directory. "
        "--llm-cache replay (the default) also reads a .jsonl.gz."
    )
    timeout_s: Annotated[float, Field(gt=0, allow_inf_nan=False)] = Field(
        default=600.0,
        description="How long the client waits for one answer when recording.",
    )

    @field_validator("models")
    @classmethod
    def _unique_names(cls, models: list[LlmModelSpec]) -> list[LlmModelSpec]:
        seen: set[str] = set()
        for model in models:
            if model.name in seen:
                raise ValueError(f"the model name '{model.name}' is used twice")
            seen.add(model.name)
        return models


class ResolvedLlmModel(StrictModel):
    name: str
    file: str
    sha256: Sha256
    url: str


class ResolvedLlmProfile(StrictModel):
    """An LLM profile an agent uses (``decision_ms: profile``), self-contained.

    ``profile`` and ``device`` are the files as loaded and validated, so that
    config.resolved.yaml, and the config hash, change when one of them does.
    """

    profile: dict[str, Any]
    device: dict[str, Any]
    weights_bytes: int | None = None
    """S: the profile's model.bytes, else the size of the registry's entry."""


class ResolvedLlm(StrictModel):
    models: list[ResolvedLlmModel]
    cache: Path
    timeout_s: float = 600.0
    profiles: dict[str, ResolvedLlmProfile] = Field(default_factory=dict)
    """The LLM profiles of the agents, by name; empty without decision_ms: profile."""
