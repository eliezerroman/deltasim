# SPDX-License-Identifier: GPL-2.0-or-later
"""Every column of a run's KPM files: what it holds and what DeltaSim reads from it.

``deltasim kpm-columns <dir>`` prints :func:`columns_markdown`;
docs/reference/kpm-columns.md is its output for scenario A. Run it on a new
scenario to see which columns carry data before choosing what an agent reads.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from deltasim.kpm import kpm_files
from deltasim.observation import (
    FILE_PATTERN,
    LTE_CELL,
    TIMESTAMP,
    column_use,
    normalize,
    source_key,
)
from deltasim.types import Rat


@dataclass(frozen=True)
class Column:
    name: str  # as normalize() writes it, the key of ue.raw[...]
    values: str  # what the file holds, e.g. "0 to 81.6", "always 0", "empty"
    use: str  # what DeltaSim reads from it (observation.column_use)


@dataclass(frozen=True)
class KpmFile:
    name: str
    key: str  # ue.raw key
    rows: int
    t_ms: tuple[int, int] | None  # first and last timestamp
    longer: int  # rows with more values than the header has columns
    shorter: int  # rows with fewer
    columns: tuple[Column, ...]


def summarize(values: Sequence[str]) -> str:
    """The values of one column in a few words: a range, a constant, or what else."""
    numbers: list[float] = []
    other: set[str] = set()
    for text in (v.strip() for v in values):
        try:
            value = float(text)
        except ValueError:
            other.add("empty" if text == "" else "text")
            continue
        if math.isfinite(value):
            numbers.append(value)
        else:
            other.add(text)
    parts = []
    if numbers:
        low, high = min(numbers), max(numbers)
        parts.append(f"always {low:g}" if low == high else f"{low:g} to {high:g}")
    if not numbers and len(other) == 1 and other != {"empty"}:
        return f"always {other.pop()}"
    parts += sorted(other)
    return ", or ".join(parts) if parts else "no rows"


def describe(directory: Path, lte_cell: int = LTE_CELL) -> list[KpmFile]:
    """Every KPM file in ``directory``, column by column."""
    described = []
    for path in kpm_files(directory):
        match = FILE_PATTERN.match(path.name)
        if match is None:
            continue
        kind, cell = match.group(1), int(match.group(2))
        rat: Rat = "lte" if cell == lte_cell else "nr"
        with path.open(newline="") as fh:
            header, *rows = list(csv.reader(fh)) or [[]]
        names = [normalize(c) for c in header]
        by_column: list[list[str]] = [[] for _ in names]
        for row in rows:
            for i, value in enumerate(row[: len(names)]):
                by_column[i].append(value)
        stamps = (
            [int(float(v)) for v in by_column[0] if v.strip()] if names[:1] == [TIMESTAMP] else []
        )
        described.append(
            KpmFile(
                name=path.name,
                key=source_key(kind, rat),
                rows=len(rows),
                t_ms=(min(stamps), max(stamps)) if stamps else None,
                longer=sum(len(row) > len(names) for row in rows),
                shorter=sum(len(row) < len(names) for row in rows),
                columns=tuple(
                    Column(name, summarize(values), column_use(kind, rat, name))
                    for name, values in zip(names, by_column, strict=True)
                ),
            )
        )
    return described


def columns_markdown(files: Sequence[KpmFile]) -> str:
    """A summary, then one table per file, as on docs/reference/kpm-columns.md."""
    columns = [c for f in files for c in f.columns]
    typed = sum(c.use.startswith("`") for c in columns)
    not_typed = sum(c.use.startswith("not typed") for c in columns)
    lines = [
        f"{len(columns)} columns in {len(files)} files: {typed} read by DeltaSim "
        f"(identifiers and typed fields), {not_typed} not typed on purpose, "
        f"{len(columns) - typed - not_typed} raw only.",
        "",
    ]
    for f in files:
        span = f", t = {f.t_ms[0]} to {f.t_ms[1]} ms" if f.t_ms else ""
        lines += [f'### `{f.name}`: `ue.raw["{f.key}"]`', "", f"{f.rows} rows{span}."]
        if f.longer:
            lines[-1] += (
                f" {f.longer} rows have more values than the header has columns;"
                " the extra values are ignored."
            )
        if f.shorter:
            lines[-1] += f" {f.shorter} rows have fewer values than the header has columns."
        lines += ["", "| Column | Values | In DeltaSim |", "| --- | --- | --- |"]
        lines += [f"| `{c.name}` | {c.values} | {c.use} |" for c in f.columns]
        lines.append("")
    return "\n".join(lines)
