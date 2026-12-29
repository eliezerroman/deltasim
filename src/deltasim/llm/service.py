# SPDX-License-Identifier: GPL-2.0-or-later
"""The LLM servers and the cache of one run, and what each agent sees of them.

The runner makes one :class:`Llm` per run, shared by every seed, so that an
answer recorded in one episode is a hit in the next. Before each episode it
gives every agent an :class:`AgentLlm` (``Agent.use_llm``) and tells the
service which step is deciding (:meth:`Llm.at`). Every call is a line of the
episode's llm_calls.jsonl (deltasim.outputs.schema.LLM_CALLS), and is kept
for the runner until it takes the calls of the decision (:meth:`Llm.take_calls`),
whose Δ their tokens give (deltasim.decisions).
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from deltasim.config.llm import ResolvedLlm, ResolvedLlmModel
from deltasim.llm.answer import Check, LlmAnswer
from deltasim.llm.cache import KEY_VERSION, CacheMode, LlmCache, fetch_command, request_key
from deltasim.llm.client import ChatClient
from deltasim.llm.errors import CacheMiss, LlmServerError
from deltasim.outputs.schema import LLM_CALLS

__all__ = ["SCHEMA_NAME", "AgentLlm", "Llm", "LlmCall", "build_request", "describe_cache"]

SCHEMA_NAME = "answer"
"""The name of the JSON schema in ``response_format`` (part of the request)."""
_SET_BY_CHAT = ("model", "messages", "seed", "max_tokens", "response_format", "cache_prompt")


def build_request(
    model: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    seed: int,
    max_tokens: int,
    schema: Mapping[str, Any] | None = None,
    sampling: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The body of ``POST /v1/chat/completions``, as sent and as keyed.

    ``sampling`` holds the sampler's values (``temperature``, ``top_p``, ...);
    ``extra`` any other field the server reads, such as llama.cpp's
    ``chat_template_kwargs``. Neither may set a field this function sets.
    The body goes through JSON once, so that what is keyed, sent and stored is
    the same (a tuple becomes a list).

    Every request carries ``cache_prompt: false``. By default llama.cpp's
    server reuses the part of the prompt it shares with its previous request,
    and its README warns that the logits then need not be bit-for-bit the
    same: two recordings of one run gave a request the same text in 19 and
    in 18 tokens (ADR-0003, what PR 3 settled). Without the reuse, an answer
    depends on its request alone (on one machine and server build), whatever
    came before it; each request processes its whole prompt.
    """
    if not messages or not all(
        isinstance(m, Mapping) and isinstance(m.get("role"), str) and "content" in m
        for m in messages
    ):
        raise ValueError("messages: a non-empty list of {'role': ..., 'content': ...}")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed: an integer, not {seed!r}")
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        raise ValueError(f"max_tokens: a positive integer, not {max_tokens!r}")
    body: dict[str, Any] = {
        "model": model,
        "messages": [dict(m) for m in messages],
        "seed": seed,
        "max_tokens": max_tokens,
        "cache_prompt": False,
    }
    for name, fields in (("sampling", sampling), ("extra", extra)):
        for field in fields or {}:
            if field in _SET_BY_CHAT or field in body:
                raise ValueError(f"{name}: '{field}' is set by chat() itself or twice")
        body.update(fields or {})
    if schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": SCHEMA_NAME, "schema": dict(schema)},
        }
    try:
        result: dict[str, Any] = json.loads(json.dumps(body, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"the request cannot be sent as JSON: {exc}") from None
    return result


@dataclass(frozen=True)
class LlmCall:
    """One call of a decision, as its Δ needs it.

    Attributes:
        model: the name in ``llm.models``.
        file: that model's file (its registry entry).
        n_in, n_out: ``usage.prompt_tokens`` and ``usage.completion_tokens``
            of the answer; None if the server sent no usage.
        hit: the answer came from the cache.
        invalid: why the answer is invalid (``length``, ``json`` or the
            agent's reason), or None.
    """

    model: str
    file: str
    n_in: int | None
    n_out: int | None
    hit: bool
    invalid: str | None


def _file_state(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    from deltasim.data import sha256_file

    return {"sha256": sha256_file(path).hexdigest(), "bytes": path.stat().st_size}


class Llm:
    """The LLM servers and the response cache of one run.

    Args:
        spec: the experiment's resolved ``llm`` section.
        mode: ``record`` asks the servers for what the cache lacks and checks
            first that each serves its model's file; ``replay`` never asks
            them, and needs the cache file.
        client: the HTTP client (tests pass one that fails if used).

    Raises:
        CacheFileError: the cache is missing (replay) or broken.
        LlmServerError: in record, a server does not answer or runs another file.
    """

    def __init__(self, spec: ResolvedLlm, mode: CacheMode, client: ChatClient | None = None):
        self.spec = spec
        self.mode = mode
        self.models: dict[str, ResolvedLlmModel] = {m.name: m for m in spec.models}
        self.client = client or ChatClient(spec.timeout_s)
        self.served: dict[str, list[str]] = {}
        if mode == "record":
            self.check_servers()
        self._cache_start = _file_state(spec.cache)
        self.cache = LlmCache(spec.cache, mode)
        self._entries_start = len(self.cache)
        self.calls = self.hits = self.misses = 0
        self._log: IO[str] | None = None
        self._episode = {"calls": 0, "cache_hits": 0, "cache_misses": 0}
        self._step: tuple[int, float, int | None] = (0, 0.0, None)
        self._calls: dict[str, list[LlmCall]] = {}

    def check_servers(self) -> None:
        """Each server answers and serves its model's file (GET /v1/models)."""
        problems = []
        for i, model in enumerate(self.spec.models):
            try:
                ids = self.client.models(model.url)
            except LlmServerError as exc:
                problems.append(f"llm.models.{i} ('{model.name}'): {exc}")
                continue
            names = set(ids) | {Path(i).name for i in ids}
            if Path(model.file).name not in names and model.name not in names:
                problems.append(
                    f"llm.models.{i} ('{model.name}'): the server at {model.url} runs "
                    f"{', '.join(ids) or 'no model'}, not {Path(model.file).name}; "
                    f"point llm.models.{i}.url at the server of that file"
                )
            self.served[model.name] = ids
        if problems:
            lines = "\n".join(f"  - {p}" for p in problems)
            raise LlmServerError(
                f"--llm-cache record needs every LLM server:\n{lines}\n"
                "See docs/how-to/record-llm-answers.md"
            )

    # ---------------------------------------------------------- episodes

    def begin_episode(self, calls_file: Path) -> None:
        """Calls from now on are written to ``calls_file`` (the episode's llm_calls.jsonl)."""
        self.end_episode()
        self._log = calls_file.open("w", encoding="utf-8")
        self._episode = {"calls": 0, "cache_hits": 0, "cache_misses": 0}
        self._step = (0, 0.0, None)
        self._calls = {}

    def at(self, step: int, t_ms: float, task_id: int | None = None) -> None:
        """The step deciding now, for the calls that follow (and a cache miss's message)."""
        self._step = (step, t_ms, task_id)

    @property
    def step(self) -> tuple[int, float, int | None]:
        """(step, t_ms, task_id) of :meth:`at`, as the calls are logged under."""
        return self._step

    def end_episode(self) -> dict[str, int]:
        """Close the episode's file; return its counts of calls, hits and misses."""
        if self._log is not None:
            self._log.close()
            self._log = None
        return dict(self._episode)

    def for_agent(self, name: str) -> AgentLlm:
        return AgentLlm(self, name)

    def take_calls(self, agent: str) -> list[LlmCall]:
        """The calls ``agent`` made since the last time they were taken, in order."""
        return self._calls.pop(agent, [])

    # ---------------------------------------------------------- calls

    def chat(
        self,
        agent: str,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        seed: int,
        max_tokens: int,
        schema: Mapping[str, Any] | None = None,
        sampling: Mapping[str, Any] | None = None,
        extra: Mapping[str, Any] | None = None,
        check: Check | None = None,
    ) -> LlmAnswer:
        """See :meth:`AgentLlm.chat`; ``agent`` names who asks."""
        spec = self.models.get(model)
        if spec is None:
            raise ValueError(
                f"agent '{agent}' asked for model '{model}', which is not in llm.models "
                f"({', '.join(self.models)})"
            )
        body = build_request(
            model,
            messages,
            seed=seed,
            max_tokens=max_tokens,
            schema=schema,
            sampling=sampling,
            extra=extra,
        )
        key = request_key(spec.sha256, body)
        started = time.perf_counter()
        entry = self.cache.lookup(key)
        hit = entry is not None
        if entry is None:
            step, t_ms, task_id = self._step
            if self.mode == "replay":
                task = f", task {task_id}" if task_id is not None else ""
                raise CacheMiss(
                    f"the LLM cache {self.spec.cache} has no answer for agent '{agent}' at step "
                    f"{step} (t={t_ms:g} ms{task}), model '{model}', key {key}; record it with "
                    "--llm-cache record (docs/how-to/record-llm-answers.md)"
                )
            response, server_ms = self.client.chat(spec.url, body)
            entry = self.cache.store(
                {
                    "key": key,
                    "v": KEY_VERSION,
                    "model": model,
                    "model_sha256": spec.sha256,
                    "request": body,
                    "response": response,
                    "wall_ms": round(server_ms, 1),
                    "recorded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            )
        wall_ms = (time.perf_counter() - started) * 1000
        answer = LlmAnswer.from_response(
            model,
            key,
            entry["response"],
            json_expected=schema is not None,
            from_cache=hit,
            check=check,
        )
        self.calls += 1
        self._episode["calls"] += 1
        if hit:
            self.hits += 1
            self._episode["cache_hits"] += 1
        else:
            self.misses += 1
            self._episode["cache_misses"] += 1
        self._write(agent, body, answer, wall_ms)
        self._calls.setdefault(agent, []).append(
            LlmCall(
                model,
                spec.file,
                answer.prompt_tokens,
                answer.completion_tokens,
                hit,
                answer.invalid,
            )
        )
        return answer

    def _write(self, agent: str, body: dict[str, Any], answer: LlmAnswer, wall_ms: float) -> None:
        if self._log is None:
            return
        step, t_ms, task_id = self._step
        response = answer.response
        values = {
            "step": step,
            "t_ms": t_ms,
            "task_id": task_id,
            "agent": agent,
            "model": answer.model,
            "key": answer.key,
            "cache": "hit" if answer.from_cache else "miss",
            "messages": body["messages"],
            "content": answer.content,
            "invalid": answer.invalid,
            "finish_reason": answer.finish_reason,
            "usage": dict(answer.usage),
            "server_model": response.get("model"),
            "server_timings": response.get("timings"),
            "wall_ms": round(wall_ms, 3),
        }
        line = {name: values[name] for name in LLM_CALLS.header}
        self._log.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._log.flush()

    # ---------------------------------------------------------- manifest

    def manifest(self) -> dict[str, Any]:
        """The manifest's ``llm`` section."""
        self.cache.refresh()  # what other runs appended counts in entries_end
        return {
            "cache_mode": self.mode,
            "key_version": KEY_VERSION,
            "cache": {
                "path": str(self.spec.cache),
                "start": self._cache_start,
                "end": _file_state(self.spec.cache),
                "entries_start": self._entries_start,
                "entries_end": len(self.cache),
            },
            "calls": self.calls,
            "cache_hits": self.hits,
            "cache_misses": self.misses,
            "models": [
                {**m.model_dump(mode="json"), "served": self.served.get(m.name)}
                for m in self.spec.models
            ],
            "profiles": self._profiles(),
        }

    def _profiles(self) -> dict[str, dict[str, Any]]:
        """The fingerprint of each LLM profile an agent uses, and of its device."""
        from deltasim.edge.profiles import fingerprint
        from deltasim.edge.resolved import device_from_dump, llm_profile_from_dump

        return {
            name: {
                "fingerprint": fingerprint(llm_profile_from_dump(p.profile)),
                "device": p.device["name"],
                "device_fingerprint": fingerprint(device_from_dump(p.device)),
                "weights_bytes": p.weights_bytes,
            }
            for name, p in self.spec.profiles.items()
        }


class AgentLlm:
    """What an agent sees of the run's LLM servers: ``self.llm`` (deltasim.agents)."""

    def __init__(self, llm: Llm, agent: str) -> None:
        self._llm = llm
        self.agent = agent

    @property
    def models(self) -> list[str]:
        """The model names of the experiment's ``llm.models``."""
        return list(self._llm.models)

    @property
    def step(self) -> int:
        """The control step deciding now (from 1); for a task, the last step before it."""
        return self._llm.step[0]

    @property
    def logged_at(self) -> tuple[int, float, int | None]:
        """(step, t_ms, task_id) the calls are logged under now in llm_calls.jsonl."""
        return self._llm.step

    def chat(
        self,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        seed: int,
        max_tokens: int,
        schema: Mapping[str, Any] | None = None,
        sampling: Mapping[str, Any] | None = None,
        extra: Mapping[str, Any] | None = None,
        check: Check | None = None,
    ) -> LlmAnswer:
        """Ask ``model`` for the answer to ``messages``: from the cache, or from its server.

        Args:
            model: a name of ``llm.models``.
            messages: ``[{"role": "system", "content": ...}, {"role": "user", ...}]``.
            seed: the sampler's seed; with the same request it gives the same
                answer on the same server build. Derive it from the episode's
                seed and the decision, e.g. ``seed * 100_000 + k``.
            max_tokens: the token limit; an answer cut by it is invalid.
            schema: a JSON schema the answer must follow (``response_format``
                of type ``json_schema``); then the answer's ``data`` holds the
                parsed JSON.
            sampling: ``temperature``, ``top_p``, ``top_k``, ``min_p``, ...
            extra: other fields of the request, e.g.
                ``{"chat_template_kwargs": {"enable_thinking": False}}``.
            check: with a schema, the agent's own check of the parsed answer,
                which returns why it is not valid (``not one value per UE``),
                or None. It runs on every use of the answer, from the cache or
                not, and is not part of the request.

        Every field is part of the cache key. Raises :class:`CacheMiss` in
        replay when the cache lacks the request, and :class:`LlmServerError`
        in record when the server fails; both stop the episode.
        """
        return self._llm.chat(
            self.agent,
            model,
            messages,
            seed=seed,
            max_tokens=max_tokens,
            schema=schema,
            sampling=sampling,
            extra=extra,
            check=check,
        )


def describe_cache(spec: ResolvedLlm) -> str:
    """One line for ``deltasim validate``: where the cache is and how many answers it has."""
    path = spec.cache
    if not path.is_file():
        if path.suffix == ".gz":
            return f"{path}, not downloaded yet ({fetch_command(path)})"
        return f"{path}, not recorded yet (record it with --llm-cache record)"
    try:
        entries = len(LlmCache(path, "replay"))
    except Exception as exc:  # reported, not raised: validate checks the config
        return f"{path}, which cannot be read: {exc}"
    return f"{path}, {entries} answer(s)"
