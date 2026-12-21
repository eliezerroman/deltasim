# SPDX-License-Identifier: GPL-2.0-or-later
"""Gate G2: checks and tables from the runs of sweep.py.

    uv run python studies/f2-gate/analyze.py [--out runs/f2-gate]

Writes points.csv (one row per run), pairs.csv (one row per task with an
upload, with the SINR its UE reported last before the task left) and
report.md in the output folder, and prints the report.

Part 1 reads every run and counts what is not recorded, or recorded
inconsistently: task ids, the instants and parts of each latency, the energy
of each task, one row of edge_state.csv per node and step, and Little's law
on every node. Part 2 pairs each upload with the NR SINR of its UE at the last
report before the task left, and checks the criterion fixed before the runs:
Spearman's rho between SINR and upload time below 0 on every seed (the tasks
of the seed's runs at every radius together), and, from radius to radius, the
median SINR of the tasks falling and their median upload time rising. A last
check reads the edge model's code for any use of the SINR.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import itertools
import math
import statistics
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

import deltasim.edge

REPO = Path(__file__).resolve().parents[2]
TOL_MS = 1e-5  # instants and durations are written with 6 decimals (ns resolution)
TOL_J = 1e-6
ENERGY_PARTS = [
    "ue_compute_j",
    "ue_radio_transfer_j",
    "ue_radio_promotion_j",
    "ue_radio_tail_j",
    "ue_wait_j",
]
SINR_BINS = [(-math.inf, 5.0), (5.0, 10.0), (10.0, 15.0), (15.0, 25.0), (25.0, math.inf)]
SHOWN = 10  # problems listed per run in the report


@dataclass(frozen=True)
class Pair:
    """One task's upload and the NR SINR its UE reported last before the task left."""

    task_id: int
    imsi: int
    sinr_db: float
    report_ms: float
    leave_ms: float
    upload_ms: float
    uplink: str  # "nr", "lte" or "both": the radios that carried bytes during the upload
    download_ms: float | None
    latency_ms: float | None


@dataclass
class Run:
    seed: int
    radius_m: float
    agents: list[str]
    tasks: int = 0
    ok: int = 0
    unfinished: int = 0
    refused: int = 0
    problems: list[str] = field(default_factory=list)
    pairs: list[Pair] = field(default_factory=list)
    censored: int = 0  # remote tasks that left but whose upload did not end before the end
    no_report: int = 0  # uploads with no SINR report of their UE before they left
    report_sinr: list[float] = field(default_factory=list)  # every NR SINR report of the run


def num(row: Mapping[str, str], column: str) -> float | None:
    value = row[column]
    return None if value == "" else float(value)


