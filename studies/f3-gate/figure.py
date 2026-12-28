# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G3.4's figure: the wait of each task at the MEC, with the rApp at the MEC and in the cloud.

    uv run --group plots python studies/f3-gate/figure.py

One panel per variant, seed 1 by default: each dot is a task that reached the
MEC, at the instant it reached it, and its wait for a free slot. The bands are
the intervals in which the rApp's inference held one of the MEC's two slots,
in the run with the rApp at the MEC; the lower panel shades the same
intervals, in which nothing of the rApp ran at the MEC. Reads the runs of
gate.py (the replays, else the recordings) and writes results/figure-g3-4.png
and the numbers it plots, results/figure-g3-4.csv.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from analyze import REPO, RESULTS, RUNS, Run, mec_jobs, ms, run_dir
from matplotlib.patches import Patch

# The reference palette of the figures (one series, on a light surface).
SERIES = "#257de0"
BAND = "#e3e3e3"  # the rApp at the MEC: its inference holds a slot
BAND_LIGHT = "#f2f2f2"  # the same intervals in the other run
EDGE = "#bdbdbd"
TEXT = "#191919"
SECONDARY = "#666666"
GRID = "#ececec"
VARIANTS = (("f3-b-rapp-mec", "rApp at the MEC"), ("f3-b-rapp-cloud", "rApp in the cloud"))


def load(runs: Path, experiment: str, seed: int) -> Run:
    for mode in ("replay", "record"):
        path = run_dir(runs, mode, experiment, seed)
        if path is not None:
            return Run.load(experiment, seed, path)
    sys.exit(f"no run of {experiment}, seed {seed}, under {runs}: run gate.py first")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=RUNS)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, default=RESULTS / "figure-g3-4.png")
    args = parser.parse_args()

    runs = {experiment: load(args.runs, experiment, args.seed) for experiment, _ in VARIANTS}
    mec = runs["f3-b-rapp-mec"]
    end_ns = int(mec.config["sim_time_ms"]) * 1_000_000
    bands = [
        (j.start / 1e9, min(j.end or end_ns, end_ns) / 1e9)
        for j in mec_jobs(mec)
        if j.kind == "inference" and j.start is not None
    ]
    rows = []
    for experiment, _ in VARIANTS:
        for job in mec_jobs(runs[experiment]):
            if job.kind == "task" and job.start is not None:
                rows.append(
                    {
                        "experiment": experiment,
                        "seed": args.seed,
                        "task_id": job.ident,
                        "arrive_ms": ms(job.arrive),
                        "queue_ms": ms(job.start - job.arrive),
                    }
                )

    plt.rcParams.update(
        {
            "font.size": 9,
            "text.color": TEXT,
            "axes.labelcolor": TEXT,
            "xtick.color": SECONDARY,
            "ytick.color": SECONDARY,
        }
    )
    fig, axes = plt.subplots(2, 1, figsize=(7.5, 4.9), sharex=True, sharey=True, dpi=200)
    top = max([float(r["queue_ms"]) for r in rows] + [1.0]) * 1.12
    for ax, (experiment, title), band in zip(axes, VARIANTS, (BAND, BAND_LIGHT), strict=True):
        for a, b in bands:
            ax.axvspan(a, b, color=band, lw=0, zorder=0)
        mine = [r for r in rows if r["experiment"] == experiment]
        ax.scatter(
            [float(r["arrive_ms"]) / 1000 for r in mine],
            [float(r["queue_ms"]) for r in mine],
            s=22,
            color=SERIES,
            edgecolors="white",
            linewidths=0.8,
            zorder=3,
            clip_on=False,
        )
        waited = sum(float(r["queue_ms"]) > 0 for r in mine)
        ax.set_title(
            f"{title}: {len(mine)} tasks at the MEC, {waited} waited",
            loc="left",
            fontsize=9,
            color=TEXT,
        )
        ax.set_ylim(0, top)
        ax.set_xlim(0, end_ns / 1e9)
        ax.grid(axis="y", color=GRID, lw=0.6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(EDGE)
        ax.set_ylabel("wait for a slot (ms)")
    axes[-1].set_xlabel("instant the task reached the MEC (s)")
    fig.suptitle(
        f"Scenario B, seed {args.seed}: each task's wait for one of the MEC's two slots",
        x=0.01,
        y=0.985,
        ha="left",
        fontsize=10,
        color=TEXT,
    )
    fig.subplots_adjust(left=0.09, right=0.98, bottom=0.1, top=0.84, hspace=0.32)
    fig.legend(
        handles=[
            Patch(
                facecolor=BAND, edgecolor=EDGE, lw=0.6, label="the rApp's inference holds a slot"
            ),
            Patch(
                facecolor=BAND_LIGHT,
                edgecolor=EDGE,
                lw=0.6,
                label="the same intervals, in the other run",
            ),
        ],
        loc="upper left",
        bbox_to_anchor=(0.005, 0.96),
        ncols=2,
        frameon=False,
        fontsize=8,
        handlelength=1.4,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, metadata={"Software": None})
    data = args.out.with_suffix(".csv")
    with data.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    where = args.out.relative_to(REPO) if args.out.is_relative_to(REPO) else args.out
    print(f"wrote {where} and its numbers, {data.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
