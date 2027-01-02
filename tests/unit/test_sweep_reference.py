# SPDX-License-Identifier: GPL-2.0-or-later
"""docs/reference/sweeps.md is generated from the sweep code and stays in step with it."""

from __future__ import annotations

import pytest

from deltasim.cli import main
from deltasim.sweep.collect import POINT_COLUMNS, SOURCE_COLUMNS
from deltasim.sweep.reference import sweeps_markdown
from deltasim.sweep.spec import SweepFile, SweepOutput, Variant
from tests.conftest import CONFIGS, REPO

PAGE = REPO / "docs" / "reference" / "sweeps.md"


def test_the_page_is_up_to_date() -> None:
    assert PAGE.read_text() == sweeps_markdown(), (
        "docs/reference/sweeps.md is out of date; regenerate it with: "
        "uv run deltasim docs sweeps > docs/reference/sweeps.md"
    )


def test_every_field_and_column_is_on_the_page() -> None:
    page = sweeps_markdown()
    for model, prefix in [(SweepFile, ""), (Variant, "variants.<name>."), (SweepOutput, "output.")]:
        for name, info in model.model_fields.items():
            assert f"| `{prefix}{info.alias or name}` |" in page
            assert info.description, f"{model.__name__}.{name} has no description"
    for column in (*POINT_COLUMNS, *SOURCE_COLUMNS):
        assert f"| `{column.name}` |" in page


def test_the_example_on_the_page_is_the_example_file() -> None:
    example = (CONFIGS / "sweeps" / "cell-radius.yaml").read_text()
    body = example[example.index("schema_version") :]
    yaml_block = sweeps_markdown().split("```yaml\n", 1)[1].split("```", 1)[0]
    strip = [line.split("#")[0].rstrip() for line in yaml_block.splitlines()]
    assert [line for line in strip if line] == [line for line in body.splitlines() if line]


def test_the_command_prints_the_page(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["docs", "sweeps"]) == 0
    assert capsys.readouterr().out == sweeps_markdown()
