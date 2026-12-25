# SPDX-License-Identifier: GPL-2.0-or-later
"""The throwaway pieces of the F3 spike: prompts, JSON schemas, a response cache
and an LLM rApp, all as small as the questions of the spike need.

PR 3 of F3 writes the real inference client and cache in src/deltasim, from
what the spike shows; the prompts move to configs/prompts/ in PR 6. Nothing
here is imported by DeltaSim itself. The agent is loaded by its configuration
as ``spike_agent:LlmSplitAgent`` (docs/how-to/add-an-agent.md).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from deltasim.agents.base import Agent
from deltasim.types import Action, EdgeView, Observation, SetLteSplit, TaskView, UeReport

# The values Qwen suggests for the non-thinking mode (Qwen3-8B model card).
SAMPLING: dict[str, Any] = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}
NO_THINKING: dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": False}}
MAX_TOKENS = 512

# Local servers are reached directly, never through a proxy of the environment.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def server_url(role: str) -> str:
    default = {"agent": "http://127.0.0.1:8081", "shadow": "http://127.0.0.1:8082"}[role]
    return os.environ.get(f"SPIKE_{role.upper()}_URL", default)


def http(
    url: str, body: Mapping[str, Any] | None = None, timeout: float = 1800
) -> tuple[Any, float]:
    """(decoded JSON answer, wall time in ms) of a GET, or a POST when ``body`` is given."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    started = time.perf_counter()
    try:
        with _LOCAL.open(request, timeout=timeout) as r:
            answer = json.load(r)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{url}: HTTP {exc.code}: {exc.read()[:500]!r}") from None
    return answer, (time.perf_counter() - started) * 1000


# ------------------------------------------------------------------ prompts

RAPP_SYSTEM = (
    "You are an rApp in the non-real-time RIC of a 5G network in EN-DC: every UE is "
    "connected to an LTE cell and to an NR cell. Each time you are called, you choose, "
    "for every UE, the fraction of its downlink packets sent over LTE; the rest goes over "
    "NR. 0 sends everything over NR, 1 everything over LTE. Answer only with JSON that "
    "follows the schema."
)

DEVICE_SYSTEM = (
    "You are an agent on a user's device in a 5G network with a MEC host near the base "
    "station and a cloud host farther away. For each task, you choose where it runs: on "
    "the device, at the MEC or in the cloud. A task that runs elsewhere first uploads its "
    "input over the radio and then downloads its result. Answer only with JSON that "
    "follows the schema."
)


def _num(value: float | None, digits: int = 1) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def rapp_messages(obs: Observation, current: Mapping[int, float]) -> list[dict[str, str]]:
    """The rApp's prompt: one line per UE, as compact CSV."""
    lines = [
        f"Time: {obs.t_ms} ms. Report of each UE over the last period: NR SINR (dB), "
        "NR RLC buffer (bytes), LTE SINR (dB), PDCP downlink throughput (Mb/s), PDCP "
        "delay (ms), packets sent over LTE and over NR, and the current LTE fraction.",
        "imsi,nr_sinr_db,nr_buffer_bytes,lte_sinr_db,pdcp_mbps,pdcp_delay_ms,"
        "lte_packets,nr_packets,lte_fraction",
    ]
    for imsi in sorted(obs.ues):
        ue = obs.ues[imsi]
        lines.append(
            ",".join(
                [
                    str(imsi),
                    _num(ue.nr.sinr_db),
                    _num(ue.nr.buffer_bytes, 0),
                    _num(ue.lte.sinr_db),
                    _num(ue.pdcp.tx_mbps, 2),
                    _num(ue.pdcp.delay_ms, 2),
                    _num(ue.pdcp.lte_packets, 0),
                    _num(ue.pdcp.nr_packets, 0),
                    f"{current.get(imsi, 0.5):.2f}",
                ]
            )
        )
    lines.append("Return the LTE fraction of every UE, in the order of the table.")
    return [
        {"role": "system", "content": RAPP_SYSTEM},
        {"role": "user", "content": "\n".join(lines)},
    ]


