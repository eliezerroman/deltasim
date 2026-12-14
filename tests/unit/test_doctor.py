# SPDX-License-Identifier: GPL-2.0-or-later
"""deltasim doctor and the ns-3 tree inspection, on a fake tree (no ns-3 needed)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from deltasim.backends.ns3.tree import (
    build_lock_path,
    find_program,
    read_build_lock,
    tree_info,
)
from deltasim.doctor import FAIL, OK, WARN, check_tree, report, run_checks
from tests.conftest import REPO

PROGRAM = "deltasim-scenario-a"


def fake_tree(
    root: Path,
    *,
    link: bool = True,
    built: bool = True,
    module: str = "built",
    e2sim: str = "/usr/local/lib/libe2sim.a",
) -> Path:
    """The files doctor looks at in a configured and built ns-O-RAN tree."""
    tree = root / "ns-3"
    (tree / "scratch").mkdir(parents=True)
    (tree / "contrib" / "oran-interface").mkdir(parents=True)
    (tree / "ns3").write_text("#!/usr/bin/env python3\n")
    binary = tree / "build" / "scratch" / f"ns3.38.rc1-{PROGRAM}-default"
    programs = [str(binary), str(tree / "build" / "scratch" / f"ns3.38.rc1-{PROGRAM}-v2-default")]
    build_lock_path(tree).write_text(
        "#! /usr/bin/env python3\n"
        f"out_dir = '{tree / 'build'}'\n"
        "NS3_ENABLED_CONTRIBUTED_MODULES = ['ns3-oran-interface', "
        + ("'ns3-deltasim', " if module in ("configured", "built") else "")
        + "]\n"
        f"ns3_runnable_programs = {programs!r}\n"
        "NOT_A_LITERAL = os.getcwd()\n"
    )
    (tree / "cmake-cache").mkdir()
    (tree / "cmake-cache" / "CMakeCache.txt").write_text(
        f"e2sim_library_internal_e2sim:FILEPATH={e2sim}\n"
    )
    if link:
        (tree / "scratch" / f"{PROGRAM}.cc").symlink_to(
            REPO / "ns3" / "scenarios" / f"{PROGRAM}.cc"
        )
    if built:
        binary.parent.mkdir(parents=True)
        binary.write_text("")
    if module != "absent":  # "linked", "configured" or "built"
        (tree / "contrib" / "deltasim").symlink_to(REPO / "ns3" / "contrib" / "deltasim")
    if module == "built":
        (tree / "build" / "lib").mkdir(parents=True)
        (tree / "build" / "lib" / "libns3.38.rc1-deltasim-default.so").write_text("")
    return tree


def statuses(checks: list) -> dict[str, str]:
    return {c.what: c.status for c in checks}


def failing(checks: list) -> list:
    return [c for c in checks if c.status == FAIL]


def test_read_build_lock_keeps_literals_only(tmp_path: Path) -> None:
    lock = read_build_lock(fake_tree(tmp_path))
    assert lock is not None
    assert lock["NS3_ENABLED_CONTRIBUTED_MODULES"] == ["ns3-oran-interface", "ns3-deltasim"]
    assert "NOT_A_LITERAL" not in lock


def test_find_program_picks_the_closest_name_like_nsoran(tmp_path: Path) -> None:
    lock = read_build_lock(fake_tree(tmp_path))
    assert lock is not None
    found = find_program(lock, PROGRAM)
    assert found is not None and found.endswith(f"{PROGRAM}-default")
    assert find_program(lock, "other-scenario") is None


def test_ready_tree_has_no_failures(tmp_path: Path) -> None:
    checks = check_tree(fake_tree(tmp_path), REPO, [PROGRAM])
    assert failing(checks) == []
    assert any(c.status == OK and PROGRAM in c.what for c in checks)
    # Not a git checkout: the commits cannot be compared, which is a warning only.
    assert [c.status for c in checks if "commit" in c.what] == [WARN, WARN]


def test_missing_tree_says_how_to_point_to_it(tmp_path: Path) -> None:
    (check,) = check_tree(tmp_path / "nowhere", REPO, [PROGRAM])
    assert check.status == FAIL and "DELTASIM_NS3_PATH" in check.fix
    (check,) = check_tree(None, REPO, [PROGRAM])
    assert check.status == FAIL and "none given" in check.what


def test_unlinked_scenario_points_to_the_link_script(tmp_path: Path) -> None:
    (problem,) = failing(check_tree(fake_tree(tmp_path, link=False), REPO, [PROGRAM]))
    assert "not in scratch" in problem.what and "link-into-ns3.sh" in problem.fix


def test_unbuilt_scenario_points_to_the_build(tmp_path: Path) -> None:
    (problem,) = failing(check_tree(fake_tree(tmp_path, built=False), REPO, [PROGRAM]))
    assert "not built" in problem.what and "./ns3 build" in problem.fix


def test_binary_older_than_its_source_is_stale(tmp_path: Path) -> None:
    tree = fake_tree(tmp_path)
    binary = tree / "build" / "scratch" / f"ns3.38.rc1-{PROGRAM}-default"
    os.utime(binary, (0, 0))
    (problem,) = failing(check_tree(tree, REPO, [PROGRAM]))
    assert "before its last change" in problem.what


def test_missing_e2sim_fails(tmp_path: Path) -> None:
    tree = fake_tree(tmp_path, e2sim="e2sim_library_internal_e2sim-NOTFOUND")
    (problem,) = failing(check_tree(tree, REPO, [PROGRAM]))
    assert "e2sim" in problem.what


def test_unconfigured_tree_fails(tmp_path: Path) -> None:
    tree = fake_tree(tmp_path)
    build_lock_path(tree).unlink()
    (problem,) = failing(check_tree(tree, REPO, [PROGRAM]))
    assert "not configured" in problem.what and "build-ns3.sh" in problem.fix


def test_other_commit_is_a_warning_with_the_checkout_command(tmp_path: Path) -> None:
    tree = fake_tree(tmp_path)
    git = ["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    checks = check_tree(tree, REPO, [PROGRAM])
    (other,) = [c for c in checks if c.what.startswith("ns-3 is at")]
    assert other.status == WARN and "checkout 8c42089d" in other.fix
    info = tree_info(tree, REPO)
    assert info["commits"]["ns-3"] and info["matches_lock"] is False


def test_report_and_run_checks(tmp_path: Path) -> None:
    checks = run_checks(fake_tree(tmp_path), REPO)
    text = report(checks)
    assert text.splitlines()[0].startswith(("ok", "fail"))  # Python line
    assert "Ready to run experiments" in text or "problem(s)" in text
    assert statuses(run_checks(None, REPO))["no ns-O-RAN tree (none given)"] == FAIL


def test_module_states(tmp_path: Path) -> None:
    expected = {
        "absent": "ns-3 module deltasim: not in contrib/ (the scenarios need it)",
        "linked": "ns-3 module deltasim: linked but unknown to CMake (added after configure)",
        "configured": "ns-3 module deltasim: not built",
    }
    for state, what in expected.items():
        checks = check_tree(fake_tree(tmp_path / state, module=state), REPO, [PROGRAM])
        assert [c.what for c in failing(checks)] == [what], state
    checks = check_tree(fake_tree(tmp_path / "built"), REPO, [PROGRAM])
    assert statuses(checks)["ns-3 module deltasim: built (libns3.38.rc1-deltasim-default.so)"] == OK


def test_module_is_checked_inside_the_image(tmp_path: Path) -> None:
    # In the container the working folder holds configs/ and ns3/upstream.lock only.
    work = tmp_path / "work"
    (work / "ns3").mkdir(parents=True)
    shutil.copy(REPO / "ns3" / "upstream.lock", work / "ns3" / "upstream.lock")
    checks = check_tree(fake_tree(tmp_path / "image"), work, [PROGRAM])
    assert statuses(checks)["ns-3 module deltasim: built (libns3.38.rc1-deltasim-default.so)"] == OK
    checks = check_tree(fake_tree(tmp_path / "bare", module="absent"), work, [PROGRAM])
    assert "ns-3 module deltasim: not in contrib/ (the scenarios need it)" in [
        c.what for c in failing(checks)
    ]


def test_module_built_before_its_last_change(tmp_path: Path) -> None:
    tree = fake_tree(tmp_path)
    library = tree / "build" / "lib" / "libns3.38.rc1-deltasim-default.so"
    os.utime(library, (0, 0))
    checks = check_tree(tree, REPO, [PROGRAM])
    assert [c.what for c in failing(checks)] == [
        "ns-3 module deltasim: built before its last change"
    ]


def test_module_docs_do_not_ask_for_a_rebuild(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    module = repo / "ns3" / "contrib" / "deltasim"
    (module / "model").mkdir(parents=True)
    shutil.copy(REPO / "ns3" / "upstream.lock", repo / "ns3" / "upstream.lock")
    for name in ("CMakeLists.txt", "model/bridge.cc", "model/bridge.h", "README.md"):
        (module / name).write_text("")
        os.utime(module / name, (100, 100))
    tree = fake_tree(tmp_path)
    (tree / "contrib" / "deltasim").unlink()
    (tree / "contrib" / "deltasim").symlink_to(module)
    os.utime(tree / "build" / "lib" / "libns3.38.rc1-deltasim-default.so", (200, 200))
    os.utime(module / "README.md", (300, 300))
    assert failing(check_tree(tree, repo, [PROGRAM])) == []
    os.utime(module / "model" / "bridge.h", (300, 300))
    assert [c.what for c in failing(check_tree(tree, repo, [PROGRAM]))] == [
        "ns-3 module deltasim: built before its last change"
    ]
