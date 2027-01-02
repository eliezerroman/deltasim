# SPDX-License-Identifier: GPL-2.0-or-later
"""``deltasim doctor``: check that this machine can run DeltaSim, and say how to fix it.

Every check prints ``ok``, ``warn`` or ``fail`` and, when it is not ``ok``, the
command that fixes it. ``fail`` means an experiment will not run; ``warn``
means it runs but results may differ from the published ones.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import yaml

from deltasim.backends.ns3.tree import (
    build_lock_path,
    e2sim_library,
    find_program,
    oran_interface_dir,
    pinned_commits,
    read_build_lock,
    tree_commits,
    tree_patches,
)

OK, WARN, FAIL = "ok", "warn", "fail"
DOC = "docs/how-to/build-from-source.md"
MODULE = "deltasim"  # ns3/contrib/deltasim, linked into <ns-3>/contrib/


@dataclass(frozen=True)
class Check:
    status: str
    what: str
    fix: str = ""


def check_python() -> Check:
    """Informational: the package cannot be imported below 3.11 (``uv run`` provides 3.11)."""
    return Check(OK, f"Python {'.'.join(map(str, sys.version_info[:3]))}")


def check_nsoran() -> Check:
    try:
        import nsoran  # noqa: F401
        import posix_ipc  # noqa: F401
    except ImportError as exc:
        return Check(FAIL, f"ns-3 backend not installed ({exc.name})", "uv sync --all-extras")
    return Check(OK, f"nsoran {metadata.version('nsoran')} (ns-3 backend)")


def check_shm(shm: Path = Path("/dev/shm")) -> Check:
    if shm.is_dir() and os.access(shm, os.W_OK):
        return Check(OK, f"{shm} is writable (POSIX semaphores)")
    return Check(
        FAIL,
        f"{shm} is missing or read-only; the lockstep semaphores live there",
        "in Docker, run with --shm-size=256m (docker/compose.yaml does)",
    )


def scenario_programs(repo: Path | None) -> list[str]:
    """The ns-3 programs named by configs/scenarios/*.yaml."""
    if repo is None:
        return []
    programs = []
    for path in sorted((repo / "configs" / "scenarios").glob("*.yaml")):
        program = (yaml.safe_load(path.read_text()) or {}).get("program")
        if isinstance(program, str):
            programs.append(program)
    return programs


def check_tree(tree: Path | None, repo: Path | None, programs: Sequence[str]) -> list[Check]:
    if tree is None or not (tree / "ns3").is_file():
        where = f"'{tree}'" if tree is not None else "none given"
        return [
            Check(
                FAIL,
                f"no ns-O-RAN tree ({where})",
                "pass --ns3-path <your ns-O-RAN folder> or export DELTASIM_NS3_PATH=<it>",
            )
        ]
    checks = [Check(OK, f"ns-O-RAN tree at {tree.resolve()}")]

    pinned = pinned_commits(repo)
    for name, actual in tree_commits(tree).items():
        expected = pinned.get(name)
        directory = tree if name == "ns-3" else oran_interface_dir(tree)
        if actual is None:
            checks.append(
                Check(WARN, f"cannot read the {name} commit (not a git checkout?)", f"see {DOC}")
            )
        elif expected is None or actual == expected:
            checks.append(Check(OK, f"{name} at {actual[:12]}"))
        else:
            checks.append(
                Check(
                    WARN,
                    f"{name} is at {actual[:12]}; DeltaSim is tested with {expected[:12]} "
                    "(ns3/upstream.lock), so results may differ",
                    f"git -C {directory} checkout {expected}, then rebuild ns-3",
                )
            )

    checks.extend(check_patches(tree, repo))

    if not oran_interface_dir(tree).is_dir():
        checks.append(
            Check(FAIL, "contrib/oran-interface is missing", f"clone it as in {DOC}, then rebuild")
        )

    lock = read_build_lock(tree)
    if lock is None:
        checks.append(
            Check(
                FAIL,
                f"ns-3 is not configured ({build_lock_path(tree).name} not found)",
                f"ns3/scripts/build-ns3.sh {tree}",
            )
        )
        return checks
    if "ns3-oran-interface" not in lock.get("NS3_ENABLED_CONTRIBUTED_MODULES", []):
        checks.append(Check(FAIL, "oran-interface is not enabled in the ns-3 build", f"see {DOC}"))
    library = e2sim_library(tree)
    if library is None:
        checks.append(
            Check(
                FAIL,
                "CMake did not find e2sim; KPM file logging needs it",
                f"install e2sim as in {DOC}, then (cd {tree} && ./ns3 configure && ./ns3 build)",
            )
        )
    else:
        checks.append(Check(OK, f"e2sim found ({library})"))

    checks.extend(check_module(tree, repo, lock))
    checks.extend(check_programs(tree, repo, lock, programs))
    return checks


def check_patches(tree: Path, repo: Path | None) -> list[Check]:
    """DeltaSim's patches to ns-O-RAN (ns3/patches): each one applied to the tree."""
    checks = []
    fix = f"ns3/scripts/apply-patches.sh {tree}, then ns3/scripts/build-ns3.sh {tree}"
    for patch in tree_patches(tree, repo) or []:
        name = patch["name"]
        if patch["applied"]:
            checks.append(Check(OK, f"patch {name}: applied"))
        elif patch["applied"] is None:
            checks.append(Check(WARN, f"patch {name}: cannot tell if it is applied (git failed)"))
        else:
            checks.append(
                Check(
                    WARN,
                    f"patch {name}: not applied; DeltaSim is tested with it (ns3/patches)",
                    fix,
                )
            )
    return checks


def check_module(tree: Path, repo: Path | None, lock: dict[str, Any]) -> list[Check]:
    """DeltaSim's ns-3 module (ns3/contrib/deltasim): linked, configured, built, fresh."""
    # Inside the image the working folder (/work) is not the repository: there is
    # no copy of the module to compare with, so check the tree's own.
    ours = repo / "ns3" / "contrib" / MODULE if repo else None
    has_ours = ours is not None and (ours / "CMakeLists.txt").is_file()
    build_fix = f"ns3/scripts/build-ns3.sh {tree}"
    linked = tree / "contrib" / MODULE
    if not linked.exists():
        return [
            Check(
                FAIL,
                f"ns-3 module {MODULE}: not in contrib/ (the scenarios need it)",
                f"ns3/scripts/link-into-ns3.sh {tree}, then {build_fix}",
            )
        ]
    checks = []
    if has_ours and ours is not None and linked.resolve() != ours.resolve():
        checks.append(
            Check(
                WARN,
                f"ns-3 module {MODULE}: contrib/ holds a copy, not this repository's folder",
                f"ns3/scripts/link-into-ns3.sh {tree}",
            )
        )
    if f"ns3-{MODULE}" not in lock.get("NS3_ENABLED_CONTRIBUTED_MODULES", []):
        checks.append(
            Check(
                FAIL,
                f"ns-3 module {MODULE}: linked but unknown to CMake (added after configure)",
                f"{build_fix} (it re-runs CMake on your tree, keeping its options)",
            )
        )
        return checks
    out_dir = Path(lock.get("out_dir") or tree / "build")
    libraries = sorted((out_dir / "lib").glob(f"libns3*-{MODULE}*.so*"))
    # Only what the build reads: a README edit must not ask for a rebuild that
    # would not touch the library (and so would never clear the warning).
    sources = [
        f
        for f in (ours if has_ours and ours else linked).rglob("*")
        if f.is_file() and (f.suffix in (".cc", ".h") or f.name == "CMakeLists.txt")
    ]
    if not libraries:
        checks.append(Check(FAIL, f"ns-3 module {MODULE}: not built", build_fix))
    elif sources and max(f.stat().st_mtime for f in libraries) < max(
        f.stat().st_mtime for f in sources
    ):
        checks.append(Check(FAIL, f"ns-3 module {MODULE}: built before its last change", build_fix))
    else:
        checks.append(Check(OK, f"ns-3 module {MODULE}: built ({libraries[0].name})"))
    return checks


def check_programs(
    tree: Path, repo: Path | None, lock: dict[str, Any], programs: Iterable[str]
) -> list[Check]:
    checks = []
    link_fix = f"ns3/scripts/link-into-ns3.sh {tree}"
    build_fix = f"(cd {tree} && ./ns3 build)"
    for program in programs:
        source = tree / "scratch" / f"{program}.cc"
        if not source.is_file():
            checks.append(
                Check(FAIL, f"{program}: not in scratch/", f"{link_fix}, then {build_fix}")
            )
            continue
        ours = repo / "ns3" / "scenarios" / f"{program}.cc" if repo else None
        if ours is not None and ours.is_file() and source.resolve() != ours.resolve():
            checks.append(
                Check(
                    WARN, f"{program}: scratch/ holds a copy, not this repository's file", link_fix
                )
            )
        built = find_program(lock, program)
        binary = Path(built) if built and Path(built).is_absolute() else tree / (built or "")
        if built is None or not binary.is_file():
            checks.append(Check(FAIL, f"{program}: not built", build_fix))
        elif binary.stat().st_mtime < source.stat().st_mtime:
            checks.append(Check(FAIL, f"{program}: built before its last change", build_fix))
        else:
            checks.append(Check(OK, f"{program}: built ({binary.name})"))
    return checks


def run_checks(tree: Path | None, repo: Path | None) -> list[Check]:
    checks = [check_python(), check_nsoran(), check_shm()]
    programs = scenario_programs(repo)
    if repo is None:
        checks.append(
            Check(WARN, "not inside a DeltaSim checkout; scenario checks skipped", "cd deltasim")
        )
    checks.extend(check_tree(tree, repo, programs))
    return checks


def report(checks: Sequence[Check]) -> str:
    lines = []
    for check in checks:
        lines.append(f"{check.status:<5} {check.what}")
        if check.fix and check.status != OK:
            lines.append(f"      fix: {check.fix}")
    fails = sum(c.status == FAIL for c in checks)
    warns = sum(c.status == WARN for c in checks)
    if fails:
        lines.append(f"\n{fails} problem(s) stop experiments from running; {warns} warning(s).")
    else:
        lines.append(f"\nReady to run experiments; {warns} warning(s).")
    return "\n".join(lines)
