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

Anything that runs ns-3 happens in the container:

```bash
docker compose -f docker/compose.yaml build
docker compose -f docker/compose.yaml run --rm deltasim pytest -m ns3
```

## Change code
1. Open an issue first for anything larger than a fix, so we agree on the
   approach. Structural changes get an ADR in `docs/adr/`.
2. Branch from `main`; keep pull requests small and focused.
3. Add or update tests. New plugins need a unit test and a minimal example.
4. Update `CHANGELOG.md` under *Unreleased* and the docs the change touches.
5. Commit messages in English, imperative mood ("Add replay backend").

## Style
- Python: ruff (lint + format) and mypy, configured in `pyproject.toml`.
- C++ (`ns3/`): ns-3's `.clang-format` and naming conventions.
- Every file starts with `SPDX-License-Identifier: GPL-2.0-or-later`.
- Code, docs and commit messages are in English. The dissertation is in
  Portuguese; `docs/pt-BR/` holds a short overview.

## Use of AI assistants
Assisted contributions are welcome if you have reviewed and understood every
line. Say so in the pull request and keep the `Co-Authored-By` trailer.
