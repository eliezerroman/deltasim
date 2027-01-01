# SPDX-License-Identifier: GPL-2.0-or-later
"""Runs the shell blocks of a Markdown document and compares what they print.

A document opts in with one group line, an HTML comment that GitHub does not
show, anywhere before its first ``bash`` block::

    <!-- docs-test: python -->        Python only (uv); in the fast CI it runs
                                      up to its first block that uses Docker
    <!-- docs-test: image -->         needs the DeltaSim image with ns-3
    <!-- docs-test: long -->          too long for every pull request: weekly
    <!-- docs-test: skip: <reason> --> never run; the reason says why

Before a block, ``<!-- docs-test: fails -->`` says that it must end with an
error and ``<!-- docs-test: skip: <reason> -->`` leaves it out. A ``text``
block that comes right after a ``bash`` block, with only blank lines between
them, is that block's output and is compared line by line: trailing spaces do
not count, ``…`` stands for any text within a line, and a line holding only
``…`` stands for any number of lines. Every other ``text`` block (a tree of
files, values "on our machine") is prose and is not compared.

All blocks of a document run in order in one bash session, as in the reader's
terminal, so ``cd``, variables and functions carry over from block to block.
The session runs in a copy of the repository, so the files a reader creates
stay out of the checkout. Two lines need no marker: cloning the repository
without ``--branch`` and the ``cd deltasim`` after it do nothing (the copy is
the clone), and ``docker compose ... pull`` does nothing (the image under test
is the one just built, named by DELTASIM_IMAGE).

In image mode, ``uv run deltasim`` runs inside that image, with the copy as
its working directory: a how-to written for a native install with ns-3 then
runs on a machine that has only Docker.
"""

from __future__ import annotations

import contextlib
import dataclasses
import difflib
import enum
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ELLIPSIS = "…"
GROUPS = ("python", "image", "long", "skip")

_MARKER = re.compile(r"^\s*<!--\s*docs-test:\s*(?P<body>.*?)\s*-->\s*$")
_FENCE = re.compile(r"^(?P<indent>\s*)```(?P<lang>[\w+-]*)\s*$")
_CLONE = re.compile(r"^\s*git clone https://github\.com/eliezerroman/deltasim\.git\s*$")
_CD_CLONE = re.compile(r"^\s*cd deltasim\s*$")
_PULL = re.compile(r"^\s*docker compose\b.*\spull\b")
_DOCKER = re.compile(r"\bdocker\b")
# What Docker Compose prints about itself on stderr while it creates and
# removes the container of `run --rm` (and its progress bars on a terminal).
_COMPOSE_NOISE = re.compile(
    r"^\s*(\[\+\]\s|[✔✘⠿⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]\s"
    r"|(Network|Container|Volume|Image)\s+\S+\s+"
    r"(Creating|Created|Starting|Started|Recreate|Recreated|Stopping|Stopped"
    r"|Removing|Removed|Pulling|Pulled|Waiting|Healthy|Running)\b)"
)
_START = "@@docs-test {} start@@"
_END = "@@docs-test {} end {}@@"
_LINE = re.compile(r"^@@docs-test (\d+) (start|end (-?\d+))@@$")


class DocError(ValueError):
    """A document's markers are malformed; the message names the file and line."""


class Mode(enum.Enum):
    PYTHON = "python"
    IMAGE = "image"
    LONG = "long"


@dataclass(frozen=True)
class Block:
    line: int
    code: str
    expected: str | None = None
    fails: bool = False
    skip: str | None = None

    @property
    def uses_docker(self) -> bool:
        return bool(_DOCKER.search(self.code))


@dataclass(frozen=True)
class Doc:
    path: Path
    group: str
    blocks: tuple[Block, ...]
    reason: str | None = None


@dataclass(frozen=True)
class Result:
    block: Block
    output: str
    status: int | None  # None: the session stopped before this block ended
    seconds: float = 0.0


