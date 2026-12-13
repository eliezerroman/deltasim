# SPDX-License-Identifier: GPL-2.0-or-later
"""Runs an experiment: one episode per seed, then the manifest."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from deltasim.agents import Agent, registry
from deltasim.backends.base import Backend
from deltasim.backends.ns3.tree import tree_info
from deltasim.config.schema import ResolvedExperiment
from deltasim.env import EdgeAgenticEnv
from deltasim.kpm import kpm_digest
from deltasim.outputs.manifest import (
    build_manifest,
    canonical_config,
    config_sha256,
    find_repo_root,
    utc_now,
    write_json,
)
from deltasim.outputs.schema import STEPS, SUMMARY


def make_run_dir(resolved: ResolvedExperiment, root: Path | None = None) -> Path:
    """runs/<experiment>/<UTC timestamp>-<first 7 chars of the config hash>/"""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = (
        (root or resolved.output_root) / resolved.name / f"{stamp}-{config_sha256(resolved)[:7]}"
    )
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def ns3_tree_path(ns3_path: Path | None) -> Path | None:
    """The ns-3 tree to use: the argument, else $DELTASIM_NS3_PATH, else None."""
    if ns3_path is not None:
        return ns3_path
    env = os.environ.get("DELTASIM_NS3_PATH")
    return Path(env) if env else None


def make_backend(resolved: ResolvedExperiment, ns3_path: Path | None) -> Backend:
    if resolved.backend == "ns3":
        from deltasim.backends.ns3 import Ns3Backend

        path = ns3_tree_path(ns3_path)
        if path is None or not (path / "ns3").is_file():
            raise FileNotFoundError(
                f"no ns-3 tree at '{path}'. Set DELTASIM_NS3_PATH or pass --ns3-path; "
                "inside the container it is /opt/ns-3."
            )
        return Ns3Backend(path, resolved.program, resolved.ns3_args, resolved.control_period_ms)
    raise NotImplementedError("the replay backend arrives in F1")


def make_agents(resolved: ResolvedExperiment) -> list[Agent]:
    return [registry.get(a.kind)(a.name, a.params) for a in resolved.agents]


def run_episode(
    env: EdgeAgenticEnv, agents: list[Agent], seed: int, episode_dir: Path
) -> dict[str, Any]:
    """One seed. Returns the row written to summary.csv and episode.json."""
    for agent in agents:
        agent.reset(seed)
    t_start = time.perf_counter()
    steps_path = episode_dir / STEPS.file
    status, error, k, kpm_t_ms = "ok", None, 0, 0
    with steps_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(STEPS.header)
        try:
            obs = env.reset(seed, episode_dir / "ns3")
            done = False
            while not done:
                k += 1
                t0 = time.perf_counter()
                actions = [a for agent in agents for a in agent.decide(obs)]
                wall_agents = time.perf_counter() - t0
                result = env.step(actions)
                rows = sum(len(r) for r in obs.kpm.values())
                kpm_t_ms = max(
                    [kpm_t_ms] + [int(r["timestamp"]) for rs in obs.kpm.values() for r in rs]
                )
                writer.writerow(
                    [
                        k,
                        obs.t_ms,
                        kpm_t_ms,
                        rows,
                        len(actions),
                        f"{env.last_timing.wall_backend_s:.6f}",
                        f"{wall_agents:.6f}",
                    ]
                )
                obs, done = result.observation, result.done
        except Exception as exc:  # recorded; the run continues with the next seed
            error = f"{type(exc).__name__}: {exc}"
            status = f"error: {error.splitlines()[0]}"  # one line, for summary.csv
            print(f"seed {seed}: {error}", file=sys.stderr)
        finally:
            info = env.close()
    wall = time.perf_counter() - t_start
    digests = kpm_digest(info.workdir) if info.workdir else {}
    sim_time_s = kpm_t_ms / 1000
    row = {
        "seed": seed,
        "status": status,
        "steps": k,
        "sim_time_s": sim_time_s,
        "wall_time_s": round(wall, 3),
        "wall_per_sim_s": round(wall / sim_time_s, 3) if sim_time_s else None,
        "kpm_sha256": hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest(),
    }
    write_json(
        episode_dir / "episode.json",
        {
            **row,
            "error": error,
            "backend": info.kind,
            "closed_loop": info.closed_loop,
            "command": list(info.command),
            "ns3_workdir": str(info.workdir) if info.workdir else None,
            "kpm_files_sha256": digests,
            **{k: v for k, v in info.extra.items()},
        },
    )
    return row


def run_experiment(
    resolved: ResolvedExperiment, ns3_path: Path | None = None, output_root: Path | None = None
) -> Path:
    run_dir = make_run_dir(resolved, output_root)
    started = utc_now()
    (run_dir / "config.resolved.yaml").write_text(canonical_config(resolved))
    rows = []
    for seed in resolved.seeds:
        episode_dir = run_dir / f"seed-{seed:04d}"
        episode_dir.mkdir()
        env = EdgeAgenticEnv(make_backend(resolved, ns3_path))
        rows.append(run_episode(env, make_agents(resolved), seed, episode_dir))
    with (run_dir / SUMMARY.file).open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY.header)
        writer.writeheader()
        writer.writerows(rows)
    status = "ok" if all(r["status"] == "ok" for r in rows) else "failed"
    episodes = [
        {
            "seed": r["seed"],
            "dir": f"seed-{r['seed']:04d}",
            "status": r["status"],
            "sim_time_s": r["sim_time_s"],
            "wall_time_s": r["wall_time_s"],
        }
        for r in rows
    ]
    tree = ns3_tree_path(ns3_path) if resolved.backend == "ns3" else None
    ns3_tree = tree_info(tree, find_repo_root()) if tree and (tree / "ns3").is_file() else None
    write_json(
        run_dir / "manifest.json",
        build_manifest(resolved, run_dir, episodes, started, status, ns3_tree),
    )
    return run_dir
