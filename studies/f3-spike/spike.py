# SPDX-License-Identifier: GPL-2.0-or-later
"""F3 spike: what the LLM agents need from a real inference server (ADR-0003).

A throwaway functional check, not an experiment. Subcommands:

    fetch    download the GGUF files of models.yaml into data/models/ and check them
    server   question 1: answers within the JSON schema, `usage` and `timings`
    prompt   question 3: tokens of the prompts with 6 UEs
    cache    question 4: record through the cache, replay without the servers
    measure  question 2: wall time and memory, on the author's machine
    fit      t_0, r_p and r_d of the LLM profile from a measure folder

The servers are the two llama.cpp services of compose.yaml; see README.md.
Only the standard library, PyYAML and DeltaSim are used.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MODELS_DIR = REPO / "data" / "models"
RESULTS = HERE / "results"
RECORDING = REPO / "data" / "recordings" / "scenario-a-noop"
CHUNK = 1 << 20


# ------------------------------------------------------------------ models


def load_models() -> dict[str, Any]:
    spec = yaml.safe_load((HERE / "models.yaml").read_text())
    spec["by_name"] = {m["name"]: m for m in spec["models"]}
    return spec


def select_models(spec: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    """Models named directly, by pair ('recommended', 'fallback') or 'all'."""
    chosen: list[str] = []
    for name in names:
        if name == "all":
            chosen += [m["name"] for m in spec["models"]]
        elif name in spec["pairs"]:
            chosen += spec["pairs"][name]
        elif name in spec["by_name"]:
            chosen.append(name)
        else:
            known = ", ".join(["all", *spec["pairs"], *spec["by_name"]])
            raise SystemExit(f"unknown model or pair '{name}'; use one of: {known}")
    return [spec["by_name"][n] for n in dict.fromkeys(chosen)]


def sha256_of(path: Path, h: Any = None) -> Any:
    h = h or hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(CHUNK):
            h.update(block)
    return h


def download(repo: str, revision: str, entry: dict[str, Any]) -> None:
    """One file, resumed from its .part if a download was interrupted."""
    dest = MODELS_DIR / entry["file"]
    size, digest = int(entry["size"]), entry["sha256"]
    if dest.exists():
        if dest.stat().st_size == size and sha256_of(dest).hexdigest() == digest:
            print(f"ok      {dest.name} (already here)")
            return
        raise SystemExit(f"{dest} is not the file of models.yaml: delete it and run fetch again")
    part = dest.with_name(dest.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    h = sha256_of(part) if done else hashlib.sha256()
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{entry['file']}"
    headers = {"User-Agent": "deltasim-f3-spike"}
    if done:
        headers["Range"] = f"bytes={done}-"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
        if done and r.status != 206:  # the server ignored the range: start over
            done, h = 0, hashlib.sha256()
        with part.open("ab" if done else "wb") as out:
            step = max(size // 10, 1)
            mark = done // step
            resumed = f", resuming at {done / 1e9:.2f} GB" if done else ""
            print(
                f"get     {dest.name} ({size / 1e9:.2f} GB) from {repo}@{revision[:7]}{resumed}",
                flush=True,
            )
            while block := r.read(CHUNK):
                out.write(block)
                h.update(block)
                done += len(block)
                if done // step > mark:
                    mark = done // step
                    print(f"        {dest.name}: {min(done / size, 1):.0%}", flush=True)
    if done != size or h.hexdigest() != digest:
        part.unlink()
        raise SystemExit(f"{dest.name}: wrong size or SHA-256 after the download; run fetch again")
    os.replace(part, dest)
    print(f"ok      {dest.name} (SHA-256 checked)")


def cmd_fetch(args: argparse.Namespace) -> None:
    spec = load_models()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    for model in select_models(spec, args.models):
        for entry in model["files"]:
            download(model["repo"], model["revision"], entry)
    print(f"done in {time.monotonic() - started:.0f} s; files in {MODELS_DIR}")


# ------------------------------------------------------------- shared parts


def served_model(spec: dict[str, Any], role: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """(entry of models.yaml, /props) of the model a server has loaded."""
    from spike_agent import http, server_url

    try:
        props, _ = http(f"{server_url(role)}/props", timeout=10)
    except OSError as exc:
        raise SystemExit(
            f"the {role} server at {server_url(role)} does not answer ({exc}); start it with\n"
            "  docker compose -f studies/f3-spike/compose.yaml up -d --wait"
        ) from None
    served = Path(props["model_path"]).name
    for model in spec["models"]:
        if served in [f["file"] for f in model["files"]]:
            return model, props
    raise SystemExit(f"the {role} server runs {served}, which is not in models.yaml")


def observations() -> Iterator[Any]:
    """Every observation of the scenario A recording (6 UEs, 100 ms, 10 s)."""
    from deltasim.backends.replay import ReplayBackend
    from deltasim.env import EdgeAgenticEnv

    config = yaml.safe_load((RECORDING / "config.resolved.yaml").read_text())
    with tempfile.TemporaryDirectory() as workdir:
        env = EdgeAgenticEnv(
            ReplayBackend(RECORDING, int(config["control_period_ms"]), int(config["sim_time_ms"]))
        )
        obs = env.reset(int(config["seeds"][0]), Path(workdir))
        while True:
            yield obs
            result = env.step([])
            if result.done:
                break
            obs = result.observation
        env.close()


def with_ues(count: int) -> list[Any]:
    """Observations in which every one of the ``count`` UEs has a fresh NR report."""
    return [
        o
        for o in observations()
        if len(o.ues) == count
        and all(u.t_ms == o.t_ms and u.nr.sinr_db is not None for u in o.ues.values())
    ]


def device_example(obs: Any) -> tuple[Any, Any, Any]:
    """A task, its UE and the edge, for the device agent's prompt.

    The task is MobileNetV2 at 224x224 (configs/task-classes); the node values
    are test values, enough to count the tokens of the prompt.
    """
    from deltasim.types import EdgeView, NodeView, TaskView

    imsi = min(obs.ues)
    task = TaskView(
        task_id=17,
        imsi=imsi,
        task_class="mobilenetv2-224",
        d_in_bytes=150528,
        d_out_bytes=4000,
        deadline_ms=200.0,
        arrival_ms=float(obs.t_ms),
    )
    nodes = {
        "device": NodeView("device", "ue", 1, 1, 0, 140.0, {"mobilenetv2-224": 180.0}),
        "mec": NodeView("mec", "host", 4, 3, 2, 35.5, {"mobilenetv2-224": 20.0}),
        "cloud": NodeView("cloud", "host", 16, 2, 0, 0.0, {"mobilenetv2-224": 5.0}),
    }
    return task, obs.ues[imsi], EdgeView(t_ms=float(obs.t_ms), nodes=nodes)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path.relative_to(REPO) if path.is_relative_to(REPO) else path}")


def answer_row(
    role: str,
    model: str,
    prompt: str,
    thinking: str,
    i: int,
    response: dict[str, Any],
    wall_ms: float,
    valid: bool,
    why: str,
) -> dict[str, Any]:
    message = response["choices"][0]["message"]
    content = message.get("content") or ""
    usage, timings = response.get("usage") or {}, response.get("timings") or {}
    return {
        "role": role,
        "model": model,
        "prompt": prompt,
        "thinking": thinking,
        "i": i,
        "valid": valid,
        "why": why,
        "think_in_answer": "<think>" in content or bool(message.get("reasoning_content")),
        "usage": bool(usage),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "timings": bool(timings),
        "prompt_ms": timings.get("prompt_ms"),
        "predicted_ms": timings.get("predicted_ms"),
        "wall_ms": round(wall_ms, 1),
        "finish_reason": response["choices"][0].get("finish_reason"),
    }


# --------------------------------------------------------------- question 1


def cmd_server(args: argparse.Namespace) -> None:
    """Answers within the JSON schema, with `usage` and `timings`, thinking off."""
    from spike_agent import (
        chat_request,
        device_messages,
        device_schema,
        http,
        parse_rapp,
        rapp_messages,
        rapp_schema,
        server_url,
    )

    spec = load_models()
    pool = with_ues(6)
    rows = []
    for role in args.roles:
        model, _ = served_model(spec, role)
        url = server_url(role)
        print(
            f"{role}: {model['name']}, {args.n} rApp and {args.n_device} device requests",
            flush=True,
        )
        for i in range(args.n):
            obs = pool[i * len(pool) // args.n]
            imsis = sorted(obs.ues)
            request = chat_request(rapp_messages(obs, {}), rapp_schema(imsis), seed=i)
            response, wall = http(f"{url}/v1/chat/completions", request)
            splits, why = parse_rapp(response["choices"][0]["message"].get("content") or "", imsis)
            rows.append(
                answer_row(
                    role, model["name"], "rapp", "off", i, response, wall, splits is not None, why
                )
            )
        targets = ["device", "mec", "cloud"]
        for i in range(args.n_device):
            task, ue, edge = device_example(pool[i * len(pool) // max(args.n_device, 1)])
            request = chat_request(device_messages(task, ue, edge), device_schema(targets), seed=i)
            response, wall = http(f"{url}/v1/chat/completions", request)
            content = response["choices"][0]["message"].get("content") or ""
            try:
                valid, why = json.loads(content).get("target") in targets, ""
            except (ValueError, AttributeError):
                valid, why = False, "not JSON"
            rows.append(
                answer_row(role, model["name"], "device", "off", i, response, wall, valid, why)
            )
        for i in range(args.n_objects):  # the first form of the answer, for comparison
            obs = pool[i]
            imsis = sorted(obs.ues)
            request = chat_request(rapp_messages(obs, {}), rapp_schema(imsis, objects=True), seed=i)
            response, wall = http(f"{url}/v1/chat/completions", request)
            splits, why = parse_rapp(response["choices"][0]["message"].get("content") or "", imsis)
            rows.append(
                answer_row(
                    role,
                    model["name"],
                    "rapp-objects",
                    "off",
                    i,
                    response,
                    wall,
                    splits is not None,
                    why,
                )
            )
        for i in range(args.n_thinking):  # the chat template's default, for comparison
            obs = pool[i]
            imsis = sorted(obs.ues)
            request = chat_request(
                rapp_messages(obs, {}), rapp_schema(imsis), seed=i, thinking=True
            )
            response, wall = http(f"{url}/v1/chat/completions", request)
            splits, why = parse_rapp(response["choices"][0]["message"].get("content") or "", imsis)
            rows.append(
                answer_row(
                    role,
                    model["name"],
                    "rapp",
                    "default",
                    i,
                    response,
                    wall,
                    splits is not None,
                    why,
                )
            )
    write_csv(args.out / "server.csv", rows)
    for role in args.roles:
        for prompt, thinking in (
            ("rapp", "off"),
            ("device", "off"),
            ("rapp-objects", "off"),
            ("rapp", "default"),
        ):
            sel = [
                r
                for r in rows
                if r["role"] == role and r["prompt"] == prompt and r["thinking"] == thinking
            ]
            if sel:
                print(
                    f"{role} {prompt} thinking={thinking}: "
                    f"{sum(r['valid'] for r in sel)}/{len(sel)} valid, "
                    f"usage {sum(r['usage'] for r in sel)}/{len(sel)}, "
                    f"timings {sum(r['timings'] for r in sel)}/{len(sel)}, "
                    f"<think> {sum(r['think_in_answer'] for r in sel)}, "
                    "completion tokens "
                    f"{statistics.mean(r['completion_tokens'] or 0 for r in sel):.0f} "
                    f"(max {max(r['completion_tokens'] or 0 for r in sel)}), "
                    f"wall {statistics.mean(r['wall_ms'] for r in sel) / 1000:.1f} s"
                )


# --------------------------------------------------------------- question 3


def cmd_prompt(args: argparse.Namespace) -> None:
    """Tokens of the rApp's and the device agent's prompts, by each server."""
    from spike_agent import (
        NO_THINKING,
        chat_request,
        device_messages,
        device_schema,
        http,
        rapp_messages,
        rapp_schema,
        server_url,
    )

    spec = load_models()
    pool = with_ues(6)
    picks = [pool[0], pool[len(pool) // 2], pool[-1]]
    prompts = []
    for obs in picks:
        imsis = sorted(obs.ues)
        prompts.append(
            ("rapp", obs.t_ms, rapp_messages(obs, {i: 0.5 for i in imsis}), rapp_schema(imsis))
        )
        task, ue, edge = device_example(obs)
        prompts.append(
            (
                "device",
                obs.t_ms,
                device_messages(task, ue, edge),
                device_schema(["device", "mec", "cloud"]),
            )
        )
    folder = args.out / "prompts"
    folder.mkdir(parents=True, exist_ok=True)
    for kind in ("rapp", "device"):
        # the middle of the run: at its start, the UEs have received nothing yet
        _, t_ms, messages, schema = next(
            p for p in prompts if p[0] == kind and p[1] == picks[1].t_ms
        )
        text = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
        (folder / f"{kind}.txt").write_text(
            f"{text}\n\n[JSON schema]\n{json.dumps(schema, indent=2)}\n"
        )
    rows, user_tokens = [], {}
    for role in args.roles:
        model, _ = served_model(spec, role)
        url = server_url(role)
        for kind, t_ms, messages, schema in prompts:
            request = {**chat_request(messages, schema, seed=0), "max_tokens": 1}
            response, _ = http(f"{url}/v1/chat/completions", request)
            templated, _ = http(f"{url}/apply-template", {"messages": messages, **NO_THINKING})
            tokens, _ = http(f"{url}/tokenize", {"content": messages[1]["content"]})
            user_tokens[(role, kind, t_ms)] = tokens["tokens"]
            rows.append(
                {
                    "role": role,
                    "model": model["name"],
                    "prompt": kind,
                    "t_ms": t_ms,
                    "chars": sum(len(m["content"]) for m in messages),
                    "prompt_tokens": response["usage"]["prompt_tokens"],
                    "template_tokens": len(
                        http(f"{url}/tokenize", {"content": templated["prompt"]})[0]["tokens"]
                    ),
                    "user_tokens": len(tokens["tokens"]),
                }
            )
    write_csv(args.out / "prompt.csv", rows)
    for row in rows:
        print(
            f"{row['role']:6} {row['model']:22} {row['prompt']:6} t={row['t_ms']:5} ms: "
            f"{row['prompt_tokens']} prompt tokens ({row['user_tokens']} in the observation)"
        )
    if len(args.roles) == 2:
        same = all(
            user_tokens[("agent", k, t)] == user_tokens[("shadow", k, t)] for k, t, _, _ in prompts
        )
        print(f"same tokens on both servers: {same}")


# --------------------------------------------------------------- question 4


def compare_runs(a: Path, b: Path) -> list[dict[str, Any]]:
    """File by file: byte-identical, or identical once the wall-time fields are dropped."""
    rows = []
    for path in sorted(p for p in a.rglob("*") if p.is_file()):
        rel = path.relative_to(a)
        other = b / rel
        if not other.exists():
            rows.append({"file": str(rel), "identical": False, "without_wall_time": False})
            continue
        same = path.read_bytes() == other.read_bytes()
        rows.append(
            {
                "file": str(rel),
                "identical": same,
                "without_wall_time": same or strip_wall(path) == strip_wall(other),
            }
        )
    return rows


def strip_wall(path: Path) -> Any:
    """The content of a file without what depends on wall time or the clock."""
    # "files": the manifest's hashes of the files, which are compared one by one
    clock = ("wall", "started", "finished", "created", "duration", "run_dir", "host", "files")
    if path.suffix == ".csv":
        with path.open() as fh:
            return [
                {k: v for k, v in row.items() if not k.startswith("wall_")}
                for row in csv.DictReader(fh)
            ]
    if path.suffix == ".json":

        def drop(obj: Any) -> Any:
            if isinstance(obj, dict):
                return {k: drop(v) for k, v in obj.items() if not any(c in k for c in clock)}
            if isinstance(obj, list):
                return [drop(v) for v in obj]
            return obj

        return drop(json.loads(path.read_text()))
    return path.read_bytes()


def without_cached_tokens(log: str) -> list[Any]:
    def drop(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: drop(v) for k, v in obj.items() if k != "prompt_tokens_details"}
        return obj

    return [drop(json.loads(line)) for line in log.splitlines()]


def cmd_cache(args: argparse.Namespace) -> None:
    """Record through the cache twice, then replay with no server; compare the runs."""
    from spike_agent import ResponseCache

    from deltasim.config.loader import load_experiment
    from deltasim.runner import run_experiment

    spec = load_models()
    agent, _ = served_model(spec, "agent")
    shadow, _ = served_model(spec, "shadow")
    work = REPO / "runs" / "f3-spike"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    configs = work / "configs"
    shutil.copytree(REPO / "configs", configs)
    experiment = configs / "experiments" / "f3-spike-cache.yaml"
    experiment.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "name": "f3-spike-cache",
                "description": "F3 spike, question 4: an LLM rApp on the scenario A recording.",
                "backend": "replay",
                "replay": {"run": "data/recordings/scenario-a-noop"},
                "scenario": {"ref": "scenario-a", "params": {"sim_time_s": args.sim_time_s}},
                "episode": {"control_period_ms": 100},
                "agents": [{"ref": "f3-spike-llm", "period_ms": args.period_ms, "decision_ms": 50}],
                "degradations": [],
                "seeds": [1],
                "output": {"root": "runs"},
            },
            sort_keys=False,
        )
    )
    os.chdir(REPO)  # relative paths of the configuration (recording, cache)
    runs = {}
    for name, mode, cache in (
        ("record-a", "record", "a"),
        ("record-b", "record", "b"),
        ("replay-a", "replay", "a"),
    ):
        (configs / "agents" / "f3-spike-llm.yaml").write_text(
            yaml.safe_dump(
                {
                    "schema_version": 1,
                    "name": "f3-spike-llm",
                    "kind": "spike_agent:LlmSplitAgent",
                    "description": "Throwaway LLM rApp of the F3 spike (studies/f3-spike).",
                    "params": {
                        "agent_model": agent["files"][0]["sha256"],
                        "shadow_model": shadow["files"][0]["sha256"],
                        "cache": f"runs/f3-spike/cache-{cache}.jsonl",
                    },
                },
                sort_keys=False,
            )
        )
        os.environ["SPIKE_CACHE_MODE"] = mode
        os.environ["SPIKE_LOG"] = str(work / f"{name}.decisions.jsonl")
        if mode == "replay":  # nothing listens here: a request to a server would fail
            os.environ["SPIKE_AGENT_URL"] = os.environ["SPIKE_SHADOW_URL"] = "http://127.0.0.1:9"
        started = time.monotonic()
        resolved = load_experiment(experiment, configs_dir=configs)
        runs[name] = run_experiment(resolved, output_root=work / name)
        cache_file = work / f"cache-{cache}.jsonl"
        n = len(ResponseCache(cache_file, "replay").entries)
        print(
            f"{name}: {time.monotonic() - started:.1f} s wall, "
            f"cache {cache_file.name} has {n} answers",
            flush=True,
        )
    rows = []
    for a, b in (("record-a", "replay-a"), ("record-a", "record-b")):
        for row in compare_runs(runs[a], runs[b]):
            rows.append({"runs": f"{a} vs {b}", **row})
        logs = [(work / f"{n}.decisions.jsonl").read_text() for n in (a, b)]
        rows.append(
            {
                "runs": f"{a} vs {b}",
                "file": "decisions.jsonl (agent log)",
                "identical": logs[0] == logs[1],
                "without_wall_time": logs[0] == logs[1],
            }
        )
        # cached_tokens: how much of the prompt the server's slot reused, which
        # depends on the server's state (the previous request), not on the request
        same = [without_cached_tokens(log) for log in logs]
        rows.append(
            {
                "runs": f"{a} vs {b}",
                "file": "decisions.jsonl without cached_tokens",
                "identical": same[0] == same[1],
                "without_wall_time": same[0] == same[1],
            }
        )
    write_csv(args.out / "cache.csv", rows)
    for row in rows:
        print(
            f"{row['runs']:22} {row['file']:40} identical={row['identical']} "
            f"without wall time={row['without_wall_time']}"
        )
    shutil.copy(work / "record-a.decisions.jsonl", args.out / "cache-decisions.jsonl")


# --------------------------------------------------------------- question 2


def machine_info() -> dict[str, Any]:
    """The machine, with nothing personal: CPU, cores, memory, kernel, Docker."""
    cpuinfo = Path("/proc/cpuinfo").read_text()
    names = [
        line.split(":", 1)[1].strip()
        for line in cpuinfo.splitlines()
        if line.startswith("model name")
    ]
    pairs = set()
    physical = core = None
    for line in cpuinfo.splitlines():
        if line.startswith("physical id"):
            physical = line.split(":")[1].strip()
        elif line.startswith("core id"):
            core = line.split(":")[1].strip()
            pairs.add((physical, core))
    try:
        docker = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=20,
        ).stdout.strip()
    except OSError:
        docker = ""
    return {
        "cpu": names[0] if names else platform.processor(),
        "logical_cpus": os.cpu_count(),
        "physical_cores": len(pairs) or None,
        "mem_total_gb": round(meminfo("MemTotal") / 1e9, 2),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "docker": docker,
    }


def meminfo(field: str) -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(field + ":"):
            return int(line.split()[1]) * 1024
    return 0


def container_memory() -> dict[str, dict[str, float]]:
    """Resident memory of each server of compose.yaml, in GB, from /proc in its container.

    ``anon_gb`` is the server's own memory (weights repacked for the CPU, KV
    cache, buffers); ``file_gb`` are pages of the GGUF file mapped from disk,
    which the kernel can drop when memory runs short. `docker stats` adds the
    two, so it overstates what a server needs.
    """
    out: dict[str, dict[str, float]] = {}
    for role in ("agent", "shadow"):
        name = f"f3-spike-{role}-1"
        try:
            done = subprocess.run(
                ["docker", "exec", name, "sh", "-c", "cat /proc/$(pidof llama-server)/status"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"warning: no memory of {name}: {exc}", file=sys.stderr)
            continue
        status = done.stdout
        if done.returncode != 0:
            print(f"warning: no memory of {name}: {done.stderr.strip()}", file=sys.stderr)
            continue
        fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
        if "RssAnon" in fields:
            out[name] = {
                "anon_gb": round(int(fields["RssAnon"].split()[0]) * 1024 / 1e9, 2),
                "file_gb": round(int(fields["RssFile"].split()[0]) * 1024 / 1e9, 2),
            }
    return out


def cmd_measure(args: argparse.Namespace) -> None:
    """Wall time per call over a grid of exact input and output sizes, and memory."""
    from spike_agent import http, rapp_messages, server_url

    spec = load_models()
    info: dict[str, Any] = {"machine": machine_info(), "servers": {}, "memory": {}}
    # Token ids to fill the prompts: a real rApp prompt, repeated, cut to n_in.
    text = "\n".join(m["content"] for m in rapp_messages(with_ues(6)[0], {}))
    roles = {}
    for role in args.roles:
        model, props = served_model(spec, role)
        url = server_url(role)
        ids = http(f"{url}/tokenize", {"content": text})[0]["tokens"]
        roles[role] = (model, url, ids)
        info["servers"][role] = {
            "model": model["name"],
            "file": Path(props["model_path"]).name,
            "build": props.get("build_info"),
            "n_ctx": props.get("default_generation_settings", {}).get("n_ctx"),
            "slots": props.get("total_slots"),
        }
    args.out.mkdir(parents=True, exist_ok=True)
    info["memory"]["available_gb_at_start"] = round(meminfo("MemAvailable") / 1e9, 2)
    info["memory"]["containers_at_start"] = container_memory()

    def call(role: str, n_in: int, n_out: int) -> tuple[dict[str, Any], float]:
        _, url, ids = roles[role]
        prompt = (ids * (n_in // len(ids) + 1))[:n_in]
        body = {
            "prompt": prompt,
            "n_predict": n_out,
            "ignore_eos": True,
            "cache_prompt": False,
            "temperature": 0.0,
            "seed": 1,
        }
        return http(f"{url}/completion", body)

    for role in roles:  # the first call also pages the model in from disk
        _, wall = call(role, 64, 8)
        info["servers"][role]["first_call_ms"] = round(wall, 1)
    grid = [(n_in, n_out) for n_in in args.n_in for n_out in args.n_out]
    total = len(grid) * len(roles) * args.reps
    rows, done, started = [], 0, time.monotonic()
    rng = random.Random(1)
    for rep in range(1, args.reps + 1):
        order = grid[:]
        rng.shuffle(order)  # no size always runs first or last
        for n_in, n_out in order:
            for role in roles:
                answer, wall = call(role, n_in, n_out)
                t = answer.get("timings", {})
                rows.append(
                    {
                        "role": role,
                        "model": roles[role][0]["name"],
                        "n_in": n_in,
                        "n_out": n_out,
                        "rep": rep,
                        "prompt_n": t.get("prompt_n"),
                        "prompt_ms": t.get("prompt_ms"),
                        "predicted_n": t.get("predicted_n"),
                        "predicted_ms": t.get("predicted_ms"),
                        "wall_ms": round(wall, 1),
                    }
                )
                done += 1
                print(
                    f"[{done}/{total}] {role} n_in={n_in} n_out={n_out}: {wall / 1000:.1f} s",
                    flush=True,
                )
    info["memory"]["available_gb_at_end"] = round(meminfo("MemAvailable") / 1e9, 2)
    info["memory"]["containers_at_end"] = container_memory()
    info["wall_s"] = round(time.monotonic() - started, 1)
    write_csv(args.out / "measure.csv", rows)
    (args.out / "machine.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"wrote {args.out / 'machine.json'}; {info['wall_s']:.0f} s in all")


# ---------------------------------------------------------------------- fit


def cmd_fit(args: argparse.Namespace) -> None:
    """The measured mode of the LLM profile, Δ_inf = t_0 + n_in / r_p + n_out / r_d.

    r_p and r_d come from the server's own timings of each phase (prefill and
    decode, summed over the calls), and t_0 is what the wall time adds to the
    two phases (median). A regression on the wall time alone gives a negative
    t_0, because decoding slows down as the input grows: the term of Wilkins
    et al. in n_in × n_out, which the profile leaves out (ADR-0003, decision
    5). The table shows how far the profile is from each call and how much a
    token of decode costs at the shortest and at the longest input.

    With --n-in, only the calls with those input sizes are used, for example
    the sizes of the agents' prompts; the files then say so in their names.
    """
    with (args.dir / "measure.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    if args.n_in:
        rows = [r for r in rows if int(r["n_in"]) in args.n_in]
        if not rows:
            raise SystemExit(f"no calls with n_in in {args.n_in} in {args.dir / 'measure.csv'}")
    lines = [
        "| model | t_0 (ms) | r_p (tokens/s) | r_d (tokens/s) | profile vs wall time, "
        "median and largest error | decode ms/token at the shortest and longest input | "
        "largest spread of a cell's repetitions | "
        f"rApp call ({args.rapp[0]} in, {args.rapp[1]} out) | "
        f"device call ({args.device[0]} in, {args.device[1]} out) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    out = {}
    for model in dict.fromkeys(r["model"] for r in rows):
        sel = [r for r in rows if r["model"] == model]
        r_p = sum(int(r["prompt_n"]) for r in sel) / sum(float(r["prompt_ms"]) for r in sel) * 1000
        r_d = (
            sum(int(r["predicted_n"]) for r in sel)
            / sum(float(r["predicted_ms"]) for r in sel)
            * 1000
        )
        t0 = statistics.median(
            float(r["wall_ms"]) - float(r["prompt_ms"]) - float(r["predicted_ms"]) for r in sel
        )

        def profile(
            n_in: float, n_out: float, t0: float = t0, r_p: float = r_p, r_d: float = r_d
        ) -> float:
            return t0 + n_in / r_p * 1000 + n_out / r_d * 1000

        errors = [
            abs(profile(int(r["n_in"]), int(r["n_out"])) - float(r["wall_ms"]))
            / float(r["wall_ms"])
            for r in sel
        ]
        per_token = {}
        for n_in in sorted({int(r["n_in"]) for r in sel}):
            dec = [
                float(r["predicted_ms"]) / int(r["predicted_n"])
                for r in sel
                if int(r["n_in"]) == n_in
            ]
            per_token[n_in] = statistics.mean(dec)
        spread = 0.0
        for cell in {(r["n_in"], r["n_out"]) for r in sel}:
            walls = [float(r["wall_ms"]) for r in sel if (r["n_in"], r["n_out"]) == cell]
            if len(walls) > 1:
                spread = max(spread, (max(walls) - min(walls)) / statistics.mean(walls))
        lo, hi = min(per_token), max(per_token)
        rapp_s = profile(*args.rapp) / 1000
        device_s = profile(*args.device) / 1000
        out[model] = {
            "t0_ms": t0,
            "r_p": r_p,
            "r_d": r_d,
            "median_rel_error": statistics.median(errors),
            "largest_rel_error": max(errors),
            "decode_ms_per_token": per_token,
            "largest_spread": spread,
            "rapp_call_s": rapp_s,
            "device_call_s": device_s,
        }
        lines.append(
            f"| {model} | {t0:.0f} | {r_p:.1f} | {r_d:.2f} | "
            f"{statistics.median(errors):.0%}, {max(errors):.0%} | "
            f"{per_token[lo]:.0f} at {lo}, {per_token[hi]:.0f} at {hi} | {spread:.0%} | "
            f"{rapp_s:.1f} s | {device_s:.1f} s |"
        )
    table = "\n".join(lines)
    print(table)
    name = "fit" + "".join(f"-{n}" for n in sorted(args.n_in or []))
    (args.dir / f"{name}.md").write_text(table + "\n")
    (args.dir / f"{name}.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {args.dir / name}.md and {name}.json")


# --------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("fetch", help="download and check the GGUF files")
    p.add_argument(
        "models",
        nargs="*",
        default=["recommended"],
        help="model names, a pair (recommended, fallback) or all; default: recommended",
    )
    p.set_defaults(func=cmd_fetch)

    roles = {
        "nargs": "+",
        "default": ["agent", "shadow"],
        "choices": ["agent", "shadow"],
        "help": "servers to use (default: both)",
    }
    p = sub.add_parser("server", help="question 1: JSON schema, usage, timings")
    p.add_argument("--roles", **roles)
    p.add_argument("-n", type=int, default=50, help="rApp requests per server (default 50)")
    p.add_argument(
        "--n-device", type=int, default=10, help="device requests per server (default 10)"
    )
    p.add_argument(
        "--n-thinking",
        type=int,
        default=3,
        help="rApp requests with the template's default thinking (default 3)",
    )
    p.add_argument(
        "--n-objects",
        type=int,
        default=3,
        help="rApp requests with one object per UE in the answer (default 3)",
    )
    p.add_argument("--out", type=Path, default=RESULTS)
    p.set_defaults(func=cmd_server)

    p = sub.add_parser("prompt", help="question 3: tokens of the prompts")
    p.add_argument("--roles", **roles)
    p.add_argument("--out", type=Path, default=RESULTS)
    p.set_defaults(func=cmd_prompt)

    p = sub.add_parser("cache", help="question 4: record, then replay without servers")
    p.add_argument("--sim-time-s", type=float, default=5.0)
    p.add_argument("--period-ms", type=int, default=1000, help="the rApp's period (default 1000)")
    p.add_argument("--out", type=Path, default=RESULTS)
    p.set_defaults(func=cmd_cache)

    p = sub.add_parser("measure", help="question 2: wall time and memory")
    p.add_argument("--roles", **roles)
    p.add_argument("--n-in", type=int, nargs="+", default=[128, 512, 1024, 2048])
    p.add_argument("--n-out", type=int, nargs="+", default=[16, 64, 128])
    p.add_argument("--reps", type=int, default=3)
    p.add_argument(
        "--out", type=Path, required=True, help="folder for measure.csv and machine.json"
    )
    p.set_defaults(func=cmd_measure)

    p = sub.add_parser("fit", help="t_0, r_p, r_d from a measure folder")
    p.add_argument("dir", type=Path)
    p.add_argument(
        "--rapp",
        type=int,
        nargs=2,
        default=[420, 55],
        metavar=("N_IN", "N_OUT"),
        help="tokens of an rApp call (default: the largest of questions 1 and 3)",
    )
    p.add_argument(
        "--device",
        type=int,
        nargs=2,
        default=[285, 11],
        metavar=("N_IN", "N_OUT"),
        help="tokens of a device call (default: the largest of questions 1 and 3)",
    )
    p.add_argument(
        "--n-in",
        type=int,
        nargs="+",
        metavar="N",
        help="fit only the calls with these input sizes (default: all)",
    )
    p.set_defaults(func=cmd_fit)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