def parse(text: str, path: Path) -> Doc | None:
    """The document's group and bash blocks; None if it has no bash block."""
    lines = text.splitlines()
    group: str | None = None
    reason: str | None = None
    pending: tuple[int, str] | None = None  # a block marker waiting for its block
    blocks: list[Block] = []
    last_bash_end: int | None = None  # index of the line closing the last bash block
    i = 0
    while i < len(lines):
        marker = _MARKER.match(lines[i])
        if marker:
            note = marker.group("body")
            kind, _, rest = note.partition(":")
            kind, rest = kind.strip(), rest.strip()
            if kind in GROUPS and group is None and not blocks:
                if kind == "skip" and not rest:
                    raise DocError(f"{path}:{i + 1}: 'skip' needs a reason after a colon")
                group, reason = kind, rest or None
            elif (kind == "fails" and not rest) or (kind == "skip" and rest):
                if pending is not None:
                    raise DocError(f"{path}:{pending[0] + 1}: marker not followed by a bash block")
                pending = (i, note)
            else:
                raise DocError(f"{path}:{i + 1}: unknown or misplaced marker {note!r}")
            i += 1
            continue
        fence = _FENCE.match(lines[i])
        if not fence:
            if pending is not None and lines[i].strip():
                raise DocError(f"{path}:{pending[0] + 1}: marker not followed by a bash block")
            i += 1
            continue
        indent, lang = fence.group("indent"), fence.group("lang")
        start = i
        i += 1
        body: list[str] = []
        while i < len(lines) and not re.match(r"^\s*```\s*$", lines[i]):
            body.append(lines[i][len(indent) :] if lines[i].startswith(indent) else lines[i])
            i += 1
        if i == len(lines):
            raise DocError(f"{path}:{start + 1}: code block never closed")
        code = "\n".join(body)
        if lang == "bash":
            fails, skip = False, None
            if pending is not None:
                fails = pending[1] == "fails"
                skip = None if fails else pending[1].partition(":")[2].strip()
                pending = None
            blocks.append(Block(line=start + 1, code=code, fails=fails, skip=skip))
            last_bash_end = i
        else:
            if pending is not None:
                raise DocError(f"{path}:{pending[0] + 1}: marker not followed by a bash block")
            between = lines[last_bash_end + 1 : start] if last_bash_end is not None else ["x"]
            if lang == "text" and not any(s.strip() for s in between):
                blocks[-1] = dataclasses.replace(blocks[-1], expected=code)
            last_bash_end = None
        i += 1
    if pending is not None:
        raise DocError(f"{path}:{pending[0] + 1}: marker not followed by a bash block")
    if not blocks:
        return None
    if group is None:
        raise DocError(
            f"{path}: has bash blocks but no group line; add one of "
            + ", ".join(f"<!-- docs-test: {g} -->" for g in GROUPS[:3])
            + " or <!-- docs-test: skip: <reason> --> before its first bash block"
        )
    return Doc(path=path, group=group, blocks=tuple(blocks), reason=reason)


def blocks_for(doc: Doc, mode: Mode) -> list[Block]:
    """The blocks that run in this mode: in Python mode, those before the first one using Docker."""
    if mode is not Mode.PYTHON:
        return list(doc.blocks)
    chosen: list[Block] = []
    for block in doc.blocks:
        if block.uses_docker and block.skip is None:
            break
        chosen.append(block)
    return chosen


def rewrite(code: str) -> str:
    """Applies the two rules that need no marker: the clone and the pull do nothing."""
    out: list[str] = []
    cloned = False
    for line in code.splitlines():
        if _CLONE.match(line):
            cloned = True
            out.append(": # docs-test: the copy of the repository is the clone")
        elif cloned and _CD_CLONE.match(line):
            out.append(": # docs-test: already in the copy")
        elif _PULL.match(line):
            out.append(": # docs-test: the image under test is DELTASIM_IMAGE")
        else:
            out.append(line)
    return "\n".join(out)


# In image mode `uv run deltasim ...` runs in the image under test, as
# `docker compose run deltasim deltasim ...` would, with the whole copy mounted.
_IMAGE_PRELUDE = r"""
uv() {
  if [ "$1" = run ] && [ "$2" = deltasim ]; then
    shift 2
    docker run --rm --shm-size=256m --user "$DELTASIM_UID:$DELTASIM_GID" -e HOME=/tmp \
      -e DELTASIM_NS3_PATH=/opt/ns-3 -v "$PWD:/work" -w /work "$DELTASIM_IMAGE" deltasim "$@"
  else
    command uv "$@"
  fi
}
"""


def script(blocks: Sequence[Block], mode: Mode) -> str:
    """One bash script for the session; markers around each block split its output."""
    parts = ["set -e", _IMAGE_PRELUDE if mode is Mode.IMAGE else ""]
    for n, block in enumerate(blocks):
        if block.skip is not None:
            continue
        code = rewrite(block.code)
        parts.append(f"printf '\\n{_START.format(n)}\\n'")
        if block.fails:
            # A subshell: the error must not end the session.
            parts.append(f"if (\n{code}\n); then __s=0; else __s=$?; fi")
            parts.append(f"printf '\\n{_END.format(n, '%s')}\\n' \"$__s\"")
        else:
            parts.append(code)
            parts.append(f"printf '\\n{_END.format(n, 0)}\\n'")
    return "\n".join(parts) + "\n"


def split_output(blocks: Sequence[Block], output: str) -> list[Result]:
    """The output of each block that started, from the markers the script printed."""
    texts: dict[int, list[str]] = {}
    ended: dict[int, int] = {}
    current: int | None = None
    for line in output.splitlines():
        m = _LINE.match(line)
        if m:
            n = int(m.group(1))
            if m.group(2) == "start":
                texts[n], current = [], n
            else:
                ended[n], current = int(m.group(3)), None
            continue
        if current is not None:
            texts[current].append(line)
    return [
        Result(block, "\n".join(texts[n]).strip("\n"), ended.get(n))
        for n, block in enumerate(blocks)
        if n in texts
    ]


