# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G3: the four checks of ADR-0003 (decision 9) on the runs of gate.py.

    uv run python studies/f3-gate/analyze.py
    uv run python studies/f3-gate/analyze.py --self-check

Reads runs/f3-gate/{record,replay}/<experiment>-s<seed>/ and writes results/:
runs.csv (one row per run: G3.1, G3.2 and the shadows' agreement),
decisions.csv (G3.3, one row per decision), mec_tasks.csv and inferences.csv
(G3.4 and the figure) and report.md.

- G3.1: every recorded run ended ok.
- G3.2: each replay asked no server, and each of its files is the
  recording's, byte for byte, except a closed list of fields (EXCLUDED, also
  in the report): the wall times, where each answer came from, the run's
  folder and nsoran's run id, and in manifest.json the times, the cache's
  mode and state and the ids the servers listed.
- G3.3: each decision is worked out again from the YAML of its LLM and
  device profiles, the registry's size of the model, the cache's tokens and
  the formulas of docs/explanation/time-model.md, with no code of deltasim:
  its calls and tokens, the parts of Δ to the nanosecond, its instants, an
  agent that never starts while busy, the energy of the inference, the
  fallback of an invalid answer, t_apply of its actions, and the model and
  observation each shadow asked on. --self-check first plants two errors
  in a copy of a run (Δ off by 1 ns, a t_apply off by 1 ms) and fails
  unless exactly those two are found.
- G3.4: in each seed, the tasks that reach the MEC while the rApp's
  inference holds one of its slots wait longer with the rApp at the MEC than
  with it in the cloud, and every wait of a job at the MEC has its cause:
  every slot was busy when the job arrived, and it started when a job ended.

With no recording under --runs, as after replaying the published caches,
G3.1 and G3.2 are not checked, the results go to <runs>/analysis/, not
results/, and each run is compared with the published results/ instead: its
KPM hash and counts in runs.csv, its rows of decisions.csv and, per seed,
the rows of mec_tasks.csv. Any --out other than results/ gets the same
comparison.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import shutil
import sys
import tempfile
import tomllib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RUNS = REPO / "runs" / "f3-gate"
RESULTS = HERE / "results"
EXPERIMENTS = ("f3-llm-rapp-split", "f3-b-rapp-cloud", "f3-b-rapp-mec", "f3-b-device")
SEEDS = (1, 2, 3)
MODES = ("record", "replay")
DECISION_DELAY_MS = 5  # t_dec = k·T + 5 ms (time-model.md)

# ---------------------------------------------------------------- G3.2's closed list

# blocked_us: the wall time ns-3 waited for Python at a pause (ns3/<run id>/pauses.csv).
WALL = {"wall_time_s", "wall_per_sim_s", "wall_backend_s", "wall_agents_s", "wall_ms", "blocked_us"}
CACHE = {"cache", "cache_hits", "cache_misses", "llm_cache_hits", "llm_cache_misses"}
EXCLUDED = {
    "columns of every CSV file": sorted(WALL | CACHE),
    "fields of llm_calls.jsonl": ["cache", "wall_ms"],
    "fields of episode.json": [
        *sorted(WALL),
        "wall_task_decisions_s",
        "llm_cache_hits",
        "llm_cache_misses",
        "llm.cache_hits",
        "llm.cache_misses",
        "ns3_workdir (the run's folder and nsoran's run id)",
        "nsoran_run_id",
    ],
    "fields of manifest.json": [
        "started_utc",
        "finished_utc",
        "episodes[].wall_time_s",
        "llm.cache_mode",
        "llm.cache (its state at the start and the end)",
        "llm.cache_hits",
        "llm.cache_misses",
        "llm.models[].served",
        "files[<a file with an excluded column or field>]",
    ],
    "paths": ["the run's folder (<timestamp>-<config>)", "ns3/<nsoran run id>/"],
}
"""What may differ between a recording and its replay; everything else must not."""


# ---------------------------------------------------------------- reading


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def ns(value: str) -> int:
    """Milliseconds as written (at most 6 decimals) to integer nanoseconds."""
    exact = Decimal(value) * 1_000_000
    if exact != exact.to_integral_value():
        raise ValueError(f"{value} ms is not a whole number of nanoseconds")
    return int(exact)


def ms(value_ns: int) -> str:
    return f"{value_ns / 1e6:.6f}"


def run_dir(root: Path, mode: str, experiment: str, seed: int) -> Path | None:
    """The one run folder of an experiment and seed, if it exists."""
    found = sorted((root / mode / f"{experiment}-s{seed}").glob(f"{experiment}/*/manifest.json"))
    return found[-1].parent if found else None


def repo_path(path: str) -> Path:
    """A path a run recorded, inside the container (/work/...) or here."""
    if path.startswith("/work/"):
        return REPO / path.removeprefix("/work/")
    return Path(path) if Path(path).is_absolute() else REPO / path


