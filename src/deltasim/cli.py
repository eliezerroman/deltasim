# SPDX-License-Identifier: GPL-2.0-or-later
"""The ``deltasim`` command.

deltasim validate configs/experiments/f0-noop.yaml
deltasim validate configs/profiles/jetson-nano-tensorrt.yaml
deltasim run configs/experiments/f0-noop.yaml --set 'seeds=[1]'
deltasim run <experiment with an llm section> --llm-cache record
deltasim sweep configs/sweeps/cell-radius.yaml --jobs 4
deltasim collect runs/sweeps/cell-radius
deltasim plugins
deltasim config-schema > experiment.schema.json
deltasim digest runs/f0-noop/<run>/seed-0001
deltasim kpm-columns runs/f0-noop/<run>/seed-0001
deltasim doctor --ns3-path ~/ns-3-mmwave-oran
deltasim docs outputs > docs/reference/outputs.md
deltasim docs sweeps > docs/reference/sweeps.md
deltasim data fetch models/Qwen3-1.7B-Q4_K_M.gguf
deltasim data fetch --experiment <experiment with an llm section>
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path
from types import FrameType

from deltasim.config import ConfigError, load_experiment
from deltasim.config.edge import DEVICE, ResolvedEdge
from deltasim.config.llm import ResolvedLlm
from deltasim.config.schema import PROFILE, Experiment, ResolvedAgent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deltasim", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_ in (
        ("validate", "check a config without running"),
        ("run", "run an experiment"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("config", type=Path)
        p.add_argument(
            "--set",
            dest="overrides",
            action="append",
            default=[],
            metavar="KEY=VALUE",
            help="override a field, e.g. 'seeds=[1,2]' (quote brackets in the shell)",
        )
        p.add_argument("--configs-dir", type=Path, default=None)
        if name == "run":
            p.add_argument(
                "--ns3-path",
                type=Path,
                default=None,
                help="built ns-O-RAN tree (default: $DELTASIM_NS3_PATH)",
            )
            p.add_argument("--output-root", type=Path, default=None)
            p.add_argument(
                "--llm-cache",
                choices=["record", "replay"],
                default=None,
                help="for an experiment with an llm section: replay (the default) only reads "
                "the response cache; record asks the LLM servers for what it lacks",
            )

    p = sub.add_parser(
        "sweep",
        help="run every point of a sweep file on every seed, several at a time",
        description="Run what is left of a sweep (docs/reference/sweeps.md): every run is "
        "checked first, runs go in parallel, and the same command resumes after a crash.",
    )
    p.add_argument("sweep_file", type=Path, help="a file of configs/sweeps/")
    p.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="runs at the same time (default: the CPUs this process may use)",
    )
    p.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="a change for every run, after the file's; not a factor",
    )
    p.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="where the sweep's folder goes (default: the file's output.root, runs/sweeps)",
    )
    p.add_argument("--configs-dir", type=Path, default=None)
    p.add_argument(
        "--ns3-path",
        type=Path,
        default=None,
        help="built ns-O-RAN tree (default: $DELTASIM_NS3_PATH)",
    )
    p.add_argument(
        "--llm-cache",
        choices=["record", "replay"],
        default=None,
        help="for the runs with an llm section, as in deltasim run",
    )
    p.add_argument("--dry-run", action="store_true", help="list the runs left to run and stop")
    p = sub.add_parser("collect", help="join the summaries of a sweep into one table")
    p.add_argument("sweep_dir", type=Path, help="the sweep's folder, e.g. runs/sweeps/<name>")
    p.add_argument(
        "--out", type=Path, default=None, help="the table (default: <sweep_dir>/results.csv)"
    )
    sub.add_parser("plugins", help="list registered agents and degradations")
    sub.add_parser("config-schema", help="print the JSON Schema of experiment files")
    p = sub.add_parser("digest", help="print the SHA-256 of every KPM file in a directory")
    p.add_argument("directory", type=Path, help="a seed directory, or the one with the files")
    p.add_argument("--normalize-time", action="store_true")
    p = sub.add_parser(
        "kpm-columns",
        help="list every KPM column of a run: its values and what DeltaSim reads from it",
    )
    p.add_argument("directory", type=Path, help="a seed directory, or the one with the files")
    p = sub.add_parser(
        "doctor", help="check this machine and the ns-3 tree, and say how to fix them"
    )
    p.add_argument(
        "--ns3-path",
        type=Path,
        default=None,
        help="ns-O-RAN tree to check (default: $DELTASIM_NS3_PATH)",
    )
    p = sub.add_parser("data", help="download the large files of data/registry.toml")
    data_sub = p.add_subparsers(dest="data_command", required=True)
    p = data_sub.add_parser(
        "fetch",
        help="download entries of the registry and check their SHA-256",
        description="Download entries of data/registry.toml into data/ and check their size "
        "and SHA-256. An interrupted download resumes. Run without arguments to list the "
        "entries.",
    )
    p.add_argument("keys", nargs="*", metavar="KEY", help="an entry, e.g. models/x.gguf")
    p.add_argument(
        "--experiment",
        type=Path,
        default=None,
        help="also every file the experiment's llm section uses",
    )
    p.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="the folder with registry.toml (default: data)",
    )
    p = sub.add_parser("docs", help="print a reference page generated from the code")
    p.add_argument(
        "page",
        choices=["outputs", "sweeps"],
        help="outputs: the output files and their columns (docs/reference/outputs.md); "
        "sweeps: the sweep file, folders and table (docs/reference/sweeps.md)",
    )

    args = parser.parse_args(argv)

    if args.command in ("validate", "run"):
        from deltasim.edge.loader import edge_file_kind

        if edge_file_kind(args.config):
            return _validate_edge_file(args)
        try:
            resolved = load_experiment(args.config, args.overrides, args.configs_dir)
        except ConfigError as exc:
            print(f"configuration error in {exc}", file=sys.stderr)
            return 2
        if args.command == "validate":
            # ns-3 stops at simTime, so the last period is never delivered.
            steps = resolved.sim_time_ms // resolved.control_period_ms - 1
            print(f"{args.config}: ok ({len(resolved.seeds)} seed(s), {steps} control steps each)")
            period = resolved.control_period_ms
            if any(a.period_ms != period or a.decision_ms or a.runs_on for a in resolved.agents):
                print("agents, when they decide:")
                for a in resolved.agents:
                    print(f"  {a.name}: every {a.period_ms} ms, {_decision_time(a)}")
            from deltasim.agents import registry as agent_registry

            for a in resolved.agents:
                if agent_registry.get(a.kind).decision_mode == "per_task":
                    print(f"agent {a.name}: decides where each task runs, at its arrival")
                if a.prompt is not None:
                    print(
                        f"agent {a.name}: asks {a.params['model']} with prompt {a.prompt.name} "
                        f"(SHA-256 {a.prompt.sha256[:12]}...)"
                    )
                for shadow in a.shadows:
                    on = (
                        "on the true observation when the decision takes effect"
                        if shadow.use == "observation"
                        else "on the agent's observation"
                    )
                    print(f"  shadow {shadow.name}: asks {shadow.model} {on}, never acts")
            if resolved.degradations:
                from deltasim.degradations import chain_order

                print("degradations, in the order they act:")
                for name, stage in chain_order(resolved.degradations):
                    print(f"  {name} ({stage})")
            if resolved.edge is not None:
                _print_edge(resolved.edge)
            if resolved.llm is not None:
                _print_llm(resolved.llm)
            return 0
        from deltasim.llm import LlmError
        from deltasim.runner import missing_ns3, run_experiment

        if args.llm_cache is not None and resolved.llm is None:
            print(
                f"--llm-cache {args.llm_cache}: {args.config} has no llm section, so it asks "
                "no LLM; leave the option out",
                file=sys.stderr,
            )
            return 2
        problem = missing_ns3(resolved, args.ns3_path)
        if problem:  # before anything is written
            print(problem, file=sys.stderr)
            return 2
        try:
            run_dir = run_experiment(
                resolved, args.ns3_path, args.output_root, args.llm_cache or "replay"
            )
        except LlmError as exc:  # raised before the run directory is made
            print(exc, file=sys.stderr)
            return 2
        manifest = json.loads((run_dir / "manifest.json").read_text())
        print(f"{run_dir}: {manifest['status']}")
        return 0 if manifest["status"] == "ok" else 1

    if args.command == "sweep":
        return _sweep(args)
    if args.command == "collect":
        from deltasim.sweep.collect import collect
        from deltasim.sweep.spec import SweepError

        try:
            out, counts = collect(args.sweep_dir, args.out)
        except SweepError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"{counts}; wrote {out}")
        return 0 if counts.ok == counts.runs else 1

    if args.command == "plugins":
        from deltasim.agents import registry as agents
        from deltasim.degradations import registry as degradations

        print("agents:      ", ", ".join(agents.names()) or "-")
        print("degradations:", ", ".join(degradations.names()) or "-")
        return 0

    if args.command == "config-schema":
        print(json.dumps(Experiment.model_json_schema(), indent=2))
        return 0

    if args.command in ("digest", "kpm-columns"):
        from deltasim.kpm import find_kpm_dir, kpm_digest
        from deltasim.kpm_columns import columns_markdown, describe

        try:
            directory = find_kpm_dir(args.directory)
        except (OSError, ValueError) as exc:
            print(exc, file=sys.stderr)
            return 2
        if args.command == "kpm-columns":
            print(columns_markdown(describe(directory)), end="")
            return 0
        for name, digest in kpm_digest(directory, normalize_time=args.normalize_time).items():
            print(f"{digest}  {name}")
        return 0
    if args.command == "data":
        return _fetch(args.keys, args.experiment, args.data_dir)
    if args.command == "docs":
        if args.page == "sweeps":
            from deltasim.sweep.reference import sweeps_markdown

            print(sweeps_markdown(), end="")
            return 0
        from deltasim.outputs.reference import outputs_markdown

        print(outputs_markdown(), end="")
        return 0
    if args.command == "doctor":
        from deltasim.doctor import FAIL, report, run_checks
        from deltasim.outputs.manifest import find_repo_root
        from deltasim.runner import ns3_tree_path

        checks = run_checks(ns3_tree_path(args.ns3_path), find_repo_root())
        print(report(checks))
        return 1 if any(c.status == FAIL for c in checks) else 0
    return 1  # unreachable: argparse enforces the sub-commands


class _Stopped(Exception):
    """SIGINT or SIGTERM while no run is going (deltasim sweep handles its own)."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _stop(signum: int, frame: FrameType | None) -> None:
    raise _Stopped(signum)