def copy_repository(repo: Path, dest: Path) -> None:
    """Copies the files git knows about (tracked, or new and not ignored) into dest."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo,
        check=True,
        capture_output=True,
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        source = repo / name
        if not source.exists() and not source.is_symlink():
            continue  # deleted in the working tree
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)


def environment(mode: Mode, base: Mapping[str, str]) -> dict[str, str]:
    """The session's environment: the reader's terminal, without the venv pytest runs in."""
    env = dict(base)
    venv = env.pop("VIRTUAL_ENV", None)
    if venv:
        bin_dir = str(Path(venv) / "bin")
        env["PATH"] = os.pathsep.join(
            p for p in env.get("PATH", "").split(os.pathsep) if p != bin_dir
        )
    env.setdefault("DELTASIM_UID", str(os.getuid()))
    env.setdefault("DELTASIM_GID", str(os.getgid()))
    env["COMPOSE_ANSI"] = "never"
    if mode is Mode.IMAGE and not env.get("DELTASIM_IMAGE"):
        raise DocError(
            "image mode needs DELTASIM_IMAGE, the image under test "
            "(for example deltasim:local, built from this checkout)"
        )
    return env


def run(
    doc: Doc,
    mode: Mode,
    workdir: Path,
    env: Mapping[str, str],
    timeout_s: float,
    log: Path | None = None,
) -> list[Result]:
    """Runs the document's blocks for this mode in workdir; one Result per block that started."""
    blocks = blocks_for(doc, mode)
    began = time.monotonic()
    starts: dict[int, float] = {}
    ends: dict[int, float] = {}
    lines: list[str] = []
    with subprocess.Popen(
        ["bash", "-c", script(blocks, mode)],
        cwd=workdir,
        env=dict(env),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,  # its own process group, so a timeout stops every child
    ) as proc:
        timer = threading.Timer(timeout_s, _kill_group, [proc.pid])
        timer.start()
        try:
            assert proc.stdout is not None
            for line in _logged(proc.stdout, log):
                lines.append(line)
                m = _LINE.match(line.rstrip("\n"))
                if m:
                    stamps = starts if m.group(2) == "start" else ends
                    stamps[int(m.group(1))] = time.monotonic()
            status = proc.wait()
        finally:
            timer.cancel()
    now = time.monotonic()
    if status != 0:
        killed = now - began >= timeout_s
        lines.append(
            f"\ndocs-test: stopped after {timeout_s:.0f} s\n"
            if killed
            else f"\ndocs-test: the session ended with status {status}\n"
        )
    return [
        dataclasses.replace(r, seconds=ends.get(n, now) - starts[n])
        for r in split_output(blocks, "".join(lines))
        for n in [blocks.index(r.block)]
    ]


def _kill_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):  # already gone
        os.killpg(pid, signal.SIGKILL)


def _logged(stream: Iterable[str], log: Path | None) -> Iterator[str]:
    """The lines of stream, also written to log as they come, if a log is given."""
    if log is None:
        yield from stream
        return
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as out:
        for line in stream:
            out.write(line)
            out.flush()
            yield line


def clean(output: str) -> list[str]:
    """Output lines without trailing spaces, Compose's own lines and blank edges."""
    lines = [s.rstrip() for s in output.splitlines() if not _COMPOSE_NOISE.match(s)]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def matches(expected: str, actual: str) -> bool:
    """True if the actual output fits the expected one, with … as a wildcard."""
    want, got = clean(expected), clean(actual)
    patterns = [
        None
        if line.strip() == ELLIPSIS
        else re.compile(".*".join(re.escape(part) for part in line.split(ELLIPSIS)))
        for line in want
    ]
    # can[j]: the patterns from i on fit the output lines from j on. Filled
    # from the last pattern back, so no recursion however long the output.
    n = len(got)
    can = [j == n for j in range(n + 1)]
    for pattern in reversed(patterns):
        nxt = can
        can = [False] * (n + 1)
        for j in range(n, -1, -1):
            if pattern is None:  # any number of lines: none, or one and still any
                can[j] = nxt[j] or (j < n and can[j + 1])
            else:
                can[j] = j < n and bool(pattern.fullmatch(got[j])) and nxt[j + 1]
    return can[0]


def problems(doc: Doc, results: Sequence[Result]) -> list[str]:
    """What went wrong, block by block, as messages for a person."""
    messages = []
    for r in results:
        where = f"{doc.path}:{r.block.line}"
        if r.status is None:
            messages.append(f"{where}: the session stopped in this block\n{_tail(r.output)}")
        elif r.block.fails and r.status == 0:
            messages.append(f"{where}: should fail but ended with status 0\n{_tail(r.output)}")
        elif not r.block.fails and r.status != 0:
            messages.append(f"{where}: ended with status {r.status}\n{_tail(r.output)}")
        elif r.block.expected is not None and not matches(r.block.expected, r.output):
            diff = difflib.unified_diff(
                clean(r.block.expected),
                clean(r.output),
                "shown in the document",
                "printed",
                lineterm="",
            )
            messages.append(f"{where}: the output differs\n" + "\n".join(diff))
    return messages


def _tail(output: str, n: int = 40) -> str:
    lines = output.splitlines()
    return "\n".join((["…"] if len(lines) > n else []) + lines[-n:])