def near(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


# -- part 1: every task recorded --------------------------------------------------------


def check_task(r: Mapping[str, str], start_ms: float, end_ms: float) -> list[str]:
    """What is missing or inconsistent in one row of tasks.csv."""
    out: list[str] = []
    tid, status, remote = r["task_id"], r["status"], r["target"] != "device"

    def problem(text: str) -> None:
        out.append(f"task {tid} ({status}, {r['target']}): {text}")

    def same(what: str, value: float | None, expected: float) -> None:
        if value is None:
            problem(f"{what} is empty")
        elif not near(value, expected, TOL_MS):
            problem(f"{what} is {value:.6f}, not {expected:.6f}")

    arrival, leave = num(r, "arrival_ms"), num(r, "leave_ms")
    if arrival is None or not start_ms <= arrival <= end_ms:
        problem(f"arrival_ms {r['arrival_ms']!r} is not within {start_ms:g} to {end_ms:g} ms")
        return out
    if status not in ("ok", "unfinished", "refused"):
        problem(f"unknown status {status!r}")
        return out
    if leave is not None:
        same("decision_ms", num(r, "decision_ms"), leave - arrival)
    up_end, start, end, result = (
        num(r, c) for c in ("upload_end_ms", "start_ms", "end_ms", "result_ms")
    )
    at_node = up_end if remote else leave
    if remote and up_end is not None and leave is not None:
        same("upload_ms", num(r, "upload_ms"), up_end - leave)
    if start is not None and at_node is not None:
        same("queue_ms", num(r, "queue_ms"), start - at_node)
    if end is not None and start is not None:
        same("exec_ms", num(r, "exec_ms"), end - start)
    if remote and result is not None and end is not None:
        same("download_ms", num(r, "download_ms"), result - end)
    if status == "ok":
        needed = ["leave_ms", "start_ms", "end_ms"]
        needed += ["upload_end_ms", "result_ms"] if remote else []
        for column in needed:
            if r[column] == "":
                problem(f"{column} is empty")
        parts = ["decision_ms", "queue_ms", "exec_ms"]
        parts += ["upload_ms", "download_ms"] if remote else []
        latency = num(r, "latency_ms")
        if latency is None:
            problem("latency_ms is empty")
        elif all(r[c] != "" for c in parts):
            same("latency_ms (sum of its parts)", latency, sum(float(r[c]) for c in parts))
            done = result if remote else end
            if done is not None and arrival is not None:
                same("latency_ms (result - arrival)", latency, done - arrival)
    # energy: every task that left its UE before the end has its energy, even unfinished
    if status != "refused" and leave is not None and leave < end_ms:
        total = num(r, "ue_total_j")
        if total is None:
            problem("ue_total_j is empty")
        else:
            parts_j = sum(num(r, c) or 0.0 for c in ENERGY_PARTS)
            if not near(total, parts_j, TOL_J):
                problem(f"ue_total_j is {total:.9f}, not the sum of its parts {parts_j:.9f}")
            # A finished task cost something. An unfinished one may not have: a task that
            # left just before the end, queued behind earlier uploads on its connection,
            # has sent nothing yet, and 0 J is right.
            if status == "ok" and total <= 0:
                problem("ue_total_j is not positive")
        if status == "ok" and remote:
            if (num(r, "ue_radio_transfer_j") or 0.0) <= 0:
                problem("ue_radio_transfer_j is not positive")
            host = num(r, "host_incremental_j")
            if host is None or host < 0:
                problem(f"host_incremental_j is {r['host_incremental_j']!r}")
        if status == "ok" and not remote and (num(r, "ue_compute_j") or 0.0) <= 0:
            problem("ue_compute_j is not positive")
    for column in [*ENERGY_PARTS, "ue_total_j", "host_incremental_j"]:
        value = num(r, column)
        if value is not None and value < 0:
            problem(f"{column} is negative")
    return out


def check_state(
    state: list[dict[str, str]],
    steps: list[dict[str, str]],
    nodes: set[str],
    tasks: list[dict[str, str]],
) -> list[str]:
    """One row per node and step in edge_state.csv, and Little's law on every node."""
    out: list[str] = []
    by_k: dict[int, list[str]] = {}
    for row in state:
        by_k.setdefault(int(row["k"]), []).append(row["node"])
    for k in (int(s["k"]) for s in steps):
        seen = by_k.pop(k, [])
        if sorted(seen) != sorted(nodes):
            out.append(f"edge_state k={k}: nodes {sorted(seen)}, expected {sorted(nodes)}")
    for k in sorted(by_k):
        out.append(f"edge_state k={k}: a step that steps.csv does not have")
    for node in sorted(nodes):
        rows = [row for row in state if row["node"] == node]
        if not rows:
            continue
        t_last = float(rows[-1]["t_ms"])
        area, before = 0.0, 0.0
        for row in rows:  # the integral of tasks on the node up to the last row ...
            area += float(row["in_system_mean"]) * (float(row["t_ms"]) - before)
            before = float(row["t_ms"])
        spent = 0.0  # ... and the time each task spent on the node up to then
        for t in tasks:
            if node.startswith("ue-"):
                if t["target"] != "device" or f"ue-{t['imsi']}" != node:
                    continue
                arrived = num(t, "leave_ms")
            else:
                if t["target"] != node:
                    continue
                arrived = num(t, "upload_end_ms")
            if arrived is None:
                continue  # never reached the node
            ended = num(t, "end_ms")
            ended = math.inf if ended is None else ended
            spent += max(0.0, min(ended, t_last) - min(arrived, t_last))
        if not near(area, spent, 0.01 + 1e-6 * spent):
            out.append(
                f"{node}: Little's law, {area:.4f} task·ms in edge_state.csv against "
                f"{spent:.4f} in tasks.csv"
            )
    return out


# -- part 2: uploads and SINR -----------------------------------------------------------


def uplink_of(r: Mapping[str, str]) -> str:
    nr, lte = int(r["up_nr_tb_bytes"] or 0), int(r["up_lte_tb_bytes"] or 0)
    return "both" if nr and lte else ("lte" if lte else "nr")


def pair_uploads(run: Run, tasks: list[dict[str, str]], obs: list[dict[str, str]]) -> None:
    reports: dict[int, list[tuple[float, float]]] = {}
    for row in obs:
        if row["nr.sinr_db"] != "":
            value = float(row["nr.sinr_db"])
            reports.setdefault(int(row["imsi"]), []).append((float(row["report_t_ms"]), value))
            run.report_sinr.append(value)
    for series in reports.values():
        series.sort()
    for r in tasks:
        if r["target"] == "device" or r["leave_ms"] == "":
            continue
        upload, leave, imsi = num(r, "upload_ms"), float(r["leave_ms"]), int(r["imsi"])
        if upload is None:
            run.censored += 1
            continue
        series = reports.get(imsi, [])
        i = bisect.bisect_right(series, (leave, math.inf)) - 1
        if i < 0:
            run.no_report += 1
            continue
        report_ms, sinr = series[i]
        run.pairs.append(
            Pair(
                task_id=int(r["task_id"]),
                imsi=imsi,
                sinr_db=sinr,
                report_ms=report_ms,
                leave_ms=leave,
                upload_ms=upload,
                uplink=uplink_of(r),
                download_ms=num(r, "download_ms"),
                latency_ms=num(r, "latency_ms") if r["status"] == "ok" else None,
            )
        )


def ranks(values: list[float]) -> list[float]:
    """Ranks from 1, ties given their mean rank."""
    order = sorted(range(len(values)), key=values.__getitem__)
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def spearman(x: list[float], y: list[float]) -> float:
    if len(x) < 3:
        return math.nan
    rx, ry = ranks(x), ranks(y)
    if len(set(rx)) < 2 or len(set(ry)) < 2:
        return math.nan
    return statistics.correlation(rx, ry)


def sinr_mentions() -> list[str]:
    """Lines of the edge model's code (the installed deltasim.edge) that mention the SINR."""
    root = Path(deltasim.edge.__file__).parent
    return [
        f"{path.relative_to(root.parent)}:{n}"
        for path in sorted(root.rglob("*.py"))
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if "sinr" in line.lower()
    ]


# -- loading and the report -------------------------------------------------------------


def load_runs(out: Path) -> list[Run]:
    runs = []
    for manifest in sorted(out.glob("*/*/*/manifest.json")):
        run_dir = manifest.parent
        config: dict[str, Any] = yaml.safe_load((run_dir / "config.resolved.yaml").read_text())
        (row,) = read_csv(run_dir / "summary.csv")
        if row["status"] != "ok":
            continue
        seed_dir = run_dir / f"seed-{int(row['seed']):04d}"
        run = Run(
            seed=int(row["seed"]),
            radius_m=float(config["ns3_args"]["cellRadius"]),
            agents=[a["kind"] for a in config["agents"]],
        )
        tasks = read_csv(seed_dir / "tasks.csv")
        steps = read_csv(seed_dir / "steps.csv")
        edge = config["edge"]
        end_ms = float(steps[-1]["t_ms"])  # the end of the episode: its last step
        run.tasks = len(tasks)
        run.ok = sum(t["status"] == "ok" for t in tasks)
        run.unfinished = sum(t["status"] == "unfinished" for t in tasks)
        run.refused = sum(t["status"] == "refused" for t in tasks)
        ids = sorted(int(t["task_id"]) for t in tasks)
        if ids != list(range(len(ids))):
            run.problems.append(f"task ids are not 0 to {len(ids) - 1}, each once")
        if run.tasks != int(row["tasks"]):
            run.problems.append(f"tasks.csv has {run.tasks} rows, summary.csv says {row['tasks']}")
        for t in tasks:
            run.problems += check_task(t, float(edge["start_ms"]), end_ms)
        nodes = {f"ue-{u}" for stream in edge["tasks"] for u in stream["ues"]}
        nodes |= {h["name"] for h in edge["hosts"]}
        run.problems += check_state(read_csv(seed_dir / "edge_state.csv"), steps, nodes, tasks)
        pair_uploads(run, tasks, read_csv(seed_dir / "observations.csv"))
        runs.append(run)
    return runs


def median(values: Iterable[float | None]) -> float:
    vs = [v for v in values if v is not None]
    return statistics.median(vs) if vs else math.nan


def p90(values: Iterable[float]) -> float:
    vs = list(values)
    if len(vs) < 2:
        return vs[0] if vs else math.nan
    return statistics.quantiles(vs, n=10, method="inclusive")[8]


def fmt(value: float, digits: int = 1) -> str:
    return "–" if math.isnan(value) else f"{value:.{digits}f}"


def write_csv(path: Path, header: list[str], rows: Iterable[list[object]]) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def check_line(ok: bool, text: str) -> str:
    return f"- {'PASS' if ok else 'FAIL'}: {text}"


def report(runs: list[Run]) -> tuple[str, bool]:
    seeds = sorted({r.seed for r in runs})
    radii = sorted({r.radius_m for r in runs})
    lines = [
        "# Gate G2: offloading latency, energy and node load in the logs",
        "",
        f"{len(runs)} runs: seeds {', '.join(map(str, seeds))} at cell radii "
        f"{', '.join(f'{x:g}' for x in radii)} m. Every task goes to one host; the",
        "agent reads only which UEs there are, never a radio value.",
        "",
        "## 1. Every task recorded",
        "",
        "Problems: rows of tasks.csv and edge_state.csv that are missing or that do",
        "not add up (task ids; the instants and parts of each latency; the energy",
        "of each task; one row per node and step; Little's law on every node).",
        "",
        "| radius (m) | seed | tasks | ok | unfinished | refused | problems |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in runs:
        lines.append(
            f"| {r.radius_m:g} | {r.seed} | {r.tasks} | {r.ok} | {r.unfinished} | "
            f"{r.refused} | {len(r.problems)} |"
        )
    for r in runs:
        if r.problems:
            lines += ["", f"Radius {r.radius_m:g} m, seed {r.seed}:", ""]
            lines += [f"- {p}" for p in r.problems[:SHOWN]]
            if len(r.problems) > SHOWN:
                lines.append(f"- and {len(r.problems) - SHOWN} more")
    lines += [
        "",
        "## 2. Upload time and SINR",
        "",
        "Each task that reached its host is paired with the NR SINR of its UE at",
        "the last report before the task left (`nr.sinr_db` in observations.csv,",
        "the true value). *Not finished*: uploads still under way at the end, left",
        "out. *Uplink*: the radios that carried bytes of the UE during the upload.",
        "",
        "### By cell radius",
        "",
        "| radius (m) | uploads | not finished | SINR of every report, median (dB) | "
        "SINR at the uploads, median (dB) | upload, median (ms) | upload, p90 (ms) | "
        "download, median (ms) | latency, median (ms) | uplink on LTE |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    by_radius: list[tuple[float, float, float]] = []
    for x in radii:
        rs = [r for r in runs if r.radius_m == x]
        ps = [p for r in rs for p in r.pairs]
        sinr, up = median(p.sinr_db for p in ps), median(p.upload_ms for p in ps)
        by_radius.append((x, sinr, up))
        lte = sum(p.uplink != "nr" for p in ps)
        lines.append(
            f"| {x:g} | {len(ps)} | {sum(r.censored for r in rs)} | "
            f"{fmt(median(v for r in rs for v in r.report_sinr))} | {fmt(sinr)} | "
            f"{fmt(up)} | {fmt(p90(p.upload_ms for p in ps))} | "
            f"{fmt(median(p.download_ms for p in ps))} | "
            f"{fmt(median(p.latency_ms for p in ps))} | {lte} of {len(ps)} |"
        )
    all_pairs = [p for r in runs for p in r.pairs]
    lines += [
        "",
        "### By SINR, every run",
        "",
        "| NR SINR at the upload | uploads | upload, median (ms) | upload, p90 (ms) | on NR only |",
        "| --- | --- | --- | --- | --- |",
    ]
    for lo, hi in SINR_BINS:
        ps = [p for p in all_pairs if lo <= p.sinr_db < hi]
        if not ps:
            continue
        name = (
            f"below {hi:g} dB"
            if math.isinf(lo)
            else (f"{lo:g} dB and above" if math.isinf(hi) else f"{lo:g} to {hi:g} dB")
        )
        lines.append(
            f"| {name} | {len(ps)} | {fmt(median(p.upload_ms for p in ps))} | "
            f"{fmt(p90(p.upload_ms for p in ps))} | {sum(p.uplink == 'nr' for p in ps)} |"
        )
    lines += [
        "",
        "### Spearman's rho between SINR and upload time",
        "",
        "Per seed, the tasks of its runs at every radius together (the criterion);",
        "per run, for information.",
        "",
        "| seed | uploads | rho, every radius | "
        + " | ".join(f"rho at {x:g} m" for x in radii)
        + " |",
        "| --- | --- | --- | " + " | ".join("---" for _ in radii) + " |",
    ]
    rho_seed: dict[int, float] = {}
    for s in seeds:
        ps = [p for r in runs if r.seed == s for p in r.pairs]
        rho_seed[s] = spearman([p.sinr_db for p in ps], [p.upload_ms for p in ps])
        cells = []
        for x in radii:
            run_ps = [p for r in runs if r.seed == s and r.radius_m == x for p in r.pairs]
            rho = spearman([p.sinr_db for p in run_ps], [p.upload_ms for p in run_ps])
            cells.append(fmt(rho, 2))
        lines.append(f"| {s} | {len(ps)} | {fmt(rho_seed[s], 2)} | " + " | ".join(cells) + " |")
    no_report = sum(r.no_report for r in runs)
    if no_report:
        lines += ["", f"{no_report} uploads left before their UE's first report and are left out."]

    problems = sum(len(r.problems) for r in runs)
    within = all(rho < 0 for rho in rho_seed.values())
    sinr_falls = all(a[1] > b[1] for a, b in itertools.pairwise(by_radius))
    upload_rises = all(a[2] < b[2] for a, b in itertools.pairwise(by_radius))
    mentions = sinr_mentions()
    agents = sorted({a for r in runs for a in r.agents})
    checks = [
        check_line(
            problems == 0,
            f"every task recorded: {problems} problems in {len(runs)} runs "
            f"({sum(r.tasks for r in runs)} tasks).",
        ),
        check_line(
            within,
            "the upload time falls as the SINR rises, on every seed: rho "
            + ", ".join(f"{fmt(rho_seed[s], 2)} (seed {s})" for s in seeds)
            + ".",
        ),
        check_line(
            len(by_radius) > 1 and sinr_falls and upload_rises,
            "from radius to radius the median SINR at the uploads falls ("
            + ", ".join(f"{fmt(v)} dB" for _, v, _ in by_radius)
            + ") and the median upload time rises ("
            + ", ".join(f"{fmt(v)} ms" for _, _, v in by_radius)
            + ").",
        ),
        check_line(
            not mentions and agents == ["fixed-placement"],
            "no rule written for it: "
            + (
                "no line of the edge model (`deltasim.edge`) mentions the SINR"
                if not mentions
                else f"the edge model mentions the SINR at {', '.join(mentions)}"
            )
            + f"; agents: {', '.join(agents)}.",
        ),
    ]
    passed = all(c.startswith("- PASS") for c in checks)
    lines += ["", "## 3. Check", "", *checks, "", f"Gate G2: {'PASS' if passed else 'FAIL'}."]
    return "\n".join(lines) + "\n", passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "runs" / "f2-gate")
    args = parser.parse_args()
    runs = sorted(load_runs(args.out), key=lambda r: (r.radius_m, r.seed))
    if not runs:
        print(f"no finished runs under {args.out}; run sweep.py first")
        return 1
    fields: list[tuple[str, Callable[[Run], object]]] = [
        ("radius_m", lambda r: f"{r.radius_m:g}"),
        ("seed", lambda r: r.seed),
        ("tasks", lambda r: r.tasks),
        ("tasks_ok", lambda r: r.ok),
        ("tasks_unfinished", lambda r: r.unfinished),
        ("problems", lambda r: len(r.problems)),
        ("uploads", lambda r: len(r.pairs)),
        ("uploads_not_finished", lambda r: r.censored),
        ("sinr_reports_median_db", lambda r: fmt(median(r.report_sinr), 3)),
        ("sinr_uploads_median_db", lambda r: fmt(median(p.sinr_db for p in r.pairs), 3)),
        ("upload_median_ms", lambda r: fmt(median(p.upload_ms for p in r.pairs), 3)),
        ("upload_p90_ms", lambda r: fmt(p90(p.upload_ms for p in r.pairs), 3)),
        ("spearman_rho", lambda r: fmt(spearman([p.sinr_db for p in r.pairs],
                                                [p.upload_ms for p in r.pairs]), 4)),
        ("uplinks_on_lte", lambda r: sum(p.uplink != "nr" for p in r.pairs)),
    ]  # fmt: skip
    header = [n for n, _ in fields]
    write_csv(args.out / "points.csv", header, ([f(r) for _, f in fields] for r in runs))
    write_csv(
        args.out / "pairs.csv",
        ["radius_m", "seed", "task_id", "imsi", "report_t_ms", "nr_sinr_db", "leave_ms",
         "upload_ms", "uplink", "download_ms", "latency_ms"],
        ([f"{r.radius_m:g}", r.seed, p.task_id, p.imsi, f"{p.report_ms:g}", p.sinr_db,
          f"{p.leave_ms:.6f}", f"{p.upload_ms:.6f}", p.uplink,
          "" if p.download_ms is None else f"{p.download_ms:.6f}",
          "" if p.latency_ms is None else f"{p.latency_ms:.6f}"]
         for r in runs for p in r.pairs),
    )  # fmt: skip
    text, passed = report(runs)
    (args.out / "report.md").write_text(text)
    print(text)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