def read_cache(path: Path) -> dict[str, dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as f:  # type: ignore[operator]
        return {entry["key"]: entry for entry in map(json.loads, f) if entry}


def frac(value: Any) -> Fraction:
    """A YAML number as the exact decimal it was written as."""
    return Fraction(str(value))


@dataclass
class Run:
    """The files of one recorded run that G3.3 and G3.4 read."""

    experiment: str
    seed: int
    path: Path
    config: dict[str, Any]
    manifest: dict[str, Any]
    decisions: list[dict[str, str]]
    actions: list[dict[str, str]]
    shadows: list[dict[str, str]]
    calls: list[dict[str, Any]]
    observations: dict[tuple[int, int], dict[str, str]]
    tasks: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def load(cls, experiment: str, seed: int, path: Path) -> Run:
        episode = path / f"seed-{seed:04d}"
        observations = {
            (ns(r["t_ms"]), int(r["imsi"])): r for r in read_csv(episode / "observations.csv")
        }
        tasks = read_csv(episode / "tasks.csv") if (episode / "tasks.csv").exists() else []
        calls = [
            json.loads(line) for line in (episode / "llm_calls.jsonl").read_text().splitlines()
        ]
        return cls(
            experiment,
            seed,
            path,
            yaml.safe_load((path / "config.resolved.yaml").read_text()),
            json.loads((path / "manifest.json").read_text()),
            read_csv(episode / "decisions.csv"),
            read_csv(episode / "actions.csv"),
            read_csv(episode / "shadows.csv"),
            calls,
            observations,
            tasks,
        )


# ---------------------------------------------------------------- G3.2


def files(root: Path) -> dict[str, Path]:
    """Every file under a run's folder, by path, with nsoran's run id replaced."""
    out = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        parts = list(path.relative_to(root).parts)
        if len(parts) > 2 and parts[1] == "ns3":
            parts[2] = "<run id>"
        out["/".join(parts)] = path
    return out


def csv_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], []
    keep = [i for i, name in enumerate(rows[0]) if name not in WALL | CACHE]
    return [rows[0][i] for i in keep], [[r[i] for i in keep] for r in rows[1:]]


def drop(data: dict[str, Any], dotted: Iterable[str]) -> dict[str, Any]:
    """A copy without the dotted keys (``llm.cache``)."""
    out = json.loads(json.dumps(data))
    for key in dotted:
        node = out
        *parents, last = key.split(".")
        for part in parents:
            node = node.get(part) if isinstance(node, dict) else None
            if node is None:
                break
        if isinstance(node, dict):
            node.pop(last, None)
    return out


def comparable_manifest(manifest: dict[str, Any], with_excluded: set[str]) -> dict[str, Any]:
    out = drop(
        manifest,
        [
            "started_utc",
            "finished_utc",
            "llm.cache_mode",
            "llm.cache",
            "llm.cache_hits",
            "llm.cache_misses",
        ],
    )
    for episode in out.get("episodes", []):
        episode.pop("wall_time_s", None)
    for model in (out.get("llm") or {}).get("models", []):
        model.pop("served", None)
    out["files"] = {k: v for k, v in out.get("files", {}).items() if k not in with_excluded}
    return out


def comparable_episode(episode: dict[str, Any]) -> dict[str, Any]:
    return drop(
        episode,
        [
            *WALL,
            "wall_task_decisions_s",
            "llm_cache_hits",
            "llm_cache_misses",
            "llm.cache_hits",
            "llm.cache_misses",
            "ns3_workdir",
            "nsoran_run_id",
        ],
    )


def has_excluded(rel: str, path: Path) -> bool:
    if rel.endswith(".csv"):
        with path.open(newline="") as f:
            header = next(csv.reader(f), [])
        return bool(set(header) & (WALL | CACHE))
    return rel.endswith((".jsonl", "episode.json"))


def compare(record: Path, replay: Path) -> list[str]:
    """How a replay's files differ from its recording's, outside EXCLUDED; [] if they do not."""
    a, b = files(record), files(replay)
    problems = [f"only in the recording: {p}" for p in sorted(a.keys() - b.keys())]
    problems += [f"only in the replay: {p}" for p in sorted(b.keys() - a.keys())]
    with_excluded = {rel for rel, path in a.items() if has_excluded(rel, path)}
    for rel in sorted(a.keys() & b.keys()):
        x, y = a[rel], b[rel]
        if rel == "manifest.json":
            same = comparable_manifest(json.loads(x.read_text()), with_excluded) == (
                comparable_manifest(json.loads(y.read_text()), with_excluded)
            )
        elif rel.endswith("episode.json"):
            same = comparable_episode(json.loads(x.read_text())) == comparable_episode(
                json.loads(y.read_text())
            )
        elif rel.endswith(".jsonl"):
            same = [
                drop(json.loads(line), ["cache", "wall_ms"]) for line in x.read_text().splitlines()
            ] == [
                drop(json.loads(line), ["cache", "wall_ms"]) for line in y.read_text().splitlines()
            ]
        elif rel in with_excluded:
            same = csv_rows(x) == csv_rows(y)
        else:
            same = x.read_bytes() == y.read_bytes()
        if not same:
            problems.append(f"differs: {rel}")
    return problems


