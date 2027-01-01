# Contributing to DeltaSim

<!-- docs-test: skip: the CI jobs run these commands themselves -->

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
4. Update `CHANGELOG.md` under *Unreleased* and the docs the change touches;
   CI runs their commands ([below](#documents-that-ci-runs)).
5. Commit messages in English, imperative mood ("Add replay backend").

## Documents that CI runs

The commands of the README, the tutorials, the how-tos and
`docs/reference/agents.md` are run by `tests/docs`, and each output a
document shows is compared with what its command prints. The first marker
of a document, right after its title, says how it runs:

| Marker | What runs | When |
| --- | --- | --- |
| `<!-- docs-test: python -->` | the commands up to the first that uses Docker; all of them in "ns-3 tests" | CI, on every push |
| `<!-- docs-test: image -->` | every command, with `uv run deltasim` in the image under test | "ns-3 tests", on every pull request to `main` |
| `<!-- docs-test: long -->` | every command | "ns-3 tests", weekly, on tags and by hand |
| `<!-- docs-test: skip: <reason> -->` | nothing | never |

When you write one:

- The `bash` blocks run in order in one shell session, in a copy of the
  repository (its files, without the ones `.gitignore` leaves out): a
  variable or a function of one block is there in the next.
- A `text` block right after a `bash` block is its output. A line with only
  `…` stands for any number of lines, and `…` in a line for any text;
  trailing spaces and the progress lines of Docker Compose are left out.
- A block that should fail gets `<!-- docs-test: fails -->` on the line
  before it, and one that cannot run in CI gets
  `<!-- docs-test: skip: <reason> -->`.
- `git clone https://github.com/eliezerroman/deltasim.git` and the
  `cd deltasim` after it do nothing, since the copy is the clone, and
  neither does `docker compose ... pull`: the image under test is
  `DELTASIM_IMAGE`.

Run the Python documents (seconds):

```bash
uv run pytest -m docs
```

and, before a pull request that changes a command or an output, the image
documents on an image of your branch (about 25 minutes):

```bash
DELTASIM_IMAGE=deltasim:local docker compose -f docker/compose.yaml build deltasim
```

```bash
DELTASIM_IMAGE=deltasim:local uv run pytest -m docs_image
```

`-k 01-first-experiment` runs one document, and with `DOCS_TEST_LOG_DIR`
set to a folder each document's full output is kept there.

## Release (maintainer)

`scripts/release.py` keeps the version, the dates, the changelog and the
citation in step, and CI checks on every push that they agree
(`release.py check`).

1. In a branch, with the date you will create the tag on:

   ```bash
   uv run python scripts/release.py prepare X.Y.Z --date YYYY-MM-DD
   ```

   It sets the version in `pyproject.toml`, `uv.lock` and `CITATION.cff`
   (with `date-released`, without the previous release's `doi`), turns
   *Unreleased* in `CHANGELOG.md` into the section of X.Y.Z, and lists what
   is left to do by hand: the abstract of `CITATION.cff` and the status in
   `README.md`, `ROADMAP.md` and `docs/pt-BR/visao-geral.md`. `--dry-run`
   shows the changes without writing them; if the date moves, run it again
   with the new date.
2. Merge with a merge commit; wait until "Container images" and "ns-3 tests"
   are green on `main`.
3. On that date, publish a GitHub release with a new tag `vX.Y.Z` on
   `main`. The tag publishes the image `ghcr.io/eliezerroman/deltasim:X.Y.Z`
   and runs the ns-3 tests and the long documents; CI warns if the date in
   `CITATION.cff` is not the tag's. Zenodo mints the release's DOI.
4. In the first branch after the release, put the DOI in `CITATION.cff`,
   the badge and the table of `README.md` and the changelog, and set the
   next development version:

   ```bash
   uv run python scripts/release.py doi 10.5281/zenodo.NNNNNNNN
   ```

   ```bash
   uv run python scripts/release.py start X.Y.Z.dev0
   ```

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
