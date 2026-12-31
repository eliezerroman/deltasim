# SPDX-License-Identifier: GPL-2.0-or-later
"""The tutorials and how-tos run as written, and print what they show.

    uv run pytest -m docs                                     # Python only, about a minute
    DELTASIM_IMAGE=deltasim:local uv run pytest -m docs_image # the DeltaSim image, minutes each
    uv run pytest -m docs_long                                # the G3 how-to, about half an hour

Every Markdown file of the repository's top level and of docs/ that has a
bash block names its group; tests/docs/runner.py says how they run.
DOCS_TEST_LOG_DIR, if set, keeps the full output of each document there.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import REPO
from tests.docs.runner import Doc, DocError, Mode, copy_repository, environment, parse, problems
from tests.docs.runner import run as run_doc

TIMEOUT_S = {Mode.PYTHON: 600.0, Mode.IMAGE: 3600.0, Mode.LONG: 7200.0}


def markdown_files() -> list[Path]:
    return sorted([*REPO.glob("*.md"), *(REPO / "docs").rglob("*.md")])


def documents() -> list[Doc]:
    docs = []
    for path in markdown_files():
        doc = parse(path.read_text(), path.relative_to(REPO))
        if doc is not None:
            docs.append(doc)
    return docs


def _cases(*groups: str) -> list[Any]:
    try:
        docs = documents()
    except DocError:
        return []  # test_every_document_is_well_formed says what is wrong
    return [
        pytest.param(d, id=d.path.with_suffix("").as_posix()) for d in docs if d.group in groups
    ]


def test_every_document_is_well_formed() -> None:
    """Runs with the unit tests: a new tutorial cannot skip its group line."""
    errors = []
    for path in markdown_files():
        try:
            parse(path.read_text(), path.relative_to(REPO))
        except DocError as e:
            errors.append(str(e))
    assert not errors, "\n".join(errors)


def check(doc: Doc, mode: Mode, tmp_path: Path) -> None:
    env = environment(mode, os.environ)
    copy_repository(REPO, tmp_path)
    log_dir = os.environ.get("DOCS_TEST_LOG_DIR")
    name = doc.path.with_suffix("").as_posix().replace("/", "-")
    log = Path(log_dir) / f"{mode.value}-{name}.log" if log_dir else None
    began = time.monotonic()
    results = run_doc(doc, mode, tmp_path, env, TIMEOUT_S[mode], log)
    for r in results:
        print(f"{doc.path}:{r.block.line}: {r.seconds:7.1f} s")
    print(f"{doc.path}: {time.monotonic() - began:.1f} s in all")
    found = problems(doc, results)
    assert not found, "\n\n".join(found)


@pytest.mark.docs
@pytest.mark.parametrize("doc", _cases("python"))
def test_python_document(doc: Doc, tmp_path: Path) -> None:
    check(doc, Mode.PYTHON, tmp_path)


@pytest.mark.docs_image
@pytest.mark.parametrize("doc", _cases("python", "image"))
def test_image_document(doc: Doc, tmp_path: Path) -> None:
    check(doc, Mode.IMAGE, tmp_path)


@pytest.mark.docs_long
@pytest.mark.parametrize("doc", _cases("long"))
def test_long_document(doc: Doc, tmp_path: Path) -> None:
    check(doc, Mode.LONG, tmp_path)
