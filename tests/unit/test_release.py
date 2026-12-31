# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/release.py, on copies of the repository's own release files."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.conftest import REPO


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release", REPO / "scripts" / "release.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["release"] = module
    spec.loader.exec_module(module)
    return module


release = _load()
ENTRY = "### Added\n\n- `deltasim sweep`.\n"


def with_unreleased(texts: dict[str, str], body: str) -> dict[str, str]:
    """The files with `body` as the whole of the changelog's Unreleased section."""
    log = texts["CHANGELOG.md"]
    head = log.index("## [Unreleased]\n") + len("## [Unreleased]\n")
    nxt = log.index("\n## [", head) + 1
    return dict(
        texts, **{"CHANGELOG.md": log[:head] + ("\n" + body if body else "") + "\n" + log[nxt:]}
    )


@pytest.fixture
def texts() -> dict[str, str]:
    """The files as they are in the repository, with one change in Unreleased."""
    return with_unreleased(release.load(REPO), ENTRY)


def test_the_repository_is_in_step() -> None:
    assert release.problems(release.read(release.load(REPO))) == []


def test_versions_compare_with_dev_versions_before_their_release() -> None:
    assert release.key("0.4.0") < release.key("0.5.0.dev0") < release.key("0.5.0")
    assert release.key("0.10.0") > release.key("0.9.1")


def test_prepare_makes_a_release_in_step(texts: dict[str, str]) -> None:
    before = release.read(texts)
    out = release.prepare(texts, "0.5.0", "2027-05-22")
    state = release.read(out)
    assert (state.version, state.locked, state.cited) == ("0.5.0", "0.5.0", "0.5.0")
    assert state.cited_date == "2027-05-22" and state.cited_doi is None
    assert state.sections[:3] == (
        ("Unreleased", None),
        ("0.5.0", "2027-05-22"),
        (before.cited, before.sections[1][1]),
    )
    log = out["CHANGELOG.md"]
    assert f"## [Unreleased]\n\n## [0.5.0] - 2027-05-22\n\n{ENTRY}" in log
    repo = release.REPOSITORY
    assert f"[Unreleased]: {repo}/compare/v0.5.0...HEAD\n" in log
    assert f"[0.5.0]: {repo}/compare/v{before.cited}...v0.5.0\n" in log
    assert release.problems(state) == []
    assert release.problems(state, "v0.5.0") == []
    assert release.problems(state, "v0.5.1") != []
    # Nothing else changes, not even the README's badge of the previous DOI.
    assert out["README.md"] == texts["README.md"]


def test_prepare_refuses_an_empty_unreleased_section() -> None:
    with pytest.raises(release.ReleaseError, match="nothing to release"):
        release.prepare(with_unreleased(release.load(REPO), ""), "0.5.0", "2027-05-22")


@pytest.mark.parametrize(
    ("version", "date"), [("0.4.0", "2027-05-22"), ("0.5", "2027-05-22"), ("0.5.0", "22/05/2027")]
)
def test_prepare_refuses_bad_versions_and_dates(
    texts: dict[str, str], version: str, date: str
) -> None:
    with pytest.raises(release.ReleaseError):
        release.prepare(texts, version, date)


def test_prepare_again_moves_the_date(texts: dict[str, str]) -> None:
    out = release.prepare(texts, "0.5.0", "2027-05-22")
    moved = release.prepare(out, "0.5.0", "2027-05-29")
    state = release.read(moved)
    assert state.cited_date == "2027-05-29"
    assert state.sections[1] == ("0.5.0", "2027-05-29")
    assert release.problems(state) == []
    assert moved == release.prepare(texts, "0.5.0", "2027-05-29")
    with pytest.raises(release.ReleaseError, match=r"\.dev version"):
        release.prepare(out, "0.5.1", "2027-05-29")


def test_doi_then_start_keep_the_files_in_step(texts: dict[str, str]) -> None:
    out = release.add_doi(release.prepare(texts, "0.5.0", "2027-05-22"), "10.5281/zenodo.999")
    assert "date-released: 2027-05-22\ndoi: 10.5281/zenodo.999\n" in out["CITATION.cff"]
    readme = out["README.md"]
    assert (
        "zenodo.org/badge/DOI/10.5281/zenodo.999.svg)](https://doi.org/10.5281/zenodo.999)"
        in readme
    )
    previous = release.read(texts).cited_doi
    assert f"| {release.read(texts).cited} | [{previous}](https://doi.org/{previous}) |" in readme
    assert (
        "| --- | --- |\n| 0.5.0 | [10.5281/zenodo.999](https://doi.org/10.5281/zenodo.999) |\n"
        in readme
    )
    assert (
        "## [0.5.0] - 2027-05-22\n\nDOI: [10.5281/zenodo.999](https://doi.org/10.5281/zenodo.999).\n"
        in out["CHANGELOG.md"]
    )
    assert release.add_doi(out, "10.5281/zenodo.999") == out  # twice changes nothing
    out = release.start(out, "0.6.0.dev0")
    state = release.read(out)
    assert (state.version, state.locked, state.cited) == ("0.6.0.dev0", "0.6.0.dev0", "0.5.0")
    assert release.problems(state) == []


def test_start_refuses_a_version_that_is_not_after_the_release(texts: dict[str, str]) -> None:
    for version in ("0.4.0.dev0", "0.6.0"):
        with pytest.raises(release.ReleaseError):
            release.start(texts, version)


def test_check_finds_files_out_of_step(texts: dict[str, str]) -> None:
    out = release.prepare(texts, "0.5.0", "2027-05-22")
    stale_lock = dict(out, **{"uv.lock": texts["uv.lock"]})
    assert "uv lock" in release.problems(release.read(stale_lock))[0]
    wrong_date = dict(out)
    wrong_date["CITATION.cff"] = out["CITATION.cff"].replace("2027-05-22", "2027-05-21")
    assert "date-released 2027-05-21" in release.problems(release.read(wrong_date))[0]
    old_badge = release.add_doi(out, "10.5281/zenodo.999")
    old_badge["README.md"] = texts["README.md"]
    assert "DOI badge" in release.problems(release.read(old_badge))[0]


def test_main_dry_run_shows_a_diff_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in release.FILES:
        shutil.copy(REPO / name, tmp_path / name)
    log = tmp_path / "CHANGELOG.md"
    log.write_text(with_unreleased(release.load(tmp_path), ENTRY)["CHANGELOG.md"])
    before = release.load(tmp_path)
    args = ["--root", str(tmp_path), "prepare", "0.5.0", "--date", "2027-05-22"]
    assert release.main([*args, "--dry-run"]) == 0
    assert "+version: 0.5.0" in capsys.readouterr().out
    assert release.load(tmp_path) == before
    assert release.main(args) == 0
    assert (
        "on\n2027-05-22 publish a GitHub release with the new tag v0.5.0" in capsys.readouterr().out
    )
    assert release.main(["--root", str(tmp_path), "check", "--tag", "v0.5.0"]) == 0
    assert "::warning::" in capsys.readouterr().out  # 2027-05-22 is not today
