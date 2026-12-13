# SPDX-License-Identifier: GPL-2.0-or-later
"""KPM reading and fingerprints. Fixtures are the first rows of a real
scenario A run (seed 1); run-b is run-a with a wall-clock start offset."""

from __future__ import annotations

import shutil
from pathlib import Path

from deltasim.kpm import KpmReader, kpm_digest
from tests.conftest import FIXTURES

RUN_A = FIXTURES / "kpm" / "run-a"
RUN_B = FIXTURES / "kpm" / "run-b"


def test_identical_runs_have_identical_digests(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(RUN_A, copy)
    assert kpm_digest(copy) == kpm_digest(RUN_A)


def test_start_offset_changes_raw_digest_but_not_normalized() -> None:
    assert kpm_digest(RUN_A) != kpm_digest(RUN_B)
    assert kpm_digest(RUN_A, normalize_time=True) == kpm_digest(RUN_B, normalize_time=True)


def test_reader_returns_only_new_complete_rows(tmp_path: Path) -> None:
    src = (RUN_A / "du-cell-2.txt").read_text().splitlines(keepends=True)
    target = tmp_path / "du-cell-2.txt"
    target.write_text("".join(src[:3]) + src[3].rstrip("\n"))  # last line incomplete
    reader = KpmReader(tmp_path)

    first = reader.read_new()["du-cell-2.txt"]
    assert [r["timestamp"] for r in first] == ["100", "100"]

    target.write_text("".join(src))
    second = reader.read_new()["du-cell-2.txt"]
    assert len(second) == len(src) - 3
    assert reader.read_new() == {}
