# SPDX-License-Identifier: GPL-2.0-or-later
"""Data dictionary: the columns of every tabular file DeltaSim writes.

docs/reference/outputs.md is generated from this module
(``deltasim docs outputs``, F1) and tests check real files against it, so the
documentation cannot drift from the code. Bump OUTPUT_SCHEMA_VERSION on any
incompatible change and record it in CHANGELOG.md.
"""

from __future__ import annotations

from dataclasses import dataclass

OUTPUT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str  # int | float | str | bool
    unit: str
    description: str


@dataclass(frozen=True)
class TableSchema:
    file: str
    level: str  # experiment | episode
    description: str
    columns: tuple[Column, ...]

    @property
    def header(self) -> list[str]:
        return [c.name for c in self.columns]


STEPS = TableSchema(
    file="steps.csv",
    level="episode",
    description="One row per control step k of one episode.",
    columns=(
        Column("k", "int", "", "Step index, starting at 1."),
        Column("t_ms", "int", "ms", "Simulated time of the step, k x T."),
        Column("kpm_t_ms", "int", "ms", "Largest KPM timestamp seen at this step."),
        Column("kpm_rows", "int", "", "KPM rows received at this step, all files."),
        Column("n_actions", "int", "", "Actions sent to the backend at this step."),
        Column("wall_backend_s", "float", "s", "Wall time waiting for the backend."),
        Column("wall_agents_s", "float", "s", "Wall time spent in agents' decide()."),
    ),
)

SUMMARY = TableSchema(
    file="summary.csv",
    level="experiment",
    description="One row per seed (episode) of an experiment.",
    columns=(
        Column("seed", "int", "", "Seed, passed to ns-3 as RngRun."),
        Column(
            "status", "str", "", "ok, or the first line of the error (full text: episode.json)."
        ),
        Column("steps", "int", "", "Control steps completed."),
        Column("sim_time_s", "float", "s", "Simulated time covered."),
        Column("wall_time_s", "float", "s", "Wall time of the whole episode."),
        Column("wall_per_sim_s", "float", "", "Wall seconds per simulated second."),
        Column("kpm_sha256", "str", "", "SHA-256 over the per-file KPM digests."),
    ),
)

TABLES = (STEPS, SUMMARY)
