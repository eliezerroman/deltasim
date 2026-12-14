# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario A calibration: tables from the runs of sweep.py.

    uv run python studies/f1-calibration/analyze.py [--out runs/f1-calibration]

Writes points.csv (one row per run), per_ue.csv (one row per run and UE) and
report.md in the output folder, and prints the report. The question is whether
an agent that adapts the LTE/NR split has room to beat the best fixed split.
"""

from __future__ import annotations

import argparse
import csv
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
PACKET_BITS = 1280 * 8
DELIVERY_FLOOR = 0.99  # for delay, only splits that deliver at least 99% compete
BETTER = 0.05  # in a period, a split is clearly better with 5% more packets...
MIN_PACKETS = 2  # ...and at least 2 more


@dataclass
class Run:
    ues: int
    interval_us: int
    fraction: float
    seed: int
    throughput: float
    delay: float
    delivery: float
    wall_per_sim: float
    # per UE: (tx packets, rx packets)
    totals: dict[int, tuple[int, int]] = field(default_factory=dict)
    # per UE and period end t_ms: (rx packets, mean delay or None)
    periods: dict[tuple[int, int], tuple[int, float | None]] = field(default_factory=dict)

    @property
    def load(self) -> tuple[int, int]:
        return (self.ues, self.interval_us)

    def ue_delay(self, imsi: int) -> float | None:
        rows = [(n, d) for (i, _), (n, d) in self.periods.items() if i == imsi and d is not None]
        packets = sum(n for n, _ in rows)
        return sum(n * d for n, d in rows) / packets if packets else None

    def ue_delivery(self, imsi: int) -> float:
        tx, rx = self.totals[imsi]
        return rx / tx if tx else 0.0


def offered_mbps(ues: int, interval_us: int) -> float:
    return ues * PACKET_BITS / interval_us


def load_runs(out: Path) -> list[Run]:
    runs = []
    for manifest in sorted(out.glob("*/*/*/manifest.json")):
        run_dir = manifest.parent
        config = yaml.safe_load((run_dir / "config.resolved.yaml").read_text())
        with (run_dir / "summary.csv").open() as fh:
            (row,) = csv.DictReader(fh)
        if row["status"] != "ok":
            continue
        run = Run(
            ues=int(config["ns3_args"]["ues"]),
            interval_us=int(config["ns3_args"]["udpIntervalUs"]),
            fraction=float(config["agents"][0]["params"]["lte_fraction"]),
            seed=int(row["seed"]),
            throughput=float(row["dl_throughput_mbps"]),
            delay=float(row["dl_delay_ms"]),
            delivery=float(row["dl_delivery"]),
            wall_per_sim=float(row["wall_per_sim_s"]),
        )
        seed_dir = run_dir / f"seed-{run.seed:04d}"
        (totals,) = seed_dir.glob("ns3/*/outcome_totals.csv")
        with totals.open() as fh:
            for r in csv.DictReader(fh):
                run.totals[int(r["imsi"])] = (int(r["tx_packets"]), int(r["rx_packets"]))
        with (seed_dir / "outcome.csv").open() as fh:
            for r in csv.DictReader(fh):
                delay = float(r["delay_mean_ms"]) if r["delay_mean_ms"] else None
                run.periods[(int(r["imsi"]), int(r["t_ms"]))] = (int(r["rx_packets"]), delay)
        runs.append(run)
    return runs


def spread(values: Iterable[float], digits: int, sign: bool = False) -> str:
    values = list(values)
    f = f"{'+' if sign else ''}.{digits}f"
    mean = statistics.fmean(values)
    if len(values) == 1:
        return format(mean, f)
    return f"{mean:{f}} ({min(values):{f}} to {max(values):{f}})"


def room_traffic(runs: list[Run]) -> dict[str, float]:
    """Room in delivered packets, for one load and seed (runs differ by split only)."""
    fixed = max(runs, key=lambda r: (r.throughput, -r.delay))
    imsis = sorted(fixed.totals)
    best = {i: max(runs, key=lambda r: (r.totals[i][1], -(r.ue_delay(i) or 0))) for i in imsis}
    fixed_rx = sum(fixed.totals[i][1] for i in imsis)
    clearly, counted, best_rx, period_fixed_rx = 0, 0, 0, 0
    for key in sorted(fixed.periods):
        f_n = fixed.periods[key][0]
        b_n = max(r.periods.get(key, (0, None))[0] for r in runs)
        if b_n == 0:
            continue
        counted += 1
        clearly += b_n >= f_n * (1 + BETTER) and b_n - f_n >= MIN_PACKETS
        best_rx += b_n
        period_fixed_rx += f_n
    return {
        "fraction": fixed.fraction,
        "throughput": fixed.throughput,
        "delivery": fixed.delivery,
        "ue_other": sum(best[i].fraction != fixed.fraction for i in imsis),
        "ue_gain": 100 * (sum(best[i].totals[i][1] for i in imsis) / fixed_rx - 1),
        "t_share": 100 * clearly / max(counted, 1),
        "t_gain": 100 * (best_rx / max(period_fixed_rx, 1) - 1),
    }


def room_delay(runs: list[Run]) -> dict[str, float] | None:
    """Room in delay among splits that deliver at least 99%, for one load and seed."""
    good = [r for r in runs if r.delivery >= DELIVERY_FLOOR]
    if not good:
        return None
    fixed = min(good, key=lambda r: r.delay)
    imsis = sorted(fixed.totals)
    rx, delay_sum, other = 0, 0.0, 0
    for i in imsis:
        options = [r for r in runs if r.ue_delivery(i) >= DELIVERY_FLOOR] or [fixed]
        best = min(options, key=lambda r: r.ue_delay(i) or float("inf"))
        other += best.fraction != fixed.fraction
        rx += best.totals[i][1]
        delay_sum += best.totals[i][1] * (best.ue_delay(i) or 0.0)
    ue_delay = delay_sum / max(rx, 1)
    return {
        "fraction": fixed.fraction,
        "delay": fixed.delay,
        "ue_other": other,
        "ue_delay": ue_delay,
        "ue_gain": ue_delay - fixed.delay,
    }


def write_csv(path: Path, header: list[str], rows: Iterable[list[object]]) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def shares(values: Iterable[float]) -> str:
    return ", ".join(f"{v:g}" for v in values)


def report(runs: list[Run]) -> str:
    by_load: dict[tuple[int, int], list[Run]] = defaultdict(list)
    for r in runs:
        by_load[r.load].append(r)
    loads = sorted(by_load, key=lambda load: (load[0], -load[1]))
    lines = [
        "# Scenario A calibration",
        "",
        "## 1. Fixed splits (all UEs alike)",
        "",
        "Mean over seeds (lowest to highest). Each UE receives one 1280-byte packet",
        "per interval. Delay is one-way, at the application, over the packets received.",
        "",
        "| UEs | interval (µs) | offered (Mb/s) | LTE share | throughput (Mb/s) | "
        "delivery | delay (ms) | wall s / sim s |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for load in loads:
        fractions: dict[float, list[Run]] = defaultdict(list)
        for r in by_load[load]:
            fractions[r.fraction].append(r)
        for f in sorted(fractions):
            rs = fractions[f]
            lines.append(
                f"| {load[0]} | {load[1]} | {offered_mbps(*load):.1f} | {f:g} | "
                f"{spread((r.throughput for r in rs), 1)} | "
                f"{spread((r.delivery for r in rs), 4)} | {spread((r.delay for r in rs), 2)} | "
                f"{statistics.fmean(r.wall_per_sim for r in rs):.1f} |"
            )

    per_seed: dict[tuple[int, int], list[list[Run]]] = {}
    for load in loads:
        seeds: dict[int, list[Run]] = defaultdict(list)
        for r in by_load[load]:
            seeds[r.seed].append(r)
        per_seed[load] = [seeds[s] for s in sorted(seeds) if len(seeds[s]) > 1]

    lines += [
        "",
        "## 2. Room in delivered traffic",
        "",
        "Best fixed: the split with the highest throughput, per seed. *Per UE*: each",
        "UE takes the fixed split under which it received the most; the table gives",
        "how many UEs prefer another split than the best fixed, and the packets",
        "gained. *Per UE and period*: each UE takes the best split in every 100 ms",
        "period; the table gives the share of UE-periods where some split received",
        "clearly more (5% and 2 packets), and the packets gained. Both combine runs",
        "in which the other UEs had other splits: they show room, not a result an",
        "agent can reach exactly (late packets also inflate the per-period gain a",
        "little).",
        "",
        "| UEs | interval (µs) | best fixed (per seed) | throughput (Mb/s) | delivery | "
        "per UE: UEs preferring another | per UE: gain (%) | "
        "per UE and period: clearly better (%) | per UE and period: gain (%) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for load in loads:
        xs = [room_traffic(rs) for rs in per_seed[load]]
        if not xs:
            continue
        lines.append(
            f"| {load[0]} | {load[1]} | {shares(x['fraction'] for x in xs)} | "
            f"{spread((x['throughput'] for x in xs), 1)} | "
            f"{spread((x['delivery'] for x in xs), 4)} | "
            f"{spread((x['ue_other'] for x in xs), 1)} of {load[0]} | "
            f"{spread((x['ue_gain'] for x in xs), 1, sign=True)} | "
            f"{spread((x['t_share'] for x in xs), 0)} | "
            f"{spread((x['t_gain'] for x in xs), 1, sign=True)} |"
        )

    lines += [
        "",
        "## 3. Room in delay",
        "",
        "Only splits that deliver at least 99% of the packets compete. Best fixed:",
        "the one with the lowest delay. *Per UE*: each UE takes its own best split",
        "(lowest delay among those that deliver 99% of its packets).",
        "",
        "| UEs | interval (µs) | best fixed (per seed) | delay (ms) | "
        "per UE: UEs preferring another | per UE: delay (ms) | per UE: gain (ms) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for load in loads:
        found = [room_delay(rs) for rs in per_seed[load]]
        ds = [d for d in found if d is not None]
        if not found:
            continue
        if not ds:
            lines.append(f"| {load[0]} | {load[1]} | no split delivers 99% | | | | |")
            continue
        missing = f" ({len(found) - len(ds)} seed(s) without one)" if len(ds) < len(found) else ""
        lines.append(
            f"| {load[0]} | {load[1]} | {shares(d['fraction'] for d in ds)}{missing} | "
            f"{spread((d['delay'] for d in ds), 2)} | "
            f"{spread((d['ue_other'] for d in ds), 1)} of {load[0]} | "
            f"{spread((d['ue_delay'] for d in ds), 2)} | "
            f"{spread((d['ue_gain'] for d in ds), 2, sign=True)} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f1-calibration")
    args = parser.parse_args()
    runs = load_runs(args.out)
    if not runs:
        print(f"no finished runs under {args.out}; run sweep.py first")
        return 1
    order = sorted(runs, key=lambda r: (r.load, r.fraction, r.seed))
    write_csv(
        args.out / "points.csv",
        ["ues", "interval_us", "offered_mbps", "lte_fraction", "seed", "dl_throughput_mbps",
         "dl_delivery", "dl_delay_ms", "wall_per_sim_s"],
        ([r.ues, r.interval_us, f"{offered_mbps(*r.load):.2f}", r.fraction, r.seed,
          r.throughput, r.delivery, r.delay, r.wall_per_sim] for r in order),
    )  # fmt: skip
    write_csv(
        args.out / "per_ue.csv",
        ["ues", "interval_us", "lte_fraction", "seed", "imsi", "tx_packets", "rx_packets",
         "delivery", "delay_ms"],
        ([r.ues, r.interval_us, r.fraction, r.seed, i, *r.totals[i],
          f"{r.ue_delivery(i):.4f}", f"{r.ue_delay(i) or 0:.3f}"]
         for r in order for i in sorted(r.totals)),
    )  # fmt: skip
    text = report(runs)
    (args.out / "report.md").write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