def replay_problems(replay: Path, seed: int) -> list[str]:
    """A replay that asked a server, or missed an answer."""
    manifest = json.loads((replay / "manifest.json").read_text())
    llm = manifest.get("llm") or {}
    problems = []
    if llm.get("cache_mode") != "replay":
        problems.append(f"cache mode {llm.get('cache_mode')}")
    if llm.get("cache_misses") != 0:
        problems.append(f"{llm.get('cache_misses')} answers missing from the cache")
    if any(m.get("served") is not None for m in llm.get("models", [])):
        problems.append("a server was asked for its models")
    lines = (replay / f"seed-{seed:04d}" / "llm_calls.jsonl").read_text().splitlines()
    if any(json.loads(line)["cache"] != "hit" for line in lines):
        problems.append("a call was not answered from the cache")
    return problems


# ---------------------------------------------------------------- G3.3


@dataclass(frozen=True)
class Cost:
    """What a profile says a decision's inference costs."""

    t0_ns: int
    prefill_ns: int
    decode_ns: int
    power_w: Fraction  # p_i, above the device's idle power

    @property
    def inference_ns(self) -> int:
        return self.t0_ns + self.prefill_ns + self.decode_ns


def profile(name: str) -> dict[str, Any]:
    return yaml.safe_load((REPO / "configs" / "profiles" / f"{name}.yaml").read_text())


def registry_size(file: str) -> int:
    """S, the bytes of the model's weights: the size of its entry in data/registry.toml."""
    with (REPO / "data" / "registry.toml").open("rb") as f:
        return int(tomllib.load(f)[file]["size"])


def cost(llm_name: str, calls: int, n_in: int, n_out: int) -> Cost:
    """time-model.md, The time of an LLM decision; edge-models.md for p_i."""
    llm = profile(llm_name)
    device = profile(llm["device"])
    second = Fraction(10**9)
    if llm["mode"] == "measured":
        t0 = round(calls * frac(llm["t0_ms"]["value"]) / 1000 * second)
        prefill = round(n_in / frac(llm["prefill_tokens_per_s"]["value"]) * second)
        decode = round(n_out / frac(llm["decode_tokens_per_s"]["value"]) * second)
    else:
        p = frac(llm["model"]["params"]["value"])
        s = Fraction(registry_size(llm["model"]["file"]))
        flops = frac(llm["efficiency_flops"]["value"]) * frac(llm["peak_flops"]["value"])
        bandwidth = frac(llm["efficiency_bandwidth"]["value"]) * frac(
            llm["memory_bandwidth_bytes_per_s"]["value"]
        )
        t0 = 0
        prefill = round(2 * p * n_in / flops * second)
        decode = round(n_out * s / bandwidth * second)
    if device["mode"] == "measured":
        power = frac(llm["power_w"]["value"]) - frac(device["idle_power_w"]["value"])
    elif device.get("max_power_w") is not None:
        power = (
            frac(device["max_power_w"]["value"]) - frac(device["idle_power_w"]["value"])
        ) / device.get("slots", 1)
    else:
        raise NotImplementedError(f"{device['name']}: the CMOS power model is not checked here")
    return Cost(t0, prefill, decode, power)


def decimals(value: str) -> int:
    return len(value.split(".")[1]) if "." in value else 0


def num(value: str, digits: int) -> str:
    """A cell of an agent's table (prompts.md): empty when unknown."""
    if value == "" or not math.isfinite(float(value)):
        return ""
    return f"{float(value):.{digits}f}"


SPLIT_CELLS = [
    ("nr.sinr_db", 1),
    ("nr.buffer_bytes", 0),
    ("pdcp.tx_mbps", 2),
    ("pdcp.delay_ms", 2),
    ("pdcp.lte_packets", 0),
    ("pdcp.nr_packets", 0),
]
PLACEMENT_CELLS = [("nr.sinr_db", 1), ("pdcp.tx_mbps", 2)]


def true_table(run: Run, t_obs_ns: int, policy: list[str], action: str) -> list[str]:
    """The UE table of an rApp's prompt, rebuilt from the true observation (prompts.md)."""
    rows = []
    imsis = sorted(imsi for (t, imsi) in run.observations if t == t_obs_ns)
    for imsi, last in zip(imsis, policy, strict=True):
        o = run.observations[(t_obs_ns, imsi)]
        if action == "split":
            cells = [str(imsi), *(num(o[c], d) for c, d in SPLIT_CELLS), last]
        else:
            cells = [str(imsi), f"ue-{imsi}", *(num(o[c], d) for c, d in PLACEMENT_CELLS), last]
        rows.append(",".join(cells))
    return rows


def ue_rows(call: dict[str, Any]) -> list[str]:
    """The rows of the UE table in a call's user message (header excluded)."""
    lines = call["messages"][-1]["content"].splitlines()
    header = next(i for i, line in enumerate(lines) if line.startswith("imsi,"))
    rows = []
    for line in lines[header + 1 :]:
        if not line[:1].isdigit():
            break
        rows.append(line)
    return rows


