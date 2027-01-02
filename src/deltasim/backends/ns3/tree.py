# SPDX-License-Identifier: GPL-2.0-or-later
"""Inspect an ns-O-RAN tree without running it: commits, patches, build lock, e2sim.

Used by ``deltasim doctor`` and by the run manifest, so that a run on a native
install records the ns-3 commit it really used, not only the pinned one.
Nothing here imports nsoran.
"""

from __future__ import annotations

import ast
import hashlib
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

# Names used in reports -> entries of ns3/upstream.lock.
PINNED = {"ns-3": "ns-o-ran-ns3-mmwave", "oran-interface": "sim-ns3-o-ran-e2"}

# The checkout this package runs from: the repository itself on a native
# install (uv installs the project in editable mode), /opt/deltasim in the image.
PACKAGE_CHECKOUT = Path(__file__).resolve().parents[4]


def oran_interface_dir(tree: Path) -> Path:
    return tree / "contrib" / "oran-interface"


def git_commit(path: Path) -> str | None:
    """HEAD of the checkout rooted at ``path``; None if it is not one or git fails."""
    if not (path / ".git").exists():
        return None
    try:
        out = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def pinned_commits(repo: Path | None) -> dict[str, str]:
    """Commits in ns3/upstream.lock, keyed by the names in PINNED."""
    if repo is None:
        return {}
    lock = tomllib.loads((repo / "ns3" / "upstream.lock").read_text())
    return {name: lock[key]["commit"] for name, key in PINNED.items() if key in lock}


def tree_commits(tree: Path) -> dict[str, str | None]:
    return {"ns-3": git_commit(tree), "oran-interface": git_commit(oran_interface_dir(tree))}


def patch_files(repo: Path | None) -> list[Path] | None:
    """DeltaSim's patches to ns-O-RAN (ns3/patches/*.patch) in the order they apply;
    None if no ns3/patches folder is found.

    Inside the image the working folder (/work) holds no ns3/patches: the image's
    own copy is used, the one its ns-3 tree was patched with.
    """
    for root in (repo, PACKAGE_CHECKOUT):
        if root is not None and (root / "ns3" / "patches").is_dir():
            return sorted((root / "ns3" / "patches").glob("*.patch"))
    return None


def patch_applied(tree: Path, patch: Path) -> bool | None:
    """Whether ``patch`` is applied to the files of ``tree`` (it would apply in reverse);
    None if git cannot be run."""
    try:
        reverse = subprocess.run(
            ["git", "-C", str(tree), "apply", "--check", "--reverse", str(patch.resolve())],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return reverse.returncode == 0


def tree_patches(tree: Path, repo: Path | None) -> list[dict[str, Any]] | None:
    """Each patch's ``name``, ``sha256`` and ``applied``; None if no patches are found."""
    patches = patch_files(repo)
    if patches is None:
        return None
    return [
        {
            "name": patch.name,
            "sha256": hashlib.sha256(patch.read_bytes()).hexdigest(),
            "applied": patch_applied(tree, patch),
        }
        for patch in patches
    ]


def build_lock_path(tree: Path) -> Path:
    """The file ``./ns3 configure`` writes; nsoran reads it to find programs."""
    return tree / f".lock-ns3_{sys.platform}_build"


def read_build_lock(tree: Path) -> dict[str, Any] | None:
    """The literal assignments of the build lock (it is Python source), without running it."""
    path = build_lock_path(tree)
    if not path.is_file():
        return None
    values: dict[str, Any] = {}
    for node in ast.parse(path.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError):
                continue
    return values


def find_program(build_lock: dict[str, Any], program: str) -> str | None:
    """The built program nsoran would pick for ``program``: the shortest name containing it."""
    matches = [p for p in build_lock.get("ns3_runnable_programs", []) if program in p]
    return min(matches, key=len) if matches else None


def e2sim_library(tree: Path) -> str | None:
    """The e2sim library CMake found at configure time, or None."""
    caches = [tree / "cmake-cache" / "CMakeCache.txt", *sorted(tree.glob("*/CMakeCache.txt"))]
    for cache in caches:
        if not cache.is_file():
            continue
        for line in cache.read_text(errors="replace").splitlines():
            if line.startswith("e2sim_library_internal_e2sim:"):
                value = line.split("=", 1)[1].strip()
                return None if not value or value.endswith("NOTFOUND") else value
        return None
    return None


def tree_info(tree: Path, repo: Path | None) -> dict[str, Any]:
    """What the manifest records about the ns-3 tree a run used."""
    pinned = pinned_commits(repo)
    commits = tree_commits(tree)
    return {
        "path": str(tree.resolve()),
        "commits": commits,
        "matches_lock": bool(pinned) and all(commits.get(k) == v for k, v in pinned.items()),
        "patches": tree_patches(tree, repo),
    }
