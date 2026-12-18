# SPDX-License-Identifier: GPL-2.0-or-later
"""F2 spike: run the spike's ns-3 program in each variant and answer its pauses.

    uv run python studies/f2-spike/spike.py run --jobs 4 --only kpm hosts conn path harq
    uv run python studies/f2-spike/spike.py run --jobs 1 --only timing
    uv run python studies/f2-spike/spike.py repeat
    uv run python studies/f2-spike/spike.py report

``run`` needs the ns-O-RAN tree with ``scratch/f2-spike.cc`` linked and built
(README.md says how), from ``--ns3`` or ``$DELTASIM_NS3_PATH``. Each run gets
``runs/f2-spike/<variant>-s<seed>/``; a run that ended with exit code 0 is not
run again. ``repeat`` runs three timing variants again, alternating, into
``runs/f2-spike/repeat-<n>/`` and writes ``results/repeats.csv``. ``report``
reads the folders and writes ``results/report.md``.

The Python side here is a stand-in for SimPy: at a pause it reads the events
(the last byte of a task reached its host) and answers with the instant the
result leaves, t_upload_end + t_exec of that host, the same rule the
program's ``internal`` mode applies on its own. So every mode must give the
same tasks and the same KPMs, and any difference is an error of the pauses.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RUNS = REPO / "runs" / "f2-spike"
RESULTS = HERE / "results"

SIM_TIME_S = 6.0
SEEDS = (1, 2, 3)
TASK_IN_BYTES = 150528  # the program's default taskInBytes
T_EXEC_NS = {"mec": 20_000_000, "cloud": 5_000_000}  # test values, as in f2-spike.cc
# ns-O-RAN's NR scheduler can give a UE an uplink grant every slot while that
# UE cannot use it (6-byte grants at MCS 0): no transmission, no HARQ feedback,
# and each process comes back only at the 20-slot HARQ timeout. With 20
# processes (the default) they run out and the scheduler asserts (README,
# "Problems found"). 40 leaves scenario A's KPMs unchanged (hosts-idle).
HARQ = {"ns3::MmWavePhyMacCommon::NumHarqProcess": "40"}
# The hosts' internet stacks would take numbers from ns-3's automatic stream
# counter and shift the scenario's random draws (README, "Problems found");
# "fixed" builds them without it. hosts-idle-auto shows the shift.
EDGE = {"edge": "true", "edgeStreams": "fixed", **HARQ}
TASKS = {**EDGE, "taskRate": "1", "taskTarget": "alternate"}


@dataclass(frozen=True)
class Variant:
    name: str
    group: str
    program: str = "f2-spike"
    args: dict[str, str] = field(default_factory=dict)
    lockstep: bool = False
    tick_us: int = 0  # > 0: Python asks for a pause every tick_us, with nothing to do

    @property
    def return_mode(self) -> str:
        return self.args.get("returnMode", "internal")


VARIANTS = [
    # Does the spike change scenario A? KPMs only, no Python side.
    Variant("scenario-a", "kpm", program="deltasim-scenario-a"),
    Variant("edge-off", "kpm"),
    Variant("hosts-idle", "kpm", args=EDGE),
    Variant("hosts-idle-auto", "kpm", args={**EDGE, "edgeStreams": "auto"}),
    # The same tasks with the result scheduled by ns-3 alone, then with pauses.
    Variant("tasks-internal", "timing", args=TASKS),
    Variant("tasks-grid", "timing", args=TASKS, lockstep=True),
    Variant("tasks-event", "timing", args={**TASKS, "returnMode": "event"}, lockstep=True),
    Variant("tasks-wake", "timing", args={**TASKS, "returnMode": "wake"}, lockstep=True),
    # The cost of a pause, from wall time: no tasks, then a pause every 100 us.
    Variant("idle-ref", "timing", args=EDGE),
    Variant("idle-tick", "timing", args=EDGE, lockstep=True, tick_us=100),
    # Two hosts at the same instant: every arrival sends one task to each.
    Variant(
        "both-event",
        "hosts",
        args={**TASKS, "taskTarget": "both", "returnMode": "event"},
        lockstep=True,
    ),
    # One persistent TCP connection per (UE, host) against one per task.
    Variant("persistent-r1", "conn", args=TASKS),
    Variant("pertask-r1", "conn", args={**TASKS, "connMode": "per_task"}),
    Variant("persistent-r3", "conn", args={**TASKS, "taskRate": "3"}),
    Variant("pertask-r3", "conn", args={**TASKS, "taskRate": "3", "connMode": "per_task"}),
    # Control for the uplink counters: ns-O-RAN's own attribute sends all
    # uplink over LTE, so the bytes must move from NR to LTE.
    Variant("lte-uplink", "path", args={**TASKS, "ns3::McUePdcp::LteUplink": "true"}),
    # The problem above, kept so that it can be seen again: seed 2 stops at 0.505 s.
    Variant("harq-20", "harq", args={**TASKS, "ns3::MmWavePhyMacCommon::NumHarqProcess": "20"}),
]


# -- running -------------------------------------------------------------------


def executable(ns3: Path, program: str) -> Path:
    found = sorted((ns3 / "build" / "scratch").glob(f"ns3*-{program}-*"))
    if not found:
        sys.exit(f"{program} is not built in {ns3}; see studies/f2-spike/README.md")
    return found[0]


Row = dict[str, object]


def answer_pauses(
    proc: subprocess.Popen[bytes], run_dir: Path, mode: str, tick_ns: int
) -> list[Row]:
    """Lockstep with the program: one answer per pause, until ns-3 exits."""
    import posix_ipc

    folder = run_dir.name
    metrics = posix_ipc.Semaphore(f"/sem_metrics_{folder}")
    control = posix_ipc.Semaphore(f"/sem_control_{folder}")
    due: dict[int, list[str]] = defaultdict(list)  # wake mode: t_ns -> task ids
    log: list[Row] = []
    ticking = False
    try:
        while True:
            try:
                metrics.acquire(timeout=0.5)
            except posix_ipc.BusyError:
                if proc.poll() is not None:
                    break
                continue
            start = time.perf_counter()
            lines = (run_dir / "spike_events.csv").read_text().splitlines()
            _, seq, t_ns, reason = lines[0].split(",")
            now = int(t_ns)
            requests = []
            for line in lines[1:]:
                kind, task_id, host, t_upload_end = line.split(",")
                assert kind == "upload_end", line
                t_return = int(t_upload_end) + T_EXEC_NS[host]
                if mode == "event":
                    requests.append(f"return,{task_id},{t_return}")
                else:  # wake: pause again when the execution ends
                    if t_return not in due:
                        requests.append(f"wake,{t_return}")
                    due[t_return].append(task_id)
            if reason == "wake":
                requests += [f"send,{task_id}" for task_id in due.pop(now, [])]
            if tick_ns and (reason == "wake" or not ticking):
                requests.append(f"wake,{now + tick_ns}")
                ticking = True
            (run_dir / "spike_requests.csv").write_text("".join(f"{r}\n" for r in requests))
            log.append(
                {
                    "seq": int(seq),
                    "reason": reason,
                    "python_us": round((time.perf_counter() - start) * 1e6),
                }
            )
            control.release()
    finally:
        for sem in (metrics, control):
            with contextlib.suppress(posix_ipc.ExistentialError):  # already gone
                sem.unlink()
            sem.close()
    return log


def run_one(ns3: Path, variant: Variant, seed: int, runs: Path = RUNS) -> str:
    run_dir = runs / f"{variant.name}-s{seed}"
    done = run_dir / "run.json"
    if done.exists() and json.loads(done.read_text())["returncode"] == 0:
        return f"{run_dir.name}: done before"
    run_dir.mkdir(parents=True, exist_ok=True)
    for stale in run_dir.iterdir():
        stale.unlink()
    args = {"simTime": str(SIM_TIME_S), "RngRun": str(seed), **variant.args}
    if variant.lockstep:
        args["spikeLockstep"] = "true"
    command = [str(executable(ns3, variant.program))] + [f"--{k}={v}" for k, v in args.items()]
    env = {**os.environ, "LD_LIBRARY_PATH": str(ns3 / "build" / "lib")}
    pauses: list[Row] = []
    with (run_dir / "stdout").open("wb") as out, (run_dir / "stderr").open("wb") as err:
        if variant.lockstep:
            import posix_ipc

            for name in ("metrics", "control"):
                posix_ipc.Semaphore(
                    f"/sem_{name}_{run_dir.name}", posix_ipc.O_CREAT, initial_value=0
                ).close()
        start = time.perf_counter()
        proc = subprocess.Popen(command, cwd=run_dir, env=env, stdout=out, stderr=err)
        if variant.lockstep:
            pauses = answer_pauses(proc, run_dir, variant.return_mode, variant.tick_us * 1000)
        proc.wait()
        wall = time.perf_counter() - start
    if pauses:
        with (run_dir / "python_pauses.csv").open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["seq", "reason", "python_us"])
            writer.writeheader()
            writer.writerows(pauses)
    marker = "spike: next automatic stream index "
    streams = [
        int(line.removeprefix(marker))
        for line in (run_dir / "stderr").read_text().splitlines()
        if line.startswith(marker)
    ]
    info = {
        "variant": variant.name,
        "group": variant.group,
        "seed": seed,
        "command": command[1:],
        "returncode": proc.returncode,
        "wall_s": round(wall, 3),
        "auto_streams": streams[0] if streams else None,
    }
    done.write_text(json.dumps(info, indent=2) + "\n")
    return f"{run_dir.name}: exit {proc.returncode}, {wall:.1f} s"


def ns3_tree(args: argparse.Namespace) -> Path:
    ns3 = Path(args.ns3 or os.environ.get("DELTASIM_NS3_PATH", "")).resolve()
    if not (ns3 / "ns3").exists():
        sys.exit("give the ns-O-RAN tree with --ns3 or $DELTASIM_NS3_PATH")
    return ns3


REPEATED = ("tasks-internal", "tasks-grid", "tasks-event")


def cmd_repeat(args: argparse.Namespace) -> None:
    """Run REPEATED again on one seed, one at a time and alternating, to see
    how much the wall time of the same run varies on this machine."""
    ns3 = ns3_tree(args)
    variants = {v.name: v for v in VARIANTS}
    for r in range(1, args.rounds + 1):
        for name in REPEATED:
            print(run_one(ns3, variants[name], args.seed, RUNS / f"repeat-{r}"), flush=True)
    lines = ["variant,seed,round,wall_s"]
    for name in REPEATED:
        rounds = [("main", RUNS)] + [
            (str(r), RUNS / f"repeat-{r}") for r in range(1, args.rounds + 1)
        ]
        for label, folder in rounds:
            info = folder / f"{name}-s{args.seed}" / "run.json"
            if info.exists():
                lines.append(f"{name},{args.seed},{label},{json.loads(info.read_text())['wall_s']}")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "repeats.csv").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def cmd_run(args: argparse.Namespace) -> None:
    ns3 = ns3_tree(args)
    chosen = [v for v in VARIANTS if not args.only or v.group in args.only or v.name in args.only]
    jobs = [(v, s) for v in chosen for s in args.seeds]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, ns3, v, s) for v, s in jobs]
        for future in as_completed(futures):
            print(future.result(), flush=True)


# -- report --------------------------------------------------------------------


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def task_times_sha(rows: list[dict[str, str]]) -> str:
    """Hash of spike_tasks.csv without its return_mode column, so modes compare."""
    kept = [{k: v for k, v in r.items() if k != "return_mode"} for r in rows]
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()


def kpm_sha(run_dir: Path) -> str:
    from deltasim.kpm import kpm_digest

    digests = kpm_digest(run_dir)
    return hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()


def pct(values: Sequence[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def ms(ns: float) -> float:
    return ns / 1e6


def ul_bytes(run_dir: Path) -> dict[str, int]:
    """Uplink transport-block bytes per radio, from the UE PHYs (spike_ul.csv)."""
    total: dict[str, int] = defaultdict(int)
    for r in read_csv(run_dir / "spike_ul.csv"):
        total[r["radio"]] += int(r["bytes"])
    return total


def table(*columns: str) -> list[str]:
    return ["| " + " | ".join(columns) + " |", "|" + " --- |" * len(columns)]


def row(*cells: object) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def cmd_report(args: argparse.Namespace) -> None:
    runs = {}
    for info_file in sorted(RUNS.glob("*-s*/run.json")):
        info = json.loads(info_file.read_text())
        info["dir"] = info_file.parent
        runs[(info["variant"], info["seed"])] = info
    by_seed = sorted(runs.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    failed = [k for k, v in runs.items() if v["returncode"] != 0]
    lines = ["# F2 spike: results", ""]
    lines += [f"Runs: {len(runs)}; failed: {len(failed)}. Simulated time {SIM_TIME_S} s.", ""]
    if failed:
        lines += table("Variant", "Seed", "Exit code", "Message")
        for key in sorted(failed, key=lambda k: (k[1], k[0])):
            info = runs[key]
            err = (info["dir"] / "stderr").read_text().splitlines()
            fallback = err[-1] if err else "(no message)"
            message = next((e for e in err if "NS_ASSERT" in e or "NS_FATAL" in e), fallback)
            message = re.sub(r"file=\S*?/src/", "file=src/", message)  # path inside ns-3
            lines.append(row(key[0], key[1], info["returncode"], f"`{message}`"))
        lines.append("")

    # 1. KPMs
    lines += ["## 1. KPMs", ""]
    lines += table(
        "Variant", "Seed", "Automatic RNG streams", "KPM SHA-256 (first 12)", "Same KPMs as"
    )
    kpm = {k: kpm_sha(v["dir"]) for k, v in by_seed if v["returncode"] == 0}
    for (name, seed), digest in kpm.items():
        same = sorted(n for (n, s), d in kpm.items() if s == seed and d == digest and n != name)
        streams = runs[(name, seed)].get("auto_streams")
        lines.append(row(name, seed, streams or "-", f"`{digest[:12]}`", ", ".join(same) or "-"))
    lines.append("")

    # 2. tasks and exactness
    lines += ["## 2. Tasks and the instant each result leaves", ""]
    lines += table(
        "Variant",
        "Seed",
        "Tasks",
        "Done",
        "Result left at its due instant",
        "Due = upload end + t_exec",
        "Task times SHA-256 (first 12)",
    )
    task_rows: dict[tuple[str, int], list[dict[str, str]]] = {}
    for key, info in by_seed:
        path = info["dir"] / "spike_tasks.csv"
        if info["returncode"] != 0 or not path.exists():
            continue
        rows = read_csv(path)
        task_rows[key] = rows
        returned = [r for r in rows if r["t_return_sent_ns"] != "-1"]
        exact = sum(r["t_return_sent_ns"] == r["t_return_due_ns"] for r in returned)
        rule = sum(
            int(r["t_return_due_ns"]) == int(r["t_upload_end_ns"]) + T_EXEC_NS[r["host"]]
            for r in returned
        )
        done = sum(r["t_done_ns"] != "-1" for r in rows)
        lines.append(
            row(
                key[0],
                key[1],
                len(rows),
                done,
                f"{exact} of {len(returned)}",
                f"{rule} of {len(returned)}",
                f"`{task_times_sha(rows)[:12]}`",
            )
        )
    lines.append("")

    # 2b. two hosts at once: each arrival of both-event sends a task to each host
    lines += ["### Two hosts at once (both-event)", ""]
    lines += table(
        "Seed", "Arrivals (two tasks each)", "Uploads overlapping in time", "Both results back"
    )
    for (name, seed), rows in sorted(task_rows.items()):
        if name != "both-event":
            continue
        by_arrival: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        for r in rows:
            by_arrival[(r["imsi"], r["t_arrival_ns"])].append(r)
        pairs2 = [v for v in by_arrival.values() if len(v) == 2]
        overlap = sum(
            int(a["t_first_byte_ns"]) < int(b["t_upload_end_ns"])
            and int(b["t_first_byte_ns"]) < int(a["t_upload_end_ns"])
            for a, b in pairs2
            if a["t_upload_end_ns"] != "-1" and b["t_upload_end_ns"] != "-1"
        )
        both = sum(a["t_done_ns"] != "-1" and b["t_done_ns"] != "-1" for a, b in pairs2)
        lines.append(row(seed, len(pairs2), overlap, both))
    lines.append("")

    # 3. latency by host and connection mode
    lines += ["## 3. Latency per task (ms), from its arrival at the UE", ""]
    lines += table(
        "Variant",
        "Host",
        "Tasks done",
        "First byte sent, mean",
        "p95",
        "Upload end, mean",
        "p50",
        "p95",
        "Result at the UE, mean",
        "p95",
    )
    latency: dict[str, dict[str, list[tuple[float, float, float]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for (name, _), rows in task_rows.items():
        for r in rows:
            if r["t_done_ns"] == "-1":
                continue
            start = int(r["t_arrival_ns"])
            first = ms(int(r["t_first_byte_ns"]) - start)
            upload = ms(int(r["t_upload_end_ns"]) - start)
            total = ms(int(r["t_done_ns"]) - start)
            latency[name][r["host"]].append((first, upload, total))
    for name in [v.name for v in VARIANTS]:
        for host, pairs in sorted(latency.get(name, {}).items()):
            wait = [p[0] for p in pairs]
            up = [p[1] for p in pairs]
            tot = [p[2] for p in pairs]
            lines.append(
                row(
                    name,
                    host,
                    len(pairs),
                    f"{statistics.mean(wait):.1f}",
                    f"{pct(wait, 0.95):.1f}",
                    f"{statistics.mean(up):.1f}",
                    f"{pct(up, 0.5):.1f}",
                    f"{pct(up, 0.95):.1f}",
                    f"{statistics.mean(tot):.1f}",
                    f"{pct(tot, 0.95):.1f}",
                )
            )
    lines.append("")

    # 4. uplink path
    lines += ["## 4. Uplink path: transport-block bytes per radio, and RAT switches", ""]
    lines += table(
        "Variant",
        "Seed",
        "Task bytes uploaded",
        "UL bytes on NR",
        "UL bytes on LTE",
        "NR share",
        "Switches to LTE",
        "Switches to NR",
    )
    for (name, seed), rows in sorted(task_rows.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        run_dir = runs[(name, seed)]["dir"]
        radio = ul_bytes(run_dir)
        nr, lte = radio["nr"], radio["lte"]
        sent = sum(TASK_IN_BYTES + 16 for r in rows if r["t_upload_end_ns"] != "-1")
        switches = read_csv(run_dir / "spike_switch.csv")
        to_lte = sum(s["to"] == "lte" for s in switches)
        to_nr = sum(s["to"] == "nr" for s in switches)
        share = f"{nr / (nr + lte):.3f}" if nr + lte else "-"
        lines.append(row(name, seed, sent, nr, lte, share, to_lte, to_nr))
    lines.append("")

    # 5. pauses and wall time
    lines += ["## 5. Pauses and wall time", ""]
    lines += table(
        "Variant",
        "Seed",
        "Wall (s)",
        "Grid pauses",
        "Event pauses",
        "Wake pauses",
        "Events per event pause",
        "ns-3 blocked per pause, mean (us)",
        "p95 (us)",
        "Python per pause, mean (us)",
    )
    for (name, seed), info in by_seed:
        pauses_file = info["dir"] / "spike_pauses.csv"
        if not pauses_file.exists():
            lines.append(row(name, seed, info["wall_s"], *["-"] * 7))
            continue
        pauses = read_csv(pauses_file)
        count: dict[str, int] = defaultdict(int)
        for p in pauses:
            count[p["reason"]] += 1
        events = [int(p["events"]) for p in pauses if p["reason"] == "event"]
        blocked = [int(p["blocked_us"]) for p in pauses]
        python = [int(p["python_us"]) for p in read_csv(info["dir"] / "python_pauses.csv")]
        lines.append(
            row(
                name,
                seed,
                info["wall_s"],
                count["grid"],
                count["event"],
                count["wake"],
                f"{statistics.mean(events):.2f}" if events else "-",
                f"{statistics.mean(blocked):.0f}",
                f"{pct(blocked, 0.95):.0f}",
                f"{statistics.mean(python):.0f}",
            )
        )
    lines.append("")

    # 6. cost per pause from wall time (the timing group runs one at a time)
    lines += ["## 6. Cost per pause, from wall time (runs one at a time)", ""]
    lines += table(
        "Variant",
        "Against",
        "Seed",
        "Pauses",
        "Extra wall time (s)",
        "Per pause (us)",
        "ns-3 blocked, total (s)",
    )
    compared = [
        ("idle-tick", "idle-ref"),
        ("tasks-grid", "tasks-internal"),
        ("tasks-event", "tasks-internal"),
        ("tasks-wake", "tasks-internal"),
    ]
    for name, ref in compared:
        for seed in SEEDS:
            a, b = runs.get((name, seed)), runs.get((ref, seed))
            if not a or not b or a["returncode"] or b["returncode"]:
                continue
            pauses = read_csv(a["dir"] / "spike_pauses.csv")
            extra = a["wall_s"] - b["wall_s"]
            blocked_s = sum(int(p["blocked_us"]) for p in pauses) / 1e6
            lines.append(
                row(
                    name,
                    ref,
                    seed,
                    len(pauses),
                    f"{extra:.1f}",
                    f"{extra / len(pauses) * 1e6:.0f}",
                    f"{blocked_s:.2f}",
                )
            )
    lines.append("")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "report.md").write_text("\n".join(lines))
    print("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the variants")
    run.add_argument("--ns3", help="ns-O-RAN tree (default: $DELTASIM_NS3_PATH)")
    run.add_argument("--jobs", type=int, default=1, help="runs at a time (one per core at most)")
    run.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    run.add_argument(
        "--only", nargs="*", help="variant names or groups: kpm, timing, hosts, conn, path, harq"
    )
    run.set_defaults(func=cmd_run)
    repeat = sub.add_parser("repeat", help="run the timing variants again on one seed")
    repeat.add_argument("--ns3", help="ns-O-RAN tree (default: $DELTASIM_NS3_PATH)")
    repeat.add_argument("--seed", type=int, default=1)
    repeat.add_argument("--rounds", type=int, default=3)
    repeat.set_defaults(func=cmd_repeat)
    report = sub.add_parser("report", help="write results/report.md from the runs")
    report.set_defaults(func=cmd_report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