def rapp_schema(imsis: Sequence[int], objects: bool = False) -> dict[str, Any]:
    """The rApp's answer: the LTE fraction of every UE, in the order of the table.

    ``objects`` is the first form tried, one ``{imsi, lte_fraction}`` object
    per UE; the spike keeps it to compare the tokens of the two forms.
    """
    fraction = {"type": "number", "minimum": 0, "maximum": 1}
    if objects:
        item = {
            "type": "object",
            "properties": {
                "imsi": {"type": "integer", "enum": sorted(imsis)},
                "lte_fraction": fraction,
            },
            "required": ["imsi", "lte_fraction"],
            "additionalProperties": False,
        }
        key = "splits"
    else:
        item, key = fraction, "lte_fraction"
    array = {"type": "array", "minItems": len(imsis), "maxItems": len(imsis), "items": item}
    return {
        "type": "object",
        "properties": {key: array},
        "required": [key],
        "additionalProperties": False,
    }


def parse_rapp(content: str, imsis: Sequence[int]) -> tuple[dict[int, float] | None, str]:
    """(LTE fraction per UE, "") for a valid answer, else (None, why it is invalid)."""
    order = sorted(imsis)
    try:
        answer = json.loads(content)
        if "splits" in answer:
            splits = {int(s["imsi"]): float(s["lte_fraction"]) for s in answer["splits"]}
        else:
            values = [float(v) for v in answer["lte_fraction"]]
            if len(values) != len(order):
                return None, "not one fraction per UE"
            splits = dict(zip(order, values, strict=True))
    except (ValueError, KeyError, TypeError) as exc:
        return None, f"not the schema: {type(exc).__name__}"
    if sorted(splits) != order:
        return None, "not one fraction per UE"
    if not all(0.0 <= f <= 1.0 for f in splits.values()):
        return None, "a fraction outside [0, 1]"
    return splits, ""


def device_messages(task: TaskView, ue: UeReport, edge: EdgeView) -> list[dict[str, str]]:
    """The device agent's prompt for one task: the task, the UE's radio, the nodes."""
    deadline = "none" if task.deadline_ms is None else f"{task.deadline_ms:g} ms"
    lines = [
        f"Time: {edge.t_ms:g} ms. Task {task.task_id} of class {task.task_class}: input "
        f"{task.d_in_bytes} bytes, result {task.d_out_bytes} bytes, deadline {deadline}.",
        f"Your radio: NR SINR {_num(ue.nr.sinr_db)} dB, LTE SINR {_num(ue.lte.sinr_db)} dB, "
        f"PDCP downlink throughput {_num(ue.pdcp.tx_mbps, 2)} Mb/s.",
        "Nodes: slots, busy slots, queued tasks, wait for a free slot (ms), execution "
        "time of this class (ms).",
        "node,slots,busy,queued,wait_ms,exec_ms",
    ]
    for node in edge.nodes.values():
        lines.append(
            f"{node.name},{node.slots},{node.busy_slots},{node.queued},"
            f"{node.backlog_ms:.1f},{node.exec_ms.get(task.task_class, 0):.1f}"
        )
    lines.append("Where does this task run?")
    return [
        {"role": "system", "content": DEVICE_SYSTEM},
        {"role": "user", "content": "\n".join(lines)},
    ]


def device_schema(targets: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"target": {"type": "string", "enum": list(targets)}},
        "required": ["target"],
        "additionalProperties": False,
    }


def chat_request(
    messages: list[dict[str, str]], schema: Mapping[str, Any], seed: int, thinking: bool = False
) -> dict[str, Any]:
    """A request to /v1/chat/completions: JSON schema, sampling and a fixed seed."""
    body: dict[str, Any] = {
        "messages": messages,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "action", "schema": schema},
        },
        "max_tokens": MAX_TOKENS,
        "seed": seed,
        **SAMPLING,
    }
    if not thinking:
        body.update(NO_THINKING)
    return body


