# SPDX-License-Identifier: GPL-2.0-or-later
"""manifest.json: everything needed to tell how a run was produced."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import yaml

from deltasim.config.schema import ResolvedAgent, ResolvedExperiment
from deltasim.outputs.schema import OUTPUT_SCHEMA_VERSION


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def canonical_config(resolved: ResolvedExperiment) -> str:
    """YAML text of the resolved config, stable across runs (sorted keys).

    ``replay``, ``degradations``, ``edge``, ``llm`` and ``llm.profiles`` are
    left out when empty, ``edge.initial_target`` when it is ``device``, and an
    agent's ``period_ms``, ``decision_ms``, ``llm_profile``, ``runs_on``,
    ``prompt`` and ``shadows`` when they are the defaults (every control
    period, 0, none, none, none, none), so that experiments keep the hash they
    had before these existed.
    """
    data = resolved.model_dump(mode="json")
    for key in ("replay", "edge", "llm"):
        if data.get(key) is None:
            data.pop(key, None)
    if not data.get("degradations"):
        data.pop("degradations", None)
    if "edge" in data and data["edge"].get("initial_target") == "device":
        data["edge"].pop("initial_target")
    if "llm" in data and not data["llm"].get("profiles"):
        data["llm"].pop("profiles", None)
    for agent in data["agents"]:
        if agent.get("period_ms") == resolved.control_period_ms:
            agent.pop("period_ms")
        if agent.get("decision_ms") == 0:
            agent.pop("decision_ms")
        for key in ("llm_profile", "runs_on", "prompt"):
            if agent.get(key) is None:
                agent.pop(key, None)
        if not agent.get("shadows"):
            agent.pop("shadows", None)
    return yaml.safe_dump(data, sort_keys=True)


def config_sha256(resolved: ResolvedExperiment) -> str:
    return hashlib.sha256(canonical_config(resolved).encode()).hexdigest()


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def find_repo_root(start: Path | None = None) -> Path | None:
    """First parent that holds ns3/upstream.lock, or None outside the repository."""
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "ns3" / "upstream.lock").is_file():
            return candidate
    return None


def git_info(repo: Path | None) -> dict[str, Any]:
    """Commit of the DeltaSim checkout; inside the image, the commit it was built from."""
    baked = {"commit": os.environ.get("DELTASIM_GIT_COMMIT"), "dirty": None}
    if repo is None or not (repo / ".git").exists():
        return baked

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()

    try:
        return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.CalledProcessError):
        return baked


def upstream_versions(repo: Path | None) -> dict[str, Any]:
    versions: dict[str, Any] = {}
    if repo is not None:
        lock = tomllib.loads((repo / "ns3" / "upstream.lock").read_text())
        versions = {name: entry["commit"] for name, entry in lock.items()}
    for dist in ("nsoran",):
        try:
            versions[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            versions[dist] = None
    return versions


def build_manifest(
    resolved: ResolvedExperiment,
    run_dir: Path,
    episodes: list[dict[str, Any]],
    started_utc: str,
    status: str,
    ns3_tree: dict[str, Any] | None = None,
    llm: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``upstream`` holds the pinned versions; ``ns3_tree`` the tree the run really used;
    ``llm`` the LLM cache and servers of the run (deltasim.llm.Llm.manifest)."""
    repo = find_repo_root()
    lock = repo / "uv.lock" if repo else None
    files = {
        str(p.relative_to(run_dir)): sha256_file(p)
        for p in sorted(run_dir.rglob("*"))
        if p.is_file() and p.name != "manifest.json" and "ns3" not in p.relative_to(run_dir).parts
    }
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "deltasim_version": metadata.version("deltasim"),
        "experiment": resolved.name,
        "git": git_info(repo),
        "upstream": upstream_versions(repo),
        "ns3_tree": ns3_tree,
        "container": {
            "image": os.environ.get("DELTASIM_IMAGE"),
            "digest": os.environ.get("DELTASIM_IMAGE_DIGEST"),
        },
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "backend": resolved.backend,
        "closed_loop": resolved.backend != "replay",
        "replay": resolved.replay.model_dump(mode="json") if resolved.replay else None,
        "edge": _edge(resolved),
        "llm": llm,
        "agents": [_agent(a) for a in resolved.agents],
        "degradations": [d.model_dump(mode="json") for d in resolved.degradations],
        "config_sha256": config_sha256(resolved),
        "lock_sha256": sha256_file(lock) if lock and lock.is_file() else None,
        "seeds": resolved.seeds,
        "started_utc": started_utc,
        "finished_utc": utc_now(),
        "status": status,
        "episodes": episodes,
        "files": files,
    }


def _agent(agent: ResolvedAgent) -> dict[str, Any]:
    """An agent of the manifest: an LLM agent's prompt by name and SHA-256 (the text
    is in config.resolved.yaml), and its shadows; neither for other agents."""
    data = agent.model_dump(mode="json")
    prompt = data.pop("prompt", None)
    if prompt is not None:
        data["prompt"] = {"name": prompt["name"], "sha256": prompt["sha256"]}
    if not data.get("shadows"):
        data.pop("shadows", None)
    return data


def _edge(resolved: ResolvedExperiment) -> dict[str, Any] | None:
    if resolved.edge is None:
        return None
    from deltasim.edge.resolved import edge_manifest  # the edge models need simpy

    return edge_manifest(resolved.edge)


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n")