def _sweep(args: argparse.Namespace) -> int:
    """``deltasim sweep``. In the container it is process 1, which ignores a signal it does
    not handle: while it checks the runs, SIGINT and SIGTERM end it."""
    handlers = {sig: signal.signal(sig, _stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        return _checked_sweep(args)
    except _Stopped as exc:
        print(f"Stopped by {signal.Signals(exc.signum).name}.", file=sys.stderr)
        return 128 + exc.signum
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def _checked_sweep(args: argparse.Namespace) -> int:
    from deltasim.runner import missing_ns3
    from deltasim.sweep.execute import default_jobs, run_sweep
    from deltasim.sweep.spec import (
        PlannedRun,
        SweepError,
        count,
        expand,
        plan,
        read_sweep,
        sweep_record,
    )

    if args.jobs is not None and args.jobs < 1:
        print("--jobs must be 1 or more", file=sys.stderr)
        return 2
    try:
        sweep = read_sweep(args.sweep_file)
        runs = expand(sweep, args.overrides)
        print(f"Checking {count(len(runs))} of {args.sweep_file}...", flush=True)
        planned = plan(runs, args.configs_dir)
    except (ConfigError, SweepError) as exc:
        print(exc, file=sys.stderr)
        return 2
    problem = next(filter(None, (missing_ns3(p.resolved, args.ns3_path) for p in planned)), None)
    if problem and not args.dry_run:  # before anything is written
        print(problem, file=sys.stderr)
        return 2
    if args.llm_cache is not None and not any(p.resolved.llm for p in planned):
        print(
            f"--llm-cache {args.llm_cache}: no run of {args.sweep_file} has an llm section, so "
            "none asks an LLM; leave the option out",
            file=sys.stderr,
        )
        return 2

    def options(p: PlannedRun) -> list[str]:
        extra = []
        if args.configs_dir is not None:
            extra += ["--configs-dir", str(args.configs_dir)]
        if args.ns3_path is not None:
            extra += ["--ns3-path", str(args.ns3_path)]
        if args.llm_cache is not None and p.resolved.llm is not None:
            extra += ["--llm-cache", args.llm_cache]
        return extra

    sweep_dir = (args.output_root or sweep.output.root) / sweep.name
    return run_sweep(
        planned,
        sweep_dir,
        sweep_record(sweep, args.sweep_file, args.overrides, planned),
        jobs=args.jobs or default_jobs(),
        options=options,
        dry_run=args.dry_run,
        say=lambda line: print(line, flush=True),
    )


def _fetch(keys: list[str], experiment: Path | None, data_dir: Path) -> int:
    """``deltasim data fetch``: the named entries, and those the experiment uses."""
    from deltasim.data import DataError, fetch, human_size, load_registry

    try:
        registry = load_registry(data_dir)
    except DataError as exc:
        print(exc, file=sys.stderr)
        return 2
    wanted = list(keys)
    if experiment is not None:
        try:
            resolved = load_experiment(experiment)
        except ConfigError as exc:
            print(f"configuration error in {exc}", file=sys.stderr)
            return 2
        if resolved.llm is None:
            print(f"{experiment} has no llm section, so it needs no model", file=sys.stderr)
            return 2
        wanted += [m.file for m in resolved.llm.models]
        cache = resolved.llm.cache
        if cache.is_relative_to(data_dir) and cache.relative_to(data_dir).as_posix() in registry:
            wanted.append(cache.relative_to(data_dir).as_posix())  # a published cache
    if not wanted:
        print("name the entries to fetch, or --experiment; the registry has:", file=sys.stderr)
        for key, entry in registry.items():
            size = human_size(entry.size) if entry.size else "size unknown"
            here = "here" if (data_dir / key).exists() else "not here"
            print(f"  {key}  ({size}, {here}): {entry.description}", file=sys.stderr)
        return 2
    unknown = [k for k in wanted if k not in registry]
    if unknown:
        print(
            f"not in {data_dir / 'registry.toml'}: {', '.join(unknown)}; run without "
            "arguments to list the entries",
            file=sys.stderr,
        )
        return 2
    try:
        for key in dict.fromkeys(wanted):
            fetch(data_dir, key, registry[key])
    except DataError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _decision_time(agent: ResolvedAgent) -> str:
    """How long the agent takes to decide, for validate."""
    if agent.decision_ms != PROFILE:
        return f"taking {agent.decision_ms:g} ms"
    where = {None: "on no node (no queue)", DEVICE: "on the UE of each task"}.get(
        agent.runs_on, f"on host {agent.runs_on}, queued with its tasks"
    )
    return f"taking the time of its LLM calls on profile {agent.llm_profile}, {where}"


def _print_llm(llm: ResolvedLlm) -> None:
    from deltasim.edge.inference import model_bytes, rates
    from deltasim.edge.loader import EXAMPLE_CALL
    from deltasim.edge.profiles import fingerprint
    from deltasim.edge.resolved import llm_profile_from_dump
    from deltasim.llm.service import describe_cache

    print("llm models:")
    for m in llm.models:
        print(f"  {m.name}: {m.file} (SHA-256 {m.sha256[:12]}...) at {m.url}")
    print(f"llm cache: {describe_cache(llm)}")
    if llm.profiles:
        print("llm profiles:")
    for name, resolved in llm.profiles.items():
        profile = llm_profile_from_dump(resolved.profile)
        t0_s, prefill, decode = rates(profile, model_bytes(profile, resolved.weights_bytes))
        n_in, n_out = EXAMPLE_CALL
        call_s = t0_s + n_in / prefill + n_out / decode
        print(
            f"  {name}: {profile.mode}, {profile.model.file} on {profile.device}, "
            f"{call_s:.3g} s for {n_in} tokens in and {n_out} out "
            f"(fingerprint {fingerprint(profile)[:12]})"
        )


def _print_edge(edge: ResolvedEdge) -> None:
    from deltasim.edge.resolved import edge_fingerprints

    print(f"edge: tasks from {edge.start_ms} ms; every UE is {edge.ue_profile}")
    if edge.initial_target != "device":
        print(f"  until an action places them, tasks run on {edge.initial_target}")
    for host in edge.hosts:
        print(
            f"  host {host.name}: {host.profile}, link {host.rate_bps / 1e6:g} Mb/s, "
            f"{host.delay_ns / 1e6:g} ms"
        )
    for t in edge.tasks:
        arrival = t.arrival.model_dump(exclude={"kind"})
        rate = ", ".join(f"{k} {v:g}" for k, v in arrival.items())
        print(f"  tasks {t.task_class}: {t.arrival.kind} ({rate}) at UEs {_ranges(t.ues)}")
    print("  files used (fingerprints):")
    for name, digest in edge_fingerprints(edge).items():
        print(f"    {name}: {digest[:12]}")


def _ranges(ues: list[int]) -> str:
    """1, 2, 3, 5 -> '1-3, 5'."""
    parts: list[str] = []
    for u in sorted(ues):
        if parts and parts[-1].split("-")[-1] == str(u - 1):
            parts[-1] = f"{parts[-1].split('-')[0]}-{u}"
        else:
            parts.append(str(u))
    return ", ".join(parts)


def _validate_edge_file(args: argparse.Namespace) -> int:
    """``deltasim validate`` on a profile or a task class."""
    from deltasim.edge.loader import check_edge_file
    from deltasim.outputs.manifest import find_repo_root

    if args.command == "run":
        print(f"{args.config} is not an experiment; deltasim run takes one", file=sys.stderr)
        return 2
    if args.overrides:
        print("--set works on experiment files only", file=sys.stderr)
        return 2
    repo = find_repo_root(args.config.resolve().parent)
    bib = repo / "docs" / "references.bib" if repo else None
    if bib is not None and not bib.is_file():
        bib = None
    try:
        check = check_edge_file(args.config, args.configs_dir, bib, root=repo)
    except ConfigError as exc:
        print(f"configuration error in {exc}", file=sys.stderr)
        return 2
    print(f"{args.config}: ok ({check.summary})")
    if bib is None:
        print("  DOIs not checked: there is no docs/references.bib above this file")
    if repo is None:
        print("  study values not checked: this file is not inside the repository")
    for warning in check.warnings:
        print(f"warning in {args.config}: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
