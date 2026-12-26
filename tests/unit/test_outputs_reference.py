# SPDX-License-Identifier: GPL-2.0-or-later
"""docs/reference/outputs.md is generated from the data dictionary and stays in step with it."""

from __future__ import annotations

import pytest

from deltasim.cli import main
from deltasim.outputs.reference import layout_markdown, outputs_markdown
from deltasim.outputs.schema import JSON_LINES, TABLES
from tests.conftest import REPO

PAGE = REPO / "docs" / "reference" / "outputs.md"


def test_the_page_is_up_to_date() -> None:
    assert PAGE.read_text() == outputs_markdown(), (
        "docs/reference/outputs.md is out of date; regenerate it with: "
        "uv run deltasim docs outputs > docs/reference/outputs.md"
    )


def test_every_table_and_column_is_on_the_page() -> None:
    page = outputs_markdown()
    for table in TABLES:
        assert f"## {table.file} · {table.title}" in page
        assert table.file in layout_markdown()
        for column in table.columns:
            assert f"| {column.name} | {column.dtype} |" in page


def test_the_command_prints_the_page(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["docs", "outputs"]) == 0
    assert capsys.readouterr().out == outputs_markdown()


def test_an_unknown_page_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["docs", "nothing"])
    assert "invalid choice: 'nothing'" in capsys.readouterr().err


def test_every_json_lines_field_is_on_the_page() -> None:
    page = outputs_markdown()
    for table in JSON_LINES:
        assert f"## {table.file} · {table.title}" in page
        assert table.file in layout_markdown()
        for column in table.columns:
            assert f"| {column.name} | {column.dtype} |" in page
