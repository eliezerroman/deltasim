# SPDX-License-Identifier: GPL-2.0-or-later
"""Join the summaries of a sweep into one table, ``results.csv``.

One row per run (a point on a seed), in the order of sweep.json: the point,
its variant and one column per factor, then the run's row of ``summary.csv``
and where it came from. A run that has not ended, or that ended with a config
the sweep file no longer gives it, has no row; :func:`collect` counts them.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deltasim.outputs.schema import SUMMARY, Column
from deltasim.sweep.execute import RECORD, run_manifest
from deltasim.sweep.spec import SweepError, count

RESULTS = "results.csv"
POINT_COLUMNS = (
    Column("point", "str", "", "The point's folder name: its variant and levels."),
    Column("variant", "str", "", "The point's variant; empty in a sweep without variants."),
)
"""Before the factors."""
SOURCE_COLUMNS = (
    Column("config_sha256", "str", "", "SHA-256 of the run's resolved config."),
    Column("deltasim_version", "str", "", "The DeltaSim version that made the run."),
    Column("git_commit", "str", "", "The commit of the checkout, if it was a git checkout."),
    Column("image", "str", "", "The container image, if the run was in one (`DELTASIM_IMAGE`)."),
    Column(
        "run_dir",
        "str",
        "",
        "The seed's folder, relative to the sweep's: `tasks.csv` and the other files of the "
        "episode are there.",
    ),
)
"""After the summary's columns."""


@dataclass(frozen=True)
class Counts:
    runs: int
    ok: int
    failed: int
    missing: int
    """Not run, or not ended."""
    outdated: int
    """Ended with a config the sweep file no longer gives them."""

    def __str__(self) -> str:
        text = f"{count(self.runs)}: {self.ok} ok, {self.failed} failed, {self.missing} not run"
        if self.outdated:
            text += f", {self.outdated} made with an older version of the sweep file"
        return text


def read_record(sweep_dir: Path) -> dict[str, Any]:
    path = sweep_dir / RECORD
    if not path.is_file():
        raise SweepError(f"{sweep_dir} has no {RECORD}: it is not the folder of a deltasim sweep")
    record: dict[str, Any] = json.loads(path.read_text())
    return record


def results_header(factors: list[str]) -> list[str]:
    return [
        *(c.name for c in POINT_COLUMNS),
        *factors,
        "seed",
        *(name for name in SUMMARY.header if name != "seed"),
        *(c.name for c in SOURCE_COLUMNS),
    ]


def collect(sweep_dir: Path, out: Path | None = None) -> tuple[Path, Counts]:
    """Write the table of ``sweep_dir`` (to ``out``, or its results.csv) and count the runs."""
    record = read_record(sweep_dir)
    header = results_header(record["factors"])
    rows = []
    failed = missing = outdated = 0
    for run in record["runs"]:
        found = run_manifest(sweep_dir / run["dir"])
        if found is None:
            missing += 1
            continue
        manifest_path, manifest = found
        if manifest.get("config_sha256") != run["config_sha256"]:
            outdated += 1
            continue
        run_dir = manifest_path.parent
        with (run_dir / SUMMARY.file).open(newline="") as fh:
            summary = next((r for r in csv.DictReader(fh) if r["seed"] == str(run["seed"])), None)
        if summary is None:
            missing += 1
            continue
        failed += summary["status"] != "ok"
        episode = next(e for e in manifest["episodes"] if e["seed"] == run["seed"])
        git = manifest.get("git") or {}
        rows.append(
            {
                "point": run["point"],
                "variant": run["variant"] or "",
                **run["levels"],
                **summary,
                "config_sha256": manifest["config_sha256"],
                "deltasim_version": manifest["deltasim_version"],
                "git_commit": git.get("commit") or "",
                "image": (manifest.get("container") or {}).get("image") or "",
                "run_dir": str((run_dir / episode["dir"]).relative_to(sweep_dir)),
            }
        )
    out = out or sweep_dir / RESULTS
    tmp = out.with_name(f".{out.name}.tmp")
    with tmp.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, out)
    total = len(record["runs"])
    return out, Counts(total, len(rows) - failed, failed, missing, outdated)
