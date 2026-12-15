# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G1, part 2: tables from the runs of sweep.py.

    uv run python studies/f1-gate/analyze.py [--out runs/f1-gate]

Writes points.csv (one row per run) and report.md in the output folder, and
prints the report. Each xApp run is compared with the baseline on the same
seed (paired). The report checks that, without degradations, the xApp
delivers more than the baseline on every seed, and says for each degradation
whether the mean gap at its highest level is smaller than without it. A
last table counts only the packets received once every xApp run has applied
its first action: before that the UEs keep the scenario's initial split, so a
late first action (a long observation delay) narrows the whole-run gap by
itself.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import math
import statistics
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
# degradation -> (what its level is, unit, parameter that holds it)
LEVELS = {
    "obs-noise": ("noise on the NR SINR", "dB", "sigma"),
    "obs-delay": ("observation delay d_obs", "ms", "delay_ms"),
}


@dataclass
class Run:
    seed: int
    interval_us: int
    fraction: float | None  # a fixed split, or None for the xApp
    degradation: str | None  # the xApp's: "" without any, else its kind
    level: float
    throughput: float
    delay: float
    delivery: float
    actions: int = 0
    not_applied: Counter[str] = field(default_factory=Counter)  # status -> actions
    first_applied_ms: float = 0.0  # when the run's first action took effect
    rx: list[tuple[int, int]] = field(default_factory=list)  # (t_ms, packets) over UEs
    against_truth: int = 0  # actions the true SINR of that report would not have triggered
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
                run.not_applied[r["status"]] += 1
                continue
            timeline.setdefault(imsi, []).append((float(r["t_applied_ms"]), value))
            truth = true_sinr.get((k, imsi))
            if truth is not None:
                if value == fallback:
                    run.against_truth += truth >= weak_below
                elif imsi in seen:
                    run.against_truth += truth <= good_above
                else:
                    run.against_truth += truth < weak_below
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
        xapp = agent["kind"] == "sinr-threshold"
        kind, level = (None, 0.0) if not xapp else ("", 0.0)
        for d in config.get("degradations", []):  # sweep.py gives the xApp at most one
            kind, level = d["kind"], float(d["params"][LEVELS[d["kind"]][2]])
        run = Run(
            seed=int(row["seed"]),
            interval_us=int(config["ns3_args"]["udpIntervalUs"]),
            fraction=None if xapp else float(agent["params"]["lte_fraction"]),
            degradation=kind,
            level=level,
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
                    if r["status"] != "applied":
                        run.not_applied[r["status"]] += 1
        with (seed_dir / "actions.csv").open() as fh:
            applied = [float(r["t_applied_ms"]) for r in csv.DictReader(fh) if r["t_applied_ms"]]
        run.first_applied_ms = min(applied, default=math.inf)
        per_period: Counter[int] = Counter()
        with (seed_dir / "outcome.csv").open() as fh:
            for r in csv.DictReader(fh):
                per_period[int(r["t_ms"])] += int(r["rx_packets"])
        run.rx = sorted(per_period.items())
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
    if run.degradation is None:
        return f"fixed split, LTE share {run.fraction:g}"
    if not run.degradation:
        return "sinr-threshold, no degradation"
    what, unit, _ = LEVELS[run.degradation]
    return f"sinr-threshold, {what} {run.level:g} {unit}"


def report(runs: list[Run], baseline: float) -> str:
    seeds = sorted({r.seed for r in runs})
    base = {r.seed: r for r in runs if r.fraction == baseline}
    fixed = sorted({r.fraction for r in runs if r.fraction is not None})
    kinds = [k for k in LEVELS if any(r.degradation == k for r in runs)]
    loads = sorted({r.interval_us for r in runs})
    lines = [
        "# Gate G1, part 2: the heuristic xApp against fixed splits",
        "",
        f"Seeds {', '.join(map(str, seeds))}; packet interval "
        f"{', '.join(map(str, loads))} µs per UE.",
        "Each cell: mean over seeds (lowest to highest). Delivery is the share of",
        "the packets sent that the UEs received; delay is one-way, at the",
        "application.",
        "",
        "## 1. Every configuration",
        "",
        "| configuration | throughput (Mb/s) | delivery | delay (ms) | actions | "
        "against the true SINR | UE time on fallback |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    groups = [[r for r in runs if r.fraction == f] for f in fixed]
    groups.append([r for r in runs if r.degradation == ""])
    for kind in kinds:
        levels = sorted({r.level for r in runs if r.degradation == kind})
        groups += [[r for r in runs if r.degradation == kind and r.level == x] for x in levels]
    for rs in (g for g in groups if g):
        xapp = rs[0].degradation is not None
        lines.append(
            f"| {label(rs[0])} | {spread((r.throughput for r in rs), 2)} | "
            f"{spread((r.delivery for r in rs), 4)} | {spread((r.delay for r in rs), 2)} | "
            f"{spread((r.actions for r in rs), 0)} | "
            + (f"{spread((r.against_truth for r in rs), 0)} | "
               f"{spread((100 * r.fallback_share for r in rs), 0)}% |" if xapp else "– | – |")
        )  # fmt: skip
    not_applied = sum((r.not_applied for r in runs), Counter())
    why = ", ".join(f"{n} {status}" for status, n in sorted(not_applied.items()))
    lines += [
        "",
        "*Actions*: every action the agent sent; the xApp sends one per UE at the",
        "first report and then one per switch. *Against the true SINR*: actions",
        "the true SINR of that report would not have triggered (only noise causes",
        "them: a delayed observation is late, not wrong). *UE time on fallback*:",
        "share of the UEs' time on the fallback split (all LTE), from their first",
        f"action. Actions not applied by ns-3: {not_applied.total()}"
        + (f" ({why}; `episode_ended` = due after the end of the run)." if why else "."),
        "",
        f"## 2. Gap to the baseline (LTE share {baseline:g}), paired by seed",
        "",
        "xApp minus baseline on the same seed. Delivery in percentage points;",
        "level 0 is the xApp without degradations.",
    ]
    clean = [(r, base[r.seed]) for r in runs if r.degradation == "" and r.seed in base]
    means: dict[str, list[tuple[float, float]]] = {}
    for kind in kinds:
        what, unit, _ = LEVELS[kind]
        lines += [
            "",
            f"### {kind}: {what}",
            "",
            f"| level ({unit}) | delivery (p.p.) | seeds with more delivery | "
            "throughput (Mb/s) | delay (ms) |",
            "| --- | --- | --- | --- | --- |",
        ]
        levels = sorted({r.level for r in runs if r.degradation == kind})
        for x in [0.0, *levels]:
            pairs = clean if x == 0 else [
                (r, base[r.seed]) for r in runs
                if r.degradation == kind and r.level == x and r.seed in base
            ]  # fmt: skip
            if not pairs:
                continue
            gap = [100 * (r.delivery - b.delivery) for r, b in pairs]
            means.setdefault(kind, []).append((x, statistics.fmean(gap)))
            lines.append(
                f"| {x:g} | {spread(gap, 2, sign=True)} | "
                f"{sum(g > 0 for g in gap)} of {len(pairs)} | "
                f"{spread((r.throughput - b.throughput for r, b in pairs), 2, sign=True)} | "
                f"{spread((r.delay - b.delay for r, b in pairs), 2, sign=True)} |"
            )
    lines += ["", "## 3. Check", ""]
    if not clean:
        lines.append("Needs the xApp without degradations and the baseline on the same seeds.")
        return "\n".join(lines) + "\n"
    gaps = [100 * (r.delivery - b.delivery) for r, b in clean]
    beats = all(g > 0 for g in gaps)
    lines.append(
        f"- {'PASS' if beats else 'FAIL'}: without degradations, the xApp delivers more "
        f"than the baseline on {sum(g > 0 for g in gaps)} of {len(gaps)} seeds "
        f"(mean {statistics.fmean(gaps):+.2f} p.p.)."
    )
    for kind, series in means.items():
        if len(series) < 2:
            continue
        unit = LEVELS[kind][1]
        top, first = series[-1], series[0]
        shrinks = top[1] < first[1]
        monotone = all(a[1] >= b[1] for a, b in itertools.pairwise(series))
        lines.append(
            f"- {kind}: the mean gap at {top[0]:g} {unit} ({top[1]:+.2f} p.p.) is "
            f"{'smaller' if shrinks else 'not smaller'} than without it "
            f"({first[1]:+.2f} p.p.); by level it "
            f"{'falls at every step' if monotone else 'does not fall at every step'}: "
            + ", ".join(f"{m:+.2f}" for _, m in series)
            + " p.p."
        )
    lines += after_first_action(runs, base, [g for g in groups[len(fixed) :] if g])
    return "\n".join(lines) + "\n"


def after_first_action(runs: list[Run], base: dict[int, Run], groups: list[list[Run]]) -> list[str]:
    """Gap on the packets received once every xApp run has applied its first action."""
    starts = [r.first_applied_ms for g in groups for r in g if math.isfinite(r.first_applied_ms)]
    rx = next((r.rx for r in runs if len(r.rx) > 1), [])
    if not starts or not rx or not base:
        return []
    period = rx[1][0] - rx[0][0]
    cut = math.ceil(max(starts) / period) * period

    def received(run: Run) -> int:
        return sum(n for t, n in run.rx if t > cut)  # periods that start at or after cut

    lines = [
        "",
        "## 4. After every xApp has acted",
        "",
        "Until its first action takes effect, a UE keeps the scenario's initial",
        "split (ns-O-RAN's default, LTE share 0.5, the same as the baseline). The",
        f"latest first action of the xApp runs took effect at {max(starts):g} ms, so",
        f"this table counts only the packets received after {cut:g} ms: xApp over",
        "baseline on the same seed, in %. Set against section 2, it separates a",
        "late start from deciding on worse observations.",
        "",
        f"| configuration | packets received after {cut:g} ms (%) | seeds with more |",
        "| --- | --- | --- |",
    ]
    for rs in groups:
        gap = [
            100 * (received(r) - received(base[r.seed])) / received(base[r.seed])
            for r in rs
            if r.seed in base and received(base[r.seed])
        ]
        if gap:
            lines.append(
                f"| {label(rs[0])} | {spread(gap, 2, sign=True)} | "
                f"{sum(g > 0 for g in gap)} of {len(gap)} |"
            )
    return lines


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
    order = sorted(
        runs,
        key=lambda r: (r.degradation is not None, r.fraction or 0, r.degradation or "", r.level,
                       r.seed),
    )  # fmt: skip
    write_csv(
        args.out / "points.csv",
        ["agent", "lte_fraction", "degradation", "level", "seed", "interval_us",
         "dl_throughput_mbps", "dl_delivery", "dl_delay_ms", "actions", "not_applied",
         "against_true_sinr", "fallback_share"],
        (["fixed-split" if r.degradation is None else "sinr-threshold",
          "" if r.fraction is None else r.fraction, r.degradation or "",
          "" if r.degradation is None else r.level, r.seed, r.interval_us, r.throughput,
          r.delivery, r.delay, r.actions, r.not_applied.total(), r.against_truth,
          f"{r.fallback_share:.4f}"] for r in order),
    )  # fmt: skip
    text = report(runs, args.baseline)
    (args.out / "report.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
