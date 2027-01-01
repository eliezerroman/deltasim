# SPDX-License-Identifier: GPL-2.0-or-later
"""Keeps the version, the dates, the changelog and the citation of a release in step.

    uv run python scripts/release.py prepare 0.5.0 [--date 2027-05-22] [--dry-run]
    uv run python scripts/release.py check [--tag v0.5.0]
    uv run python scripts/release.py doi 10.5281/zenodo.123 [--dry-run]
    uv run python scripts/release.py start 0.6.0.dev0 [--dry-run]

prepare  sets the version in pyproject.toml and uv.lock, the version and date
         in CITATION.cff (without the previous release's DOI), and turns
         "Unreleased" in CHANGELOG.md into a section for the version, with
         the comparison links at the end of the file. The date is the day the
         tag will be created; without --date, today (UTC). Run again with
         another date, it moves the release to that date.
check    says whether those four files agree (CI runs it on every push).
         With --tag, also whether the tag is the version, and warns if the
         release date is not today.
doi      after Zenodo mints the release's DOI: puts it in CITATION.cff, in
         the badge and the table of README.md and in the release's section of
         CHANGELOG.md.
start    sets the next development version (X.Y.Z.devN) in pyproject.toml
         and uv.lock; CITATION.cff keeps describing the latest release.

Only the standard library: it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/eliezerroman/deltasim"
FILES = ("pyproject.toml", "uv.lock", "CITATION.cff", "CHANGELOG.md", "README.md")

RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
DEV = re.compile(r"^(\d+\.\d+\.\d+)\.dev\d+$")
DOI = re.compile(r"^10\.\d{4,9}/\S+$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SECTION = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\d{4}-\d{2}-\d{2}))?\s*$", re.M)


class ReleaseError(Exception):
    """A file is not as expected; the message says which and how."""


@dataclass(frozen=True)
class State:
    """What the release files say."""

    version: str  # pyproject.toml
    locked: str  # uv.lock
    cited: str  # CITATION.cff
    cited_date: str
    cited_doi: str | None
    sections: tuple[tuple[str, str | None], ...]  # CHANGELOG.md, newest first
    badge_doi: str | None  # README.md


def key(version: str) -> tuple[int, ...]:
    """A version for comparison: 0.5.0.dev0 comes after 0.4.0 and before 0.5.0."""
    m = DEV.match(version)
    base = m.group(1) if m else version
    if not RELEASE.match(base):
        raise ReleaseError(f"not a version: {version!r}")
    return (*(int(n) for n in base.split(".")), 0 if m else 1)


# --- reading -----------------------------------------------------------------


def _one(pattern: str, text: str, where: str) -> re.Match[str]:
    found = list(re.finditer(pattern, text, re.M))
    if len(found) != 1:
        raise ReleaseError(f"{where}: expected one line matching {pattern!r}, found {len(found)}")
    return found[0]


def read(texts: dict[str, str]) -> State:
    project = _table(texts["pyproject.toml"], "project")
    version = _one(r'^version = "([^"]+)"$', project, "pyproject.toml").group(1)
    locked = _one(r'^name = "deltasim"\nversion = "([^"]+)"$', texts["uv.lock"], "uv.lock").group(1)
    cff = texts["CITATION.cff"]
    cited = _one(r"^version: (\S+)$", cff, "CITATION.cff").group(1)
    cited_date = _one(r"^date-released: (\S+)$", cff, "CITATION.cff").group(1)
    doi = re.search(r"^doi: (\S+)$", cff, re.M)
    sections = tuple(
        (m.group("version"), m.group("date")) for m in _SECTION.finditer(texts["CHANGELOG.md"])
    )
    badge = re.search(r"zenodo\.org/badge/DOI/(\S+?)\.svg", texts["README.md"])
    return State(
        version=version,
        locked=locked,
        cited=cited,
        cited_date=cited_date,
        cited_doi=doi.group(1) if doi else None,
        sections=sections,
        badge_doi=badge.group(1) if badge else None,
    )


def _table(toml: str, name: str) -> str:
    """The lines of one [table] of a TOML file (enough for pyproject.toml's [project])."""
    m = re.search(rf"^\[{re.escape(name)}\]\n(.*?)(?=^\[|\Z)", toml, re.M | re.S)
    if not m:
        raise ReleaseError(f"pyproject.toml: no [{name}] table")
    return m.group(1)


# --- checking ----------------------------------------------------------------


def problems(state: State, tag: str | None = None) -> list[str]:
    """Every way in which the files disagree; empty if they are in step."""
    found = []
    if state.locked != state.version:
        found.append(
            f"uv.lock has deltasim {state.locked}, pyproject.toml {state.version}: run `uv lock`"
        )
    if not state.sections or state.sections[0] != ("Unreleased", None):
        found.append("CHANGELOG.md: the first section must be '## [Unreleased]'")
    released = [(v, d) for v, d in state.sections if v != "Unreleased"]
    if not released:
        return [*found, "CHANGELOG.md: no released version"]
    newest, newest_date = released[0]
    if RELEASE.match(state.version):
        if newest != state.version:
            found.append(
                f"CHANGELOG.md: the newest section is {newest}, but pyproject.toml says "
                f"{state.version}"
            )
        if state.cited != state.version:
            found.append(f"CITATION.cff: version {state.cited}, pyproject.toml {state.version}")
    elif DEV.match(state.version):
        if key(state.version) <= key(newest):
            found.append(
                f"pyproject.toml: {state.version} should come after the newest release, {newest}"
            )
        if state.cited != newest:
            found.append(f"CITATION.cff: version {state.cited}, the newest release is {newest}")
    else:
        found.append(f"pyproject.toml: {state.version!r} is not X.Y.Z nor X.Y.Z.devN")
    if newest_date is None:
        found.append(f"CHANGELOG.md: the section of {newest} has no date")
    elif state.cited == newest and state.cited_date != newest_date:
        found.append(
            f"CITATION.cff: date-released {state.cited_date}, CHANGELOG.md says {newest_date}"
        )
    if state.cited_doi and state.badge_doi != state.cited_doi:
        found.append(
            f"README.md: the DOI badge shows {state.badge_doi}, CITATION.cff {state.cited_doi}"
        )
    if tag is not None and tag != f"v{state.version}":
        found.append(f"the tag {tag} is not v{state.version}, the version in pyproject.toml")
    return found


# --- changing ----------------------------------------------------------------


def prepare(texts: dict[str, str], version: str, date: str) -> dict[str, str]:
    """The files of the release `version`, dated `date`."""
    if not RELEASE.match(version):
        raise ReleaseError(f"{version!r} is not a release version (X.Y.Z)")
    if not DATE.match(date):
        raise ReleaseError(f"{date!r} is not a date (YYYY-MM-DD)")
    state = read(texts)
    if state.version == version and state.cited == version:
        return _redate(texts, version, date)  # prepared already: the tag moves to `date`
    if not DEV.match(state.version) or key(version) <= key(state.cited):
        raise ReleaseError(
            f"pyproject.toml says {state.version} and the latest release is {state.cited}; "
            f"{version} must come after it, from a .dev version"
        )
    out = dict(texts)
    out["pyproject.toml"] = _set_project_version(texts["pyproject.toml"], version)
    out["uv.lock"] = _set_locked_version(texts["uv.lock"], version)
    cff = re.sub(r"^version: \S+$", f"version: {version}", texts["CITATION.cff"], flags=re.M)
    cff = re.sub(r"^date-released: \S+$", f"date-released: {date}", cff, flags=re.M)
    out["CITATION.cff"] = re.sub(r"^doi: \S+\n", "", cff, flags=re.M)
    out["CHANGELOG.md"] = _release_changelog(texts["CHANGELOG.md"], version, date)
    return out


def _redate(texts: dict[str, str], version: str, date: str) -> dict[str, str]:
    out = dict(texts)
    out["CITATION.cff"] = re.sub(
        r"^date-released: \S+$", f"date-released: {date}", texts["CITATION.cff"], flags=re.M
    )
    section = _one(rf"^## \[{re.escape(version)}\] - \S+$", texts["CHANGELOG.md"], "CHANGELOG.md")
    out["CHANGELOG.md"] = texts["CHANGELOG.md"].replace(
        section.group(0), f"## [{version}] - {date}", 1
    )
    return out


def _set_project_version(text: str, version: str) -> str:
    table = _table(text, "project")
    new = re.sub(r'^version = "[^"]+"$', f'version = "{version}"', table, count=1, flags=re.M)
    return text.replace(table, new, 1)


def _set_locked_version(text: str, version: str) -> str:
    return re.sub(
        r'^(name = "deltasim"\nversion = )"[^"]+"$', rf'\g<1>"{version}"', text, count=1, flags=re.M
    )


def _release_changelog(text: str, version: str, date: str) -> str:
    head = _one(r"^## \[Unreleased\][ \t]*\n", text, "CHANGELOG.md")
    nxt = _SECTION.search(text, head.end())
    body = text[head.end() : nxt.start() if nxt else len(text)]
    if not body.strip():
        raise ReleaseError("CHANGELOG.md: 'Unreleased' is empty; there is nothing to release")
    link = _one(
        rf"^\[Unreleased\]: {re.escape(REPOSITORY)}/compare/(\S+)\.\.\.HEAD$", text, "CHANGELOG.md"
    )
    previous = link.group(1)
    text = text[: head.end()] + f"\n## [{version}] - {date}\n" + text[head.end() :]
    return text.replace(
        link.group(0),
        f"[Unreleased]: {REPOSITORY}/compare/v{version}...HEAD\n"
        f"[{version}]: {REPOSITORY}/compare/{previous}...v{version}",
    )


def add_doi(texts: dict[str, str], doi: str) -> dict[str, str]:
    """The files with the DOI of the latest release (the one CITATION.cff describes)."""
    if not DOI.match(doi):
        raise ReleaseError(f"{doi!r} is not a DOI (10.xxxx/...)")
    state = read(texts)
    version = state.cited
    out = dict(texts)
    cff = re.sub(r"^doi: \S+\n", "", texts["CITATION.cff"], flags=re.M)
    out["CITATION.cff"] = re.sub(
        r"^(date-released: \S+\n)", rf"\g<1>doi: {doi}\n", cff, count=1, flags=re.M
    )
    readme = texts["README.md"]
    if state.badge_doi:
        # Only the badge: the previous release's row of the table keeps its DOI.
        readme = re.sub(
            r"(\[!\[DOI\]\(https://zenodo\.org/badge/DOI/)\S+?(\.svg\)\]\(https://doi\.org/)[^)\s]+\)",
            lambda m: f"{m.group(1)}{doi}{m.group(2)}{doi})",
            readme,
            count=1,
        )
    row = f"| {version} | [{doi}](https://doi.org/{doi}) |"
    if f"| {version} |" not in readme:
        readme = re.sub(
            r"^(\| Version \| DOI \|\n\| --- \| --- \|\n)", rf"\g<1>{row}\n", readme, flags=re.M
        )
        if row not in readme:
            raise ReleaseError("README.md: no '| Version | DOI |' table to add the DOI to")
    out["README.md"] = readme
    log = texts["CHANGELOG.md"]
    section = _one(rf"^## \[{re.escape(version)}\] - \S+\n", log, "CHANGELOG.md")
    line = f"\nDOI: [{doi}](https://doi.org/{doi}).\n"
    if not log[section.end() :].startswith(line):
        log = log[: section.end()] + line + log[section.end() :]
    out["CHANGELOG.md"] = log
    return out


def start(texts: dict[str, str], version: str) -> dict[str, str]:
    """The files with the next development version."""
    state = read(texts)
    if not DEV.match(version) or key(version) <= key(state.cited):
        raise ReleaseError(
            f"{version!r} must be X.Y.Z.devN, after the latest release {state.cited}"
        )
    out = dict(texts)
    out["pyproject.toml"] = _set_project_version(texts["pyproject.toml"], version)
    out["uv.lock"] = _set_locked_version(texts["uv.lock"], version)
    return out


# --- command line ------------------------------------------------------------

BY_HAND = """\
By hand, in the same branch:
  - the abstract in CITATION.cff, which still describes the previous release;
  - the status in README.md and ROADMAP.md, and docs/pt-BR/visao-geral.md.
Then merge with a merge commit, wait for "Container images" on main, and on
{date} publish a GitHub release with the new tag v{version} on main."""


def load(root: Path) -> dict[str, str]:
    return {name: (root / name).read_text() for name in FILES}


def save(root: Path, old: dict[str, str], new: dict[str, str], dry_run: bool) -> None:
    for name in FILES:
        if old[name] == new[name]:
            continue
        if dry_run:
            sys.stdout.writelines(
                difflib.unified_diff(
                    old[name].splitlines(keepends=True),
                    new[name].splitlines(keepends=True),
                    f"a/{name}",
                    f"b/{name}",
                )
            )
        else:
            (root / name).write_text(new[name])
            print(f"updated {name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="the files of a release")
    p.add_argument("version")
    p.add_argument("--date", default=dt.datetime.now(dt.UTC).date().isoformat())
    p.add_argument("--dry-run", action="store_true", help="show the changes, write nothing")
    c = sub.add_parser("check", help="do the files agree?")
    c.add_argument("--tag", help="the tag being released, e.g. v0.5.0")
    d = sub.add_parser("doi", help="the DOI Zenodo minted for the latest release")
    d.add_argument("doi")
    d.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("start", help="the next development version")
    s.add_argument("version")
    s.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    root: Path = args.root
    try:
        texts = load(root)
        if args.command == "check":
            state = read(texts)
            found = problems(state, args.tag)
            for message in found:
                print(f"release check: {message}", file=sys.stderr)
            if found:
                return 1
            today = dt.datetime.now(dt.UTC).date().isoformat()
            if args.tag and state.cited_date != today:
                # A warning, not an error: the tag exists already.
                print(
                    f"::warning::CITATION.cff dates the release {state.cited_date}, "
                    f"but the tag was created on {today}"
                )
            print(f"release check: ok ({state.version})")
            return 0
        if args.command == "prepare":
            new = prepare(texts, args.version, args.date)
            save(root, texts, new, args.dry_run)
            if not args.dry_run:
                print(BY_HAND.format(date=args.date, version=args.version))
        elif args.command == "doi":
            save(root, texts, add_doi(texts, args.doi), args.dry_run)
        else:
            save(root, texts, start(texts, args.version), args.dry_run)
    except ReleaseError as e:
        print(f"release: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
