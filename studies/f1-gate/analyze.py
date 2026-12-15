# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G1, part 2: tables from the runs of sweep.py.

    uv run python studies/f1-gate/analyze.py [--out runs/f1-gate]

Writes points.csv (one row per run) and report.md in the output folder, and
prints the report. Each xApp run is compared with the baseline on the same
seed (paired). The check passes when, without noise, the xApp delivers more
than the baseline on every seed, and the mean gap with the most noise is
smaller than without noise.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]


@dataclass
class Run:
    seed: int
    interval_us: int
    fraction: float | None  # fixed split
    sigma: float | None  # xApp under noise
    throughput: float
    delay: float
    delivery: float
    actions: int = 0
    not_applied: int = 0
    noise_driven: int = 0  # actions the true SINR would not have triggered
    fallback_share: float = 0.0  # share of UE time on the fallback split


def load_xapp_details(run: Run, seed_dir: Path, params: dict[str, Any], sim_ms: float) -> None:
    weak_below = params["threshold_db"] - params["hysteresis_db"]
    good_above = params["threshold_db"] + params["hysteresis_db"]
    fallback = float(params["fallback_lte_fraction"])
    true_sinr: dict[tuple[int, int], float] = {}
    with (seed_dir / "observations.csv").open() as fh:
        for r in csv.DictReader(fh):
            if r["nr.sinr_db"]:
                true_sinr[(int(r["k"]), int(r["imsi"]))] = float(r["nr.sinr_db"])
    seen: set[int] = set()
    timeline: dict[int, list[tuple[float, float]]] = {}
    with (seed_dir / "actions.csv").open() as fh:
        for r in csv.DictReader(fh):
            run.actions += 1
            imsi, k, value = int(r["imsi"]), int(r["k"]), float(r["lte_fraction"])
            if r["status"] != "applied":
                run.not_applied += 1
                continue
            timeline.setdefault(imsi, []).append((float(r["t_applied_ms"]), value))
            truth = true_sinr.get((k, imsi))
            if truth is not None:
                if value == fallback:
                    run.noise_driven += truth >= weak_below
                elif imsi in seen:
                    run.noise_driven += truth <= good_above
                else:
                    run.noise_driven += truth < weak_below
            seen.add(imsi)
    on_fallback, covered = 0.0, 0.0
    for changes in timeline.values():
        changes.sort()
        for (t, value), (t_next, _) in zip(changes, [*changes[1:], (sim_ms, 0.0)], strict=True):
            covered += t_next - t
            on_fallback += (t_next - t) * (value == fallback)
    run.fallback_share = on_fallback / covered if covered else 0.0


def load_runs(out: Path) -> list[Run]:
    runs = []
    for manifest in sorted(out.glob("*/*/*/manifest.json")):
        run_dir = manifest.parent
        config = yaml.safe_load((run_dir / "config.resolved.yaml").read_text())
        with (run_dir / "summary.csv").open() as fh:
            (row,) = csv.DictReader(fh)
        if row["status"] != "ok":
            continue
        agent = config["agents"][0]
        noise = [d for d in config.get("degradations", []) if d["kind"] == "obs-noise"]
        xapp = agent["kind"] == "sinr-threshold"
        run = Run(
            seed=int(row["seed"]),
            interval_us=int(config["ns3_args"]["udpIntervalUs"]),
            fraction=None if xapp else float(agent["params"]["lte_fraction"]),
            sigma=float(noise[0]["params"]["sigma"]) if xapp and noise else (0.0 if xapp else None),
            throughput=float(row["dl_throughput_mbps"]),
            delay=float(row["dl_delay_ms"]),
            delivery=float(row["dl_delivery"]),
        )
        seed_dir = run_dir / f"seed-{run.seed:04d}"
        if xapp:
            load_xapp_details(run, seed_dir, agent["params"], 1000 * float(row["sim_time_s"]))
        else:
            with (seed_dir / "actions.csv").open() as fh:
                for r in csv.DictReader(fh):
                    run.actions += 1
                    run.not_applied += r["status"] != "applied"
        runs.append(run)
    return runs


def spread(values: Iterable[float], digits: int, sign: bool = False) -> str:
    values = list(values)
    f = f"{'+' if sign else ''}.{digits}f"
    mean = statistics.fmean(values)
    if len(values) == 1:
        return format(mean, f)
    return f"{mean:{f}} ({min(values):{f}} to {max(values):{f}})"


def write_csv(path: Path, header: list[str], rows: Iterable[list[object]]) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def label(run: Run) -> str:
    if run.sigma is None:
        return f"fixed split, LTE share {run.fraction:g}"
    return f"sinr-threshold, noise {run.sigma:g} dB"


