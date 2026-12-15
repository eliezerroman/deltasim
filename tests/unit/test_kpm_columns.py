# SPDX-License-Identifier: GPL-2.0-or-later
"""``deltasim kpm-columns``: every KPM column, its values and what DeltaSim reads."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from deltasim.cli import main
from deltasim.kpm import find_kpm_dir
from deltasim.kpm_columns import columns_markdown, describe, summarize
from tests.conftest import FIXTURES, REPO

OBS_A = FIXTURES / "kpm" / "obs-a"  # real files, first three periods (see test_observation)


@pytest.mark.parametrize(
    ("values", "summary"),
    [
        (["100", "200", "300"], "100 to 300"),
        (["0", "0.0"], "always 0"),
        (["00003"], "always 3"),
        (["", " "], "empty"),
        (["-inf", "-inf"], "always -inf"),
        (["1.5", "", "2"], "1.5 to 2, or empty"),
        (["4", "-inf"], "always 4, or -inf"),
        (["abc"], "always text"),
        ([], "no rows"),
    ],
)
def test_summarize(values: list[str], summary: str) -> None:
    assert summarize(values) == summary


def test_describe_reads_every_column_of_every_file() -> None:
    files = {f.name: f for f in describe(OBS_A)}
    assert sorted(files) == [
        "cu-cp-cell-1.txt", "cu-cp-cell-2.txt", "cu-up-cell-1.txt", "cu-up-cell-2.txt",
        "du-cell-2.txt",
    ]  # fmt: skip
    assert sum(len(f.columns) for f in files.values()) == 125
    assert {n: f.key for n, f in files.items()} == {
        "cu-cp-cell-1.txt": "cu-cp.lte", "cu-cp-cell-2.txt": "cu-cp.nr",
        "cu-up-cell-1.txt": "cu-up.lte", "cu-up-cell-2.txt": "cu-up.nr",
        "du-cell-2.txt": "du.nr",
    }  # fmt: skip
    up_nr = files["cu-up-cell-2.txt"]
    assert (up_nr.rows, up_nr.longer, up_nr.shorter, up_nr.t_ms) == (18, 18, 0, (100, 300))
    column = {c.name: c for c in files["cu-cp-cell-1.txt"].columns}
    assert (column["sameCellSinr"].values, column["sameCellSinr"].use) == (
        "always -inf",
        "`ue.lte.sinr_db`",
    )
    du = {c.name: c.use for c in files["du-cell-2.txt"].columns}
    assert du["TB.TotNbrDl.1"] == "not typed: always 0 in scenario A"
    assert du["DRB.BufferSize.Qos"] == "raw only"


def page_tables(text: str) -> dict[str, list[tuple[str, str]]]:
    """(column, use) of every table of a kpm-columns listing, by file."""
    tables: dict[str, list[tuple[str, str]]] = {}
    current = ""
    for line in text.splitlines():
        if heading := re.match(r"### `([^`]+)`", line):
            current = heading.group(1)
            tables[current] = []
        elif row := re.match(r"\| `(.+)` \| .+ \| (.+) \|$", line):
            tables[current].append((row.group(1), row.group(2)))
    return tables


def test_the_reference_page_matches_the_code() -> None:
    page = (REPO / "docs" / "reference" / "kpm-columns.md").read_text()
    match = re.search(r"<!-- columns:start -->\n(.*?)<!-- columns:end -->", page, re.S)
    assert match, "docs/reference/kpm-columns.md lost its markers"
    listed, expected = match.group(1), columns_markdown(describe(OBS_A))
    # The values come from a 10 s run, the fixture has 0.3 s: compare the rest.
    assert listed.splitlines()[0] == expected.splitlines()[0]
    assert page_tables(listed) == page_tables(expected), (
        "docs/reference/kpm-columns.md is out of date: regenerate it with "
        "`deltasim kpm-columns` on a 10 s run of f0-noop with seed 1"
    )


def seed_dir(tmp_path: Path) -> Path:
    """A seed directory laid out as a run writes it: the KPM files in ns3/<id>/."""
    shutil.copytree(OBS_A, tmp_path / "seed-0001" / "ns3" / "0f3c")
    return tmp_path / "seed-0001"


def test_find_kpm_dir(tmp_path: Path) -> None:
    seed = seed_dir(tmp_path)
    files = seed / "ns3" / "0f3c"
    assert find_kpm_dir(files) == files
    assert find_kpm_dir(seed) == files
    with pytest.raises(FileNotFoundError, match="no KPM files"):
        find_kpm_dir(tmp_path / "missing")
    shutil.copytree(files, seed / "ns3" / "9a1b")
    with pytest.raises(ValueError, match="KPM files in 2 directories"):
        find_kpm_dir(seed)


def test_the_commands_take_a_seed_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed = seed_dir(tmp_path)
    assert main(["kpm-columns", str(seed)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("125 columns in 5 files")
    assert '### `du-cell-2.txt`: `ue.raw["du.nr"]`' in out

    assert main(["digest", str(seed)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[1] for line in lines] == sorted(p.name for p in OBS_A.glob("*.txt"))

    assert main(["kpm-columns", str(tmp_path / "missing")]) == 2
    assert "no KPM files" in capsys.readouterr().err
