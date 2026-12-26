# SPDX-License-Identifier: GPL-2.0-or-later
"""Prompts of the LLM agents (F3): ``configs/prompts/<name>.yaml``.

::

    schema_version: 1
    name: rapp-split
    system: >-
      You are an rApp in the non-real-time RIC of a 5G network ...
    user: |-
      Time: {t_ms} ms. Report of each UE over the last period: ...
      {ue_table}
      Return the LTE fraction of every UE, in the order of the table.
    max_tokens: 512
    sampling: {temperature: 0.7, top_p: 0.8, top_k: 20, min_p: 0.0}

``system`` and ``user`` are templates: ``{name}`` is a field the agent fills
in, from a closed set that each agent documents (docs/reference/prompts.md),
and a literal brace is written ``{{`` or ``}}``. The tables are built in the
code, as CSV with a header that names each field and its unit, so the logic
stays in tested code and the text can be edited without Python. A field the
agent does not fill is refused when the experiment is loaded, and so is a
format spec (``{t_ms:.1f}``): the agent formats every value itself.

The resolved config keeps the whole prompt and the SHA-256 of its file, so
the hash of a run changes with any edit of the file, comments included, and
the manifest lists each prompt with its hash. Every field of a request is
part of the key of its cached answer (deltasim.llm.cache), so an edited
prompt is never answered from an older recording.
"""

from __future__ import annotations

from collections.abc import Mapping
from string import Formatter
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from deltasim.config.base import Slug, StrictModel

__all__ = [
    "PROMPTS_DIR",
    "PromptSpec",
    "ResolvedPrompt",
    "Sampling",
    "messages",
    "template_problems",
]

PROMPTS_DIR = "prompts"
"""Under configs/: one file per prompt."""

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Sampling(StrictModel):
    """The sampler's values, sent with every request; omitted ones are the server's default."""

    temperature: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    top_p: Annotated[float, Field(gt=0, le=1)] | None = None
    top_k: Annotated[int, Field(ge=0)] | None = None
    min_p: Annotated[float, Field(ge=0, le=1)] | None = None


class PromptSpec(StrictModel):
    """configs/prompts/<name>.yaml: the messages of an LLM agent and how it samples."""

    schema_version: Literal[1]
    name: Slug
    description: str = ""
    system: Annotated[str, Field(min_length=1)] = Field(
        description="The system message, a template of the agent's fields."
    )
    user: Annotated[str, Field(min_length=1)] = Field(
        description="The user message, a template of the agent's fields."
    )
    max_tokens: Annotated[int, Field(ge=1, le=32_768)] = Field(
        description="The token limit of an answer; an answer cut by it is invalid "
        "(ADR-0003, decision 7)."
    )
    sampling: Sampling = Field(default_factory=Sampling)


class ResolvedPrompt(StrictModel):
    """A prompt as the resolved config keeps it: the file's content and its SHA-256."""

    name: str
    sha256: Sha256
    system: str
    user: str
    max_tokens: int
    sampling: dict[str, float | int] = Field(default_factory=dict)


def template_problems(text: str, fields: frozenset[str], where: str) -> list[str]:
    """Why ``text`` is not a template of ``fields``: ``{name}`` only, from that set."""
    problems: list[str] = []
    try:
        parts = list(Formatter().parse(text))
    except ValueError as exc:
        return [f"{where}: {exc}; write a literal brace as {{{{ or }}}}"]
    known = ", ".join(sorted(fields)) or "none"
    for _, name, spec, conversion in parts:
        if name is None:
            continue
        if name == "" or name.isdigit():
            problems.append(f"{where}: '{{{name}}}' names no field; the fields are {known}")
        elif name not in fields:
            problems.append(f"{where}: '{{{name}}}' is not a field of this agent ({known})")
        elif spec or conversion:
            problems.append(
                f"{where}: '{{{name}}}' has a format; write {{{name}}} alone, the agent "
                "formats its values"
            )
    return problems


def messages(prompt: ResolvedPrompt, fields: Mapping[str, str]) -> list[dict[str, str]]:
    """The system and user messages, with ``fields`` filled in."""
    return [
        {"role": "system", "content": prompt.system.format_map(fields)},
        {"role": "user", "content": prompt.user.format_map(fields)},
    ]