# -------------------------------------------------------------------- cache


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ResponseCache:
    """Answers of the LLM servers, one JSON line per request, append only.

    The key is the SHA-256 of the canonical JSON of the model's SHA-256 and the
    request. ``record`` asks the server for what the cache does not have;
    ``replay`` never asks a server and fails on a request it does not have.
    """

    def __init__(self, path: Path, mode: str) -> None:
        if mode not in ("record", "replay"):
            raise ValueError(f"cache mode {mode!r}: use record or replay")
        self.path, self.mode = path, mode
        self.entries: dict[str, dict[str, Any]] = {}
        self.hits = self.misses = 0
        if path.exists():
            for line in path.read_text().splitlines():
                entry = json.loads(line)
                self.entries[entry["key"]] = entry

    @staticmethod
    def key(model_sha256: str, request: Mapping[str, Any]) -> str:
        return hashlib.sha256(
            canonical({"model": model_sha256, "request": request}).encode()
        ).hexdigest()

    def answer(self, url: str, model_sha256: str, request: dict[str, Any]) -> dict[str, Any]:
        key = self.key(model_sha256, request)
        if key in self.entries:
            self.hits += 1
            return self.entries[key]["response"]
        if self.mode == "replay":
            raise LookupError(f"replay: the cache has no answer for request {key[:12]}")
        self.misses += 1
        response, wall_ms = http(f"{url}/v1/chat/completions", request)
        entry = {
            "key": key,
            "model": model_sha256,
            "request": request,
            "response": response,
            "wall_ms": round(wall_ms, 1),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(canonical(entry) + "\n")
            fcntl.flock(fh, fcntl.LOCK_UN)
        self.entries[key] = entry
        return response


# -------------------------------------------------------------------- agent


class LlmSplitAgent(Agent):
    """An LLM rApp that sets every UE's LTE/NR split, with a model shadow.

    Params: ``agent_model`` and ``shadow_model`` (SHA-256 of each GGUF, which
    the cache key carries), ``cache`` (path of the JSONL file). The cache mode
    and the servers come from the environment (SPIKE_CACHE_MODE,
    SPIKE_AGENT_URL, SPIKE_SHADOW_URL), so a recording and its replay have the
    same configuration. Every decision is logged to SPIKE_LOG, if set, with
    fields that do not depend on wall time. An invalid answer is a fallback to
    no action (ADR-0003, decision 7).
    """

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        mode = os.environ.get("SPIKE_CACHE_MODE", "record")
        self.cache = ResponseCache(Path(params["cache"]), mode)
        self.models = {"agent": params["agent_model"], "shadow": params["shadow_model"]}
        self.log = Path(os.environ["SPIKE_LOG"]) if os.environ.get("SPIKE_LOG") else None
        self.seed = self.k = 0
        self.current: dict[int, float] = {}

    def reset(self, seed: int) -> None:
        self.seed, self.k, self.current = seed, 0, {}

    def ask(
        self, role: str, obs: Observation, imsis: list[int]
    ) -> tuple[dict[int, float] | None, str, dict]:
        request = chat_request(
            rapp_messages(obs, self.current), rapp_schema(imsis), seed=self.seed * 100_000 + self.k
        )
        response = self.cache.answer(server_url(role), self.models[role], request)
        content = response["choices"][0]["message"].get("content") or ""
        splits, why = parse_rapp(content, imsis)
        return splits, why, response.get("usage", {})

    def decide(self, obs: Observation) -> Sequence[Action]:
        imsis = sorted(obs.ues)
        if not imsis:
            return []
        self.k += 1
        splits, why, usage = self.ask("agent", obs, imsis)
        shadow, shadow_why, shadow_usage = self.ask("shadow", obs, imsis)
        diff = None
        if splits is not None and shadow is not None:
            diff = sum(abs(splits[i] - shadow[i]) for i in imsis) / len(imsis)
        if self.log is not None:
            with self.log.open("a") as fh:
                fh.write(
                    canonical(
                        {
                            "seed": self.seed,
                            "k": self.k,
                            "t_ms": obs.t_ms,
                            "agent": {"valid": splits is not None, "why": why, "usage": usage},
                            "shadow": {
                                "valid": shadow is not None,
                                "why": shadow_why,
                                "usage": shadow_usage,
                            },
                            "mean_abs_diff": None if diff is None else round(diff, 6),
                        }
                    )
                    + "\n"
                )
        if splits is None:
            return []  # fallback: keep the current splits
        self.current.update(splits)
        return [SetLteSplit(imsi=i, lte_fraction=splits[i]) for i in imsis]