def check_decisions(run: Run) -> list[dict[str, Any]]:
    """G3.3: one row per decision, with the checks it failed (empty when none)."""
    cache = read_cache(repo_path(run.manifest["llm"]["cache"]["path"]))
    period_ns = int(run.config["control_period_ms"]) * 1_000_000
    end_ns = int(run.config["sim_time_ms"]) * 1_000_000
    degraded = bool(run.config.get("degradations"))
    agents = {a["name"]: a for a in run.config["agents"]}
    actions = defaultdict(list)
    for a in run.actions:
        actions[a["decision_id"]].append(a)
    shadows = defaultdict(list)
    for s in run.shadows:
        shadows[s["decision_id"]].append(s)
    by_agent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in run.calls:
        by_agent[c["agent"]].append(c)
    busy_until: dict[tuple[str, str], int] = {}
    rows = []
    for d in sorted(run.decisions, key=lambda r: int(r["decision_id"])):
        failed: list[str] = []
        agent = agents[d["agent"]]
        per_task = d["task_id"] != ""
        instance = (d["agent"], d["imsi"] if agent.get("runs_on") == "device" else "")
        t_enter = ns(d["t_enter_ms"])

        def mine(
            name: str, step: int | None = None, d: dict[str, str] = d, per_task: bool = per_task
        ) -> list[dict[str, Any]]:
            """The calls of an agent or shadow for this decision: by task, or at a step."""
            if per_task:
                return [c for c in by_agent[name] if str(c["task_id"]) == d["task_id"]]
            k = d["k"] if step is None else str(step)
            return [c for c in by_agent[name] if c["task_id"] is None and str(c["step"]) == k]

        calls = mine(d["agent"])
        if d["status"] == "busy":
            if not (instance in busy_until and t_enter < busy_until[instance]):
                failed.append("busy, but the agent was free")
            if calls or actions[d["decision_id"]]:
                failed.append("a skipped step asked or acted")
            rows.append(row(run, d, failed))
            continue
        if not degraded and t_enter != ns(d["t_dec_ms"]):
            failed.append("t_enter is not t_dec (d_obs = 0)")
        if d["status"] == "episode_ended":
            if calls or actions[d["decision_id"]]:
                failed.append("an ended decision asked or acted")
            rows.append(row(run, d, failed))
            continue
        wait = ns(d["agent_wait_ms"])
        take = t_enter + wait
        previous = busy_until.get(instance)
        if previous is not None and take < previous:
            failed.append("started while the agent was busy")
        if per_task and take != max(t_enter, previous or 0):
            failed.append("the task waited for the agent other than until it was free")
        # Calls and tokens: the cache's usage.
        if len(calls) != int(d["calls"]):
            failed.append(f"{len(calls)} calls logged, {d['calls']} in decisions.csv")
        usages = []
        for c in calls:
            entry = cache.get(c["key"])
            if entry is None:
                failed.append(f"call {c['key'][:12]} is not in the cache")
                continue
            usages.append(entry["response"]["usage"])
            if entry["response"]["usage"] != c["usage"]:
                failed.append("a call's usage is not the cache's")
        n_in = sum(u["prompt_tokens"] for u in usages)
        n_out = sum(u["completion_tokens"] for u in usages)
        if (n_in, n_out) != (int(d["n_in"]), int(d["n_out"])):
            failed.append(f"tokens {d['n_in']}/{d['n_out']}, the cache's {n_in}/{n_out}")
        # Δ = t_queue + t_0 + prefill + decode, each to the nanosecond.
        c = cost(agent["llm_profile"], len(calls), n_in, n_out)
        for column, value in (
            ("t0_ms", c.t0_ns),
            ("prefill_ms", c.prefill_ns),
            ("decode_ms", c.decode_ns),
        ):
            if ns(d[column]) != value:
                failed.append(f"{column} {d[column]}, the profile's {ms(value)}")
        queue = ns(d["queue_ms"])
        delta = ns(d["decision_ms"])
        if delta != queue + c.inference_ns:
            failed.append(f"Δ {d['decision_ms']} is not queue + t0 + prefill + decode")
        if agent.get("runs_on") is None and queue != 0:
            failed.append("queued without a node")
        if ns(d["start_ms"]) != take + queue or ns(d["end_ms"]) != take + delta:
            failed.append("start or end is not t_take + queue, t_take + Δ")
        energy = float(c.power_w) * c.inference_ns / 1e9
        if abs(float(d["energy_j"]) - energy) > 0.5 * 10 ** -decimals(d["energy_j"]) + 1e-12:
            failed.append(f"energy {d['energy_j']} J, p_i·Δ_inf = {energy:.6f} J")
        busy_until[instance] = take + delta
        # The fallback of an invalid answer.
        invalid = [x["invalid"] for x in calls if x["invalid"] is not None]
        acts = actions[d["decision_id"]]
        if bool(invalid) != (d["status"] == "invalid") or (invalid and not d["reason"]):
            failed.append("an invalid answer and the status disagree")
        if d["status"] == "invalid" and (
            any(a["target"] != "device" for a in acts) if per_task else acts
        ):
            failed.append("an invalid answer did not fall back")
        # t_apply of its actions (time-model.md).
        for a in acts:
            if ns(a["decision_ms"]) != delta:
                failed.append(f"action {a['action_id']}: another Δ")
            delay = (
                ns(a["agent_delay_ms"]) + ns(a["obs_delay_ms"]) + delta + ns(a["action_delay_ms"])
            )
            if ns(a["t_apply_ms"]) != ns(a["t_dec_ms"]) + wait + delay:
                failed.append(f"action {a['action_id']}: t_apply {a['t_apply_ms']}")
            if a["t_applied_ms"] and ns(a["t_applied_ms"]) != ns(a["t_apply_ms"]):
                failed.append(f"action {a['action_id']}: applied at {a['t_applied_ms']}")
        failed += check_shadows(
            run, d, agent, calls, mine, shadows[d["decision_id"]], period_ns, end_ns, take + delta
        )
        rows.append(row(run, d, failed))
    return rows


