# SPDX-License-Identifier: GPL-2.0-or-later
"""The executor of tests/docs: parsing, the session, the comparison of outputs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.docs.runner import (
    Doc,
    DocError,
    Mode,
    blocks_for,
    clean,
    copy_repository,
    environment,
    matches,
    parse,
    problems,
    rewrite,
    run,
)

DOC = """\
# A tutorial

<!-- docs-test: python -->

```bash
d=hello; echo "$d"
```

```text
hello
```

Some prose, then a tree that is not an output:

```text
not compared
```

<!-- docs-test: fails -->

```bash
false
```

<!-- docs-test: skip: needs a GPU -->

```bash
nvidia-smi
```

```bash
docker compose -f docker/compose.yaml run --rm deltasim deltasim validate x.yaml
```
"""


PY = "<!-- docs-test: python -->\n"


def doc_of(text: str) -> Doc:
    doc = parse(text, Path("doc.md"))
    assert doc is not None
    return doc


def test_parse_reads_groups_blocks_outputs_and_markers() -> None:
    doc = doc_of(DOC)
    assert doc.group == "python"
    assert [b.line for b in doc.blocks] == [5, 21, 27, 31]
    first, failing, skipped, docker = doc.blocks
    assert first.expected == "hello"
    assert failing.fails and failing.expected is None
    assert skipped.skip == "needs a GPU"
    assert docker.uses_docker and not first.uses_docker


def test_a_document_without_bash_blocks_needs_no_group() -> None:
    assert parse("# Only prose\n\n```text\nx\n```\n", Path("p.md")) is None


def test_the_group_skip_keeps_its_reason() -> None:
    doc = doc_of("<!-- docs-test: skip: compiles ns-3 for an hour -->\n```bash\nmake\n```\n")
    assert (doc.group, doc.reason) == ("skip", "compiles ns-3 for an hour")


def test_indented_blocks_lose_their_indent() -> None:
    doc = doc_of("<!-- docs-test: python -->\n1. Run:\n   ```bash\n   echo hi\n   ```\n")
    assert doc.blocks[0].code == "echo hi"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("```bash\necho\n```\n", "no group line"),
        ("<!-- docs-test: skip -->\n```bash\necho\n```\n", "needs a reason"),
        (f"{PY}<!-- docs-test: fast -->\n```bash\nx\n```\n", "unknown"),
        (f"{PY}<!-- docs-test: fails -->\nprose\n```bash\nx\n```\n", "not followed"),
        (f"{PY}<!-- docs-test: fails -->\n```text\nx\n```\n", "not followed"),
        (f"{PY}```bash\nx\n", "never closed"),
    ],
)
def test_malformed_documents_are_errors(text: str, message: str) -> None:
    with pytest.raises(DocError, match=message):
        parse(text, Path("bad.md"))


def test_python_mode_stops_at_the_first_block_using_docker() -> None:
    doc = doc_of(DOC + "\n```bash\necho after\n```\n")
    assert len(blocks_for(doc, Mode.PYTHON)) == 3
    assert len(blocks_for(doc, Mode.IMAGE)) == 5


def test_rewrite_drops_the_clone_and_the_pull() -> None:
    code = (
        "git clone https://github.com/eliezerroman/deltasim.git\n"
        "cd deltasim\n"
        "docker compose -f docker/compose.yaml pull\n"
        "uv sync"
    )
    lines = rewrite(code).splitlines()
    assert [line.startswith(":") for line in lines] == [True, True, True, False]
    tagged = "git clone --branch v0.4.0 https://github.com/eliezerroman/deltasim.git\ncd deltasim"
    assert rewrite(tagged) == tagged


@pytest.mark.parametrize(
    ("expected", "actual", "ok"),
    [
        ("a\nb", "a\nb", True),
        ("a\nb", "a  \nb\n\n", True),
        ("a\nb", "a\nc", False),
        ("a\nb", "a", False),
        ("run …: ok", "run runs/x/20270108T142233Z-3f9c2a1: ok", True),
        ("first\n…\nlast", "first\n1\n2\n3\nlast", True),
        ("first\n…\nlast", "first\nlast", True),
        ("first\n…\nlast", "first\n1\nnot last", False),
        ("SHA-256 67d342c90c48...", "SHA-256 67d342c90c48...", True),
        ("SHA-256 67d342c90c48...", "SHA-256 67d342c90c48abc", False),
        ("ok", " Container docker-deltasim-run-d9630b25cb6b Creating\nok", True),
    ],
)
def test_matches(expected: str, actual: str, ok: bool) -> None:
    assert matches(expected, actual) is ok


def test_clean_drops_what_compose_prints_about_itself() -> None:
    noise = (
        " Network docker_default Creating\n Network docker_default Created\n"
        " Container docker-deltasim-run-1 Creating\n Container docker-deltasim-run-1 Created\n"
        "[+] Running 1/1\n ✔ Network docker_default  Created\n"
    )
    assert clean(noise + "configs/x.yaml: ok\n") == ["configs/x.yaml: ok"]


def test_run_keeps_one_session_and_compares(tmp_path: Path) -> None:
    doc = doc_of(DOC)
    results = run(doc, Mode.PYTHON, tmp_path, environment(Mode.PYTHON, os.environ), 60)
    assert [(r.output, r.status) for r in results] == [("hello", 0), ("", 1)]
    assert problems(doc, results) == []


def test_run_reports_a_wrong_output_a_failure_and_a_success_that_should_fail(
    tmp_path: Path,
) -> None:
    text = (
        "<!-- docs-test: python -->\n```bash\necho bye\n```\n\n```text\nhello\n```\n\n"
        "<!-- docs-test: fails -->\n```bash\ntrue\n```\n\n```bash\necho before; exit 3\n```\n"
        "```bash\necho never\n```\n"
    )
    doc = doc_of(text)
    results = run(doc, Mode.PYTHON, tmp_path, environment(Mode.PYTHON, os.environ), 60)
    found = problems(doc, results)
    assert len(results) == 3
    assert "doc.md:2: the output differs" in found[0] and "+bye" in found[0]
    assert "doc.md:11: should fail" in found[1]
    assert "doc.md:15: the session stopped" in found[2] and "status 3" in found[2]


def test_run_stops_a_session_that_takes_too_long(tmp_path: Path) -> None:
    doc = doc_of("<!-- docs-test: python -->\n```bash\nsleep 30\n```\n")
    results = run(doc, Mode.PYTHON, tmp_path, environment(Mode.PYTHON, os.environ), 0.5)
    assert results[0].status is None and "stopped after" in results[0].output


def test_image_mode_runs_uv_run_deltasim_in_the_image(tmp_path: Path) -> None:
    doc = doc_of("<!-- docs-test: image -->\n```bash\ntype uv | head -1\n```\n")
    env = environment(Mode.IMAGE, {**os.environ, "DELTASIM_IMAGE": "deltasim:test"})
    (result,) = run(doc, Mode.IMAGE, tmp_path, env, 60)
    assert result.output == "uv is a function"


def test_image_mode_needs_the_image_under_test() -> None:
    env = {k: v for k, v in os.environ.items() if k != "DELTASIM_IMAGE"}
    with pytest.raises(DocError, match="DELTASIM_IMAGE"):
        environment(Mode.IMAGE, env)


def test_copy_repository_takes_tracked_and_new_files_but_not_ignored(tmp_path: Path) -> None:
    repo, dest = tmp_path / "repo", tmp_path / "copy"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".gitignore").write_text("runs/\n")
    (repo / "kept.txt").write_text("tracked")
    (repo / "new.txt").write_text("new")
    (repo / "runs").mkdir()
    (repo / "runs" / "out.csv").write_text("ignored")
    subprocess.run(["git", "add", "kept.txt", ".gitignore"], cwd=repo, check=True)
    copy_repository(repo, dest)
    copied = sorted(p.name for p in dest.rglob("*") if p.is_file())
    assert copied == [".gitignore", "kept.txt", "new.txt"]


def test_matches_a_long_output_without_recursion() -> None:
    lines = "\n".join(str(i) for i in range(5000))
    assert matches("0\n…\n4999", lines)
    assert not matches("0\n…\n5000", lines)
