# Contributing to DeltaSim

Thank you for helping. This page tells you how to ask, report, and change code.

## Ask or report
- **Question or idea:** open a GitHub Discussion.
- **Bug:** open an issue with the bug template. Attach the run's
  `manifest.json`: it holds every version needed to reproduce the run.

## Set up for development

Python work (configs, agents, analysis) needs no ns-3:

```bash
uv sync --all-extras        # Python 3.11 and every dependency, from uv.lock
uv run pre-commit install   # checks run before each commit
uv run pytest               # unit tests, seconds
```

Anything that runs ns-3 happens in the container. The `test` service is the
image plus pytest and a copy of `src/`, `tests/`, `data/` and `docs/`, so
build it again after changing them (only the changed layers rebuild):

```bash
docker compose -f docker/compose.yaml build
docker compose -f docker/compose.yaml run --rm test pytest -m ns3   # 4-5 minutes
```

`run --rm test pytest` runs the unit tests in the container too.

## Change code
1. Open an issue first for anything larger than a fix, so we agree on the
   approach. Structural changes get an ADR in `docs/adr/`.
2. Branch from `main`; keep pull requests small and focused.
3. Add or update tests. New plugins need a unit test and a minimal example.
4. Update `CHANGELOG.md` under *Unreleased* and the docs the change touches.
5. Commit messages in English, imperative mood ("Add replay backend").

## Release (maintainer)
1. In a branch: set `version` in `pyproject.toml` and in `CITATION.cff`
   (with `date-released`, and without the previous release's `doi`), run
   `uv lock`, and turn *Unreleased* in `CHANGELOG.md` into a section for the
   new version. Update the status in `README.md` and `ROADMAP.md`.
2. Merge with a merge commit; wait until "Container images" is green on `main`.
3. Publish a GitHub release with a new tag `vX.Y.Z` on `main`. The tag
   publishes the image `ghcr.io/eliezerroman/deltasim:X.Y.Z` and runs the
   ns-3 tests; Zenodo mints the release's DOI.
4. In a new branch: put the DOI in `CITATION.cff`, `README.md` and the
   changelog, and set `pyproject.toml` to the next `.dev0` version.
   `CITATION.cff` keeps describing the latest release until the next one.

## Style
- Python: ruff (lint + format) and mypy, configured in `pyproject.toml`.
- C++ (`ns3/`): ns-3's `.clang-format` and naming conventions.
- Every file starts with `SPDX-License-Identifier: GPL-2.0-or-later`.
- Code, docs and commit messages are in English. The dissertation is in
  Portuguese; `docs/pt-BR/` holds a short overview.

## Use of AI assistants
Assisted contributions are welcome if you have reviewed and understood every
line. Say so in the pull request and keep the `Co-Authored-By` trailer.