def report(runs: list[Run], baseline: float) -> str:
    seeds = sorted({r.seed for r in runs})
    base = {r.seed: r for r in runs if r.fraction == baseline}
    sigmas = sorted({r.sigma for r in runs if r.sigma is not None})
    fixed = sorted({r.fraction for r in runs if r.fraction is not None})
    loads = sorted({r.interval_us for r in runs})
    lines = [
        "# Gate G1, part 2: the heuristic xApp against fixed splits",
        "",
        f"Seeds {', '.join(map(str, seeds))}; packet interval "
        f"{', '.join(map(str, loads))} µs per UE.",
        "Each cell: mean over seeds (lowest to highest). Noise: obs-noise on the",
        "NR SINR the xApp reads (sigma, dB). Delivery is the share of the packets sent",
        "that the UEs received; delay is one-way, at the application.",
        "",
        "## 1. Every configuration",
        "",
        "| configuration | throughput (Mb/s) | delivery | delay (ms) | actions | "
        "noise-driven actions | UE time on fallback |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    groups = [[r for r in runs if r.fraction == f and r.sigma is None] for f in fixed]
    groups += [[r for r in runs if r.sigma == s] for s in sigmas]
    for rs in groups:
        xapp = rs[0].sigma is not None
        lines.append(
            f"| {label(rs[0])} | {spread((r.throughput for r in rs), 2)} | "
            f"{spread((r.delivery for r in rs), 4)} | {spread((r.delay for r in rs), 2)} | "
            f"{spread((r.actions for r in rs), 0)} | "
            + (f"{spread((r.noise_driven for r in rs), 0)} | "
               f"{spread((100 * r.fallback_share for r in rs), 0)}% |" if xapp else "– | – |")
        )  # fmt: skip
    not_applied = sum(r.not_applied for r in runs)
    lines += [
        "",
        "*Actions*: every action the agent sent; the xApp sends one per UE at the",
        "first report and then one per switch. *Noise-driven*: actions the true",
        "SINR of that report would not have triggered. *UE time on fallback*: share",
        "of the UEs' time on the fallback split (all LTE), from their first action.",
        f"Actions not applied by ns-3: {not_applied}.",
        "",
        f"## 2. Gap to the baseline (LTE share {baseline:g}), paired by seed",
        "",
        "xApp minus baseline on the same seed. Delivery in percentage points.",
        "",
        "| noise (dB) | delivery (p.p.) | seeds with more delivery | throughput (Mb/s) "
        "| delay (ms) |",
        "| --- | --- | --- | --- | --- |",
    ]
    gaps: dict[float, list[float]] = {}
    for s in sigmas:
        pairs = [(r, base[r.seed]) for r in runs if r.sigma == s and r.seed in base]
        if not pairs:
            continue
        gaps[s] = [100 * (x.delivery - b.delivery) for x, b in pairs]
        lines.append(
            f"| {s:g} | {spread(gaps[s], 2, sign=True)} | "
            f"{sum(g > 0 for g in gaps[s])} of {len(pairs)} | "
            f"{spread((x.throughput - b.throughput for x, b in pairs), 2, sign=True)} | "
            f"{spread((x.delay - b.delay for x, b in pairs), 2, sign=True)} |"
        )
    lines += ["", "## 3. Check", ""]
    if 0.0 not in gaps or len(gaps) < 2:
        lines.append("Needs the xApp without noise and at least one noise level, and the baseline.")
        return "\n".join(lines) + "\n"
    clean, worst = gaps[0.0], gaps[max(gaps)]
    beats = all(g > 0 for g in clean)
    shrinks = statistics.fmean(worst) < statistics.fmean(clean)
    means = [statistics.fmean(gaps[s]) for s in sorted(gaps)]
    monotone = all(a >= b for a, b in itertools.pairwise(means))
    lines += [
        f"- {'PASS' if beats else 'FAIL'}: without noise, the xApp delivers more than the "
        f"baseline on {sum(g > 0 for g in clean)} of {len(clean)} seeds "
        f"(mean {statistics.fmean(clean):+.2f} p.p.).",
        f"- {'PASS' if shrinks else 'FAIL'}: the mean gap with {max(gaps):g} dB of noise "
        f"({statistics.fmean(worst):+.2f} p.p.) is smaller than without noise.",
        f"- The mean gap {'falls' if monotone else 'does not fall'} at every step of noise: "
        + ", ".join(f"{m:+.2f}" for m in means)
        + " p.p.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f1-gate")
    parser.add_argument(
        "--baseline",
        type=float,
        default=0.5,
        metavar="LTE",
        help="the fixed LTE share the xApp is compared with",
    )
    args = parser.parse_args()
    runs = load_runs(args.out)
    if not runs:
        print(f"no finished runs under {args.out}; run sweep.py first")
        return 1
    if len({r.interval_us for r in runs}) > 1:
        print(f"runs with more than one load under {args.out}; use one --out per load")
        return 1
    order = sorted(runs, key=lambda r: (r.sigma is not None, r.fraction or 0, r.sigma or 0, r.seed))
    write_csv(
        args.out / "points.csv",
        ["agent", "lte_fraction", "sigma_db", "seed", "interval_us", "dl_throughput_mbps",
         "dl_delivery", "dl_delay_ms", "actions", "not_applied", "noise_driven",
         "fallback_share"],
        (["fixed-split" if r.sigma is None else "sinr-threshold",
          "" if r.fraction is None else r.fraction, "" if r.sigma is None else r.sigma,
          r.seed, r.interval_us, r.throughput, r.delivery, r.delay, r.actions,
          r.not_applied, r.noise_driven, f"{r.fallback_share:.4f}"] for r in order),
    )  # fmt: skip
    text = report(runs, args.baseline)
    (args.out / "report.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