def check_shadows(
    run: Run,
    d: dict[str, str],
    agent: dict[str, Any],
    calls: list[dict[str, Any]],
    mine: Any,
    rows: list[dict[str, str]],
    period_ns: int,
    end_ns: int,
    decision_end: int,
) -> list[str]:
    """Each shadow asked its model, on its observation (time-model.md, When a shadow asks)."""
    failed = []
    own_model = agent["params"]["model"]
    for shadow in agent.get("shadows") or []:
        found = [r for r in rows if r["shadow"] == shadow["name"]]
        if len(found) != 1:
            failed.append(f"{shadow['name']}: {len(found)} rows in shadows.csv")
            continue
        (s,) = found
        asked = mine(shadow["name"])
        if s["use"] != shadow["use"] or s["model"] != shadow["model"]:
            failed.append(f"{shadow['name']}: another use or model")
        if any(c["model"] != shadow["model"] for c in asked):
            failed.append(f"{shadow['name']}: asked another model")
        if shadow["use"] == "model":
            if [c["messages"] for c in asked] != [c["messages"] for c in calls]:
                failed.append(f"{shadow['name']}: not the agent's question")
            if s["t_obs_ms"] != d["t_obs_ms"]:
                failed.append(f"{shadow['name']}: not the agent's observation")
            continue
        if shadow["model"] != own_model:
            failed.append(f"{shadow['name']}: not the agent's model")
        if decision_end >= end_ns:
            if s["status"] != "episode_ended" or (d["task_id"] != "" and asked):
                failed.append(f"{shadow['name']}: asked after the end")
            continue
        if d["task_id"] != "":
            continue  # the edge at t_leave: its node table is not rebuilt here
        # The newest true observation at t_apply: step k' = ⌊(t_apply − 5 ms) / T⌋, asked then.
        t_obs = (decision_end - DECISION_DELAY_MS * 1_000_000) // period_ns * period_ns
        asked = mine(shadow["name"], t_obs // period_ns)
        if any(c["model"] != shadow["model"] for c in asked):
            failed.append(f"{shadow['name']}: asked another model")
        if s["t_obs_ms"] == "" or ns(s["t_obs_ms"]) != t_obs:
            failed.append(f"{shadow['name']}: observation {s['t_obs_ms']}, not {ms(t_obs)}")
            continue
        if len(asked) != 1 or len(calls) != 1:
            failed.append(f"{shadow['name']}: {len(asked)} calls")
            continue
        policy = [r.rsplit(",", 1)[1] for r in ue_rows(calls[0])]
        expected = true_table(run, t_obs, policy, agent["params"].get("action", "split"))
        if ue_rows(asked[0]) != expected:
            failed.append(f"{shadow['name']}: its UE table is not the true observation")
    return failed


def row(run: Run, d: dict[str, str], failed: list[str]) -> dict[str, Any]:
    return {
        "experiment": run.experiment,
        "seed": run.seed,
        "decision_id": d["decision_id"],
        "agent": d["agent"],
        "imsi": d["imsi"],
        "task_id": d["task_id"],
        "status": d["status"],
        "n_in": d["n_in"],
        "n_out": d["n_out"],
        "decision_ms": d["decision_ms"],
        "failed": "; ".join(failed),
    }


# ---------------------------------------------------------------- G3.4


@dataclass(frozen=True)
class Job:
    """A task or an inference on a node: when it reached it, started and ended (ns)."""

    kind: str
    ident: str
    arrive: int
    start: int | None
    end: int | None

    def occupies(self, t: int) -> bool:
        return self.start is not None and self.start <= t and (self.end is None or t < self.end)


def mec_jobs(run: Run, node: str = "mec") -> list[Job]:
    """The node log: every task and inference of a run on one node."""
    jobs = []
    for t in run.tasks:
        if t["target"] == node and t["upload_end_ms"]:
            jobs.append(
                Job(
                    "task",
                    t["task_id"],
                    ns(t["upload_end_ms"]),
                    ns(t["start_ms"]) if t["start_ms"] else None,
                    ns(t["end_ms"]) if t["end_ms"] else None,
                )
            )
    for d in run.decisions:
        if d["node"] == node and d["start_ms"]:
            take = ns(d["start_ms"]) - ns(d["queue_ms"])
            jobs.append(
                Job(
                    "inference",
                    d["decision_id"],
                    take,
                    ns(d["start_ms"]),
                    ns(d["end_ms"]) if d["end_ms"] else None,
                )
            )
    return sorted(jobs, key=lambda j: (j.arrive, j.kind, int(j.ident)))


def causes(job: Job, jobs: list[Job], slots: int) -> tuple[str, list[str]]:
    """Why a job waited: the jobs on every slot when it arrived; problems if it has no cause."""
    if job.start is None or job.start == job.arrive:
        return "", []
    holding = [j for j in jobs if j is not job and j.occupies(job.arrive)]
    problems = []
    if len(holding) < slots:
        problems.append(f"{job.kind} {job.ident} waited with {len(holding)} of {slots} slots busy")
    if not any(j.end == job.start for j in jobs if j is not job):
        problems.append(f"{job.kind} {job.ident} started when no job ended")
    return " + ".join(f"{j.kind} {j.ident}" for j in holding), problems


def queue_check(
    mec: Run, cloud: Run
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """G3.4 for one seed: the MEC's tasks of both runs, the rApp's inferences, the problems."""
    host = next(h["profile"] for h in mec.config["edge"]["hosts"] if h["name"] == "mec")
    slots = int(profile(host)["slots"])
    end = int(mec.config["sim_time_ms"]) * 1_000_000
    inferences = [j for j in mec_jobs(mec) if j.kind == "inference"]
    windows = [(j.start, min(j.end or end, end)) for j in inferences if j.start is not None]
    tasks, problems = [], []
    for run, variant in ((mec, "rapp-mec"), (cloud, "rapp-cloud")):
        jobs = mec_jobs(run)
        for job in jobs:
            cause, wrong = causes(job, jobs, slots)
            problems += [f"{variant} seed {run.seed}: {w}" for w in wrong]
            if job.kind != "task":
                continue
            tasks.append(
                {
                    "variant": variant,
                    "seed": run.seed,
                    "task_id": job.ident,
                    "arrive_ms": ms(job.arrive),
                    "queue_ms": "" if job.start is None else ms(job.start - job.arrive),
                    "during_inference": any(a <= job.arrive < b for a, b in windows),
                    "cause": cause,
                }
            )
    inference_rows = [
        {
            "seed": mec.seed,
            "decision_id": j.ident,
            "enter_ms": ms(j.arrive),
            "start_ms": ms(j.start or 0),
            "end_ms": ms(j.end) if j.end else "",
        }
        for j in inferences
    ]
    return tasks, inference_rows, problems


def mean_wait(tasks: list[dict[str, Any]], variant: str, seed: int) -> tuple[float | None, int]:
    waits = [
        float(t["queue_ms"])
        for t in tasks
        if t["variant"] == variant
        and t["seed"] == seed
        and t["during_inference"]
        and t["queue_ms"] != ""
    ]
    return (sum(waits) / len(waits) if waits else None), len(waits)


# ---------------------------------------------------------------- the gate


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        if not rows:
            return
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


# Columns of runs.csv that a replay shares with its recording.
AS_PUBLISHED = (
    "kpm_sha256", "decisions", "skipped_steps", "invalid_answers", "decision_mean_ms",
    "calls", "tasks", "tasks_ok", "agreement_observation", "agreement_model", "decisions_failed",
)  # fmt: skip


def against_published(out: Path) -> list[str] | None:
    """How the runs analysed into out differ from results/; None if out is results/ or none."""
    if out.resolve() == RESULTS or not (RESULTS / "runs.csv").exists():
        return None
    problems = []
    published = {(r["experiment"], r["seed"]): r for r in read_csv(RESULTS / "runs.csv")}
    for r in read_csv(out / "runs.csv"):
        if not r["checked"]:
            continue
        p = published.get((r["experiment"], r["seed"]))
        if p is None:
            problems.append(f"{r['experiment']} seed {r['seed']}: not in results/runs.csv")
        elif columns := [c for c in AS_PUBLISHED if r[c] != p[c]]:
            problems.append(f"{r['experiment']} seed {r['seed']}: {', '.join(columns)} differ")
    for name, by in (("decisions.csv", ("experiment", "seed")), ("mec_tasks.csv", ("seed",))):
        mine, theirs = read_csv(out / name), read_csv(RESULTS / name)
        for group in sorted({tuple(r[k] for k in by) for r in mine}):
            a = [r for r in mine if tuple(r[k] for k in by) == group]
            b = [r for r in theirs if tuple(r[k] for k in by) == group]
            if a != b:
                pairs = enumerate(zip(a, b, strict=False))
                first = next((i for i, (x, y) in pairs if x != y), min(len(a), len(b)))
                problems.append(
                    f"{name}, {' seed '.join(group)}: differs from row {first + 1} "
                    f"({len(a)} rows here, {len(b)} in results/)"
                )
    return problems


def run_status(path: Path | None) -> str:
    """The status in a run's manifest, or missing."""
    return json.loads((path / "manifest.json").read_text())["status"] if path else "missing"


def self_check(root: Path) -> bool:
    """G3.3 must find exactly two planted errors in a copy of a run (recorded, else replayed)."""
    source = next(
        (
            p
            for mode in MODES
            for e in EXPERIMENTS
            for s in SEEDS
            if (p := run_dir(root, mode, e, s))
            and any(a["t_apply_ms"] for a in read_csv(p / f"seed-{s:04d}" / "actions.csv"))
        ),
        None,
    )
    if source is None:
        print("self-check: no recorded run with an action")
        return False
    experiment, seed = source.parent.parent.name.rsplit("-s", 1)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / source.name
        shutil.copytree(source, copy, ignore=shutil.ignore_patterns("ns3"))
        episode = copy / f"seed-{int(seed):04d}"
        decisions = read_csv(episode / "decisions.csv")
        target = next(d for d in decisions if d["status"] in ("ok", "invalid"))
        target["decision_ms"] = ms(ns(target["decision_ms"]) + 1)  # Δ off by 1 ns
        write_csv(episode / "decisions.csv", decisions)
        actions = read_csv(episode / "actions.csv")
        moved = next(
            a for a in actions if a["t_apply_ms"] and a["decision_id"] != target["decision_id"]
        )
        moved["t_apply_ms"] = ms(ns(moved["t_apply_ms"]) + 1_000_000)  # t_apply off by 1 ms
        write_csv(episode / "actions.csv", actions)
        rows = check_decisions(Run.load(experiment, int(seed), copy))
    found = {(r["decision_id"], r["failed"]) for r in rows if r["failed"]}
    wanted_delta = any(r[0] == target["decision_id"] and "Δ" in r[1] for r in found)
    wanted_apply = any(
        r[0] == moved["decision_id"] and f"action {moved['action_id']}: t_apply" in r[1]
        for r in found
    )
    ok = wanted_delta and wanted_apply and len(found) == 2
    print(
        f"self-check on {source.relative_to(root)}: planted Δ + 1 ns in decision "
        f"{target['decision_id']} and t_apply + 1 ms in action {moved['action_id']}; found:"
    )
    for decision_id, failed in sorted(found):
        print(f"  decision {decision_id}: {failed}")
    print("self-check ok" if ok else "self-check FAILED")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=RUNS)
    parser.add_argument("--out", type=Path, help="results/, or <runs>/analysis with no recording")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--self-check", action="store_true", help="only the check of G3.3 itself")
    args = parser.parse_args()
    if args.self_check:
        return 0 if self_check(args.runs) else 1

    recorded = any(run_dir(args.runs, "record", e, s) for e in EXPERIMENTS for s in args.seeds)
    if args.out is None:
        args.out = RESULTS if recorded else args.runs / "analysis"
    runs_rows, decision_rows, task_rows, inference_rows = [], [], [], []
    g31, g32, g33, g34 = [], [], [], []
    loaded: dict[tuple[str, int], Run] = {}
    for experiment in EXPERIMENTS:
        for seed in args.seeds:
            record = run_dir(args.runs, "record", experiment, seed)
            replay = run_dir(args.runs, "replay", experiment, seed)
            status = run_status(record)
            if status != "ok":
                g31.append(f"{experiment} seed {seed}: {status}")
            # G3.3 and G3.4 check the recording; with none (a replay of the
            # published caches), the replay.
            checked_mode, source = ("record", record) if status == "ok" else ("replay", replay)
            if checked_mode == "replay" and run_status(replay) != "ok":
                checked_mode, source = "", None
            summary = read_csv(source / "summary.csv")[0] if source else {}
            differences = (
                replay_problems(replay, seed) + compare(record, replay)
                if record and replay
                else ["no replay" if record else "no recording"]
            )
            g32 += [f"{experiment} seed {seed}: {p}" for p in differences]
            checked = []
            if source is not None:
                run = loaded[(experiment, seed)] = Run.load(experiment, seed, source)
                checked = check_decisions(run)
                decision_rows += checked
                g33 += [
                    f"{experiment} seed {seed}, decision {r['decision_id']}: {r['failed']}"
                    for r in checked
                    if r["failed"]
                ]
            runs_rows.append(
                {
                    "experiment": experiment,
                    "seed": seed,
                    "status": status,
                    "checked": checked_mode,
                    "kpm_sha256": summary.get("kpm_sha256", ""),
                    "decisions": sum(r["status"] in ("ok", "invalid") for r in checked),
                    "skipped_steps": summary.get("skipped_steps", ""),
                    "invalid_answers": summary.get("invalid_answers", ""),
                    "decision_mean_ms": summary.get("decision_mean_ms", ""),
                    "tasks": summary.get("tasks", ""),
                    "tasks_ok": summary.get("tasks_ok", ""),
                    "agreement_observation": summary.get("agreement_observation", ""),
                    "agreement_model": summary.get("agreement_model", ""),
                    "calls": summary
                    and int(summary["llm_cache_hits"]) + int(summary["llm_cache_misses"]),
                    "replay_differences": len(differences),
                    "decisions_failed": sum(bool(r["failed"]) for r in checked),
                }
            )
    comparison = []
    for seed in args.seeds:
        mec, cloud = loaded.get(("f3-b-rapp-mec", seed)), loaded.get(("f3-b-rapp-cloud", seed))
        if mec is None or cloud is None:
            g34.append(f"seed {seed}: a run is missing")
            continue
        tasks, inferences, problems = queue_check(mec, cloud)
        task_rows += tasks
        inference_rows += inferences
        g34 += problems
        (m, n_m), (c, n_c) = (
            mean_wait(tasks, "rapp-mec", seed),
            mean_wait(tasks, "rapp-cloud", seed),
        )
        waited = sum(1 for t in tasks if t["seed"] == seed and t["cause"])
        comparison.append((seed, m, n_m, c, n_c, waited))
        if m is None or c is None or not m > c:
            g34.append(f"seed {seed}: mean wait {m} ms (rApp at the MEC) is not above {c} ms")

    write_csv(args.out / "runs.csv", runs_rows)
    write_csv(args.out / "decisions.csv", decision_rows)
    write_csv(args.out / "mec_tasks.csv", task_rows)
    write_csv(args.out / "inferences.csv", inference_rows)
    verdicts: dict[str, list[str] | None] = {
        "G3.1": g31 if recorded else None,
        "G3.2": g32 if recorded else None,
        "G3.3": g33,
        "G3.4": g34,
        "as published": against_published(args.out),
    }
    report(args.out / "report.md", runs_rows, comparison, verdicts)
    for name, found in verdicts.items():
        if found is None:
            if name.startswith("G3."):
                print(f"{name}: not checked (no recording here; the gate's is in results/)")
            continue
        print(f"{name}: {'pass' if not found else f'FAIL ({len(found)})'}")
        for p in found[:10]:
            print(f"  {p}")
    print(f"wrote {args.out.relative_to(REPO) if args.out.is_relative_to(REPO) else args.out}")
    return 0 if not any(verdicts.values()) else 1


def table(rows: list[dict[str, Any]], columns: list[str]) -> Iterator[str]:
    yield "| " + " | ".join(columns) + " |"
    yield "| " + " | ".join("---" for _ in columns) + " |"
    for r in rows:
        yield "| " + " | ".join(str(r[c]) for c in columns) + " |"


def report(
    path: Path,
    runs_rows: list[dict[str, Any]],
    comparison: list[tuple[Any, ...]],
    verdicts: dict[str, list[str] | None],
) -> None:
    """results/report.md: the verdicts and the numbers behind them."""
    lines = [
        "# Gate G3: results",
        "",
        "Written by `analyze.py`; see the README for the method.",
        "",
    ]
    lines += ["| Check | Verdict |", "| --- | --- |"]
    for k, v in verdicts.items():
        if v is not None or k.startswith("G3."):
            verdict = "pass" if not v else f"fail, {len(v)} problems"
            lines.append(f"| {k} | {'not checked' if v is None else verdict} |")
    lines += ["", "## Runs", ""]
    lines += table(
        runs_rows,
        [
            "experiment",
            "seed",
            "status",
            "checked",
            "decisions",
            "skipped_steps",
            "invalid_answers",
            "decision_mean_ms",
            "calls",
            "tasks",
            "tasks_ok",
            "agreement_observation",
            "agreement_model",
            "replay_differences",
            "decisions_failed",
        ],
    )
    lines += ["", "## G3.2: what may differ between a recording and its replay", ""]
    lines += [f"- {what}: {', '.join(f'`{x}`' for x in items)}" for what, items in EXCLUDED.items()]
    lines += ["", "## G3.4: wait at the MEC of the tasks that arrive during an inference", ""]
    lines += [
        "| Seed | rApp at the MEC: mean wait (ms) | tasks | rApp in the cloud: mean wait (ms) "
        "| tasks | jobs that waited, each with its cause |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for seed, m, n_m, c, n_c, waited in comparison:
        fm = "none" if m is None else f"{m:.3f}"
        fc = "none" if c is None else f"{c:.3f}"
        lines.append(f"| {seed} | {fm} | {n_m} | {fc} | {n_c} | {waited} |")
    for name, problems in verdicts.items():
        if problems:
            lines += ["", f"## {name}: problems", ""]
            lines += [f"- {p}" for p in problems[:50]]
            if len(problems) > 50:
                lines.append(f"- ... and {len(problems) - 50} more")
    path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
