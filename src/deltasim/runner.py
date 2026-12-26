# SPDX-License-Identifier: GPL-2.0-or-later
"""Runs an experiment: one episode per seed, then the manifest."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from deltasim.agents import Agent, AsksLlm, TaskAgent, registry
from deltasim.backends.base import Backend
from deltasim.backends.ns3.edge_protocol import PauseHandler
from deltasim.backends.ns3.tree import tree_info
from deltasim.config.edge import DEVICE
from deltasim.config.schema import ResolvedAgent, ResolvedExperiment
from deltasim.decisions import DecisionCost, Decisions, instance_seed, write_decisions
from deltasim.degradations import ActionDegradation, Degradation, ObservationDegradation
from deltasim.degradations import registry as degradation_registry
from deltasim.env import EdgeAgenticEnv, EdgeModel
from deltasim.kpm import kpm_digest
from deltasim.llm.errors import LlmError
from deltasim.outcome import has_outcome, write_outcome
from deltasim.outputs.actions import write_actions
from deltasim.outputs.manifest import (
    build_manifest,
    canonical_config,
    config_sha256,
    find_repo_root,
    utc_now,
    write_json,
)
from deltasim.outputs.observations import ObservationLog
from deltasim.outputs.schema import (
    ACTIONS,
    DECISIONS,
    EDGE_SUMMARY_COLUMNS,
    LLM_CALLS,
    OBSERVATIONS,
    OUTCOME,
    SHADOWS,
    STEPS,
    SUMMARY,
)
from deltasim.shadows import NO_SHADOWS, Shadows, write_shadows
from deltasim.timing import ScheduledAgent, SentAction
from deltasim.types import (
    Action,
    ActionError,
    EdgeView,
    Observation,
    PlaceTask,
    SetLteSplit,
    SetPlacement,
    TaskView,
)

if TYPE_CHECKING:
    from deltasim.edge.cosim import EdgeCoSim
    from deltasim.llm import CacheMode, Llm


def make_run_dir(resolved: ResolvedExperiment, root: Path | None = None) -> Path:
    """runs/<experiment>/<UTC timestamp>-<first 7 chars of the config hash>/

    A second run of the same config in the same second (a replay of the LLM
    cache can take less) gets ``-2``, ``-3``, ... after the name.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    base = (root or resolved.output_root) / resolved.name / f"{stamp}-{config_sha256(resolved)[:7]}"
    base.parent.mkdir(parents=True, exist_ok=True)
    run_dir, n = base, 1
    while True:
        try:
            run_dir.mkdir()
            return run_dir
        except FileExistsError:
            n += 1
            run_dir = base.with_name(f"{base.name}-{n}")


def ns3_tree_path(ns3_path: Path | None) -> Path | None:
    """The ns-3 tree to use: the argument, else $DELTASIM_NS3_PATH, else None."""
    if ns3_path is not None:
        return ns3_path
    env = os.environ.get("DELTASIM_NS3_PATH")
    return Path(env) if env else None


def missing_ns3(resolved: ResolvedExperiment, ns3_path: Path | None) -> str | None:
    """Why the ns3 backend cannot run here, or None (also for other backends)."""
    if resolved.backend != "ns3":
        return None
    path = ns3_tree_path(ns3_path)
    if path is not None and (path / "ns3").is_file():
        return None
    where = f"no built ns-3 tree at {path}" if path else "no ns-3 tree given"
    return (
        f"{where}. Set DELTASIM_NS3_PATH or pass --ns3-path (inside the container it is "
        "/opt/ns-3). Without ns-3, replay a recorded run instead: add --set backend=replay "
        "--set replay.run=data/recordings/scenario-a-noop "
        "(docs/tutorials/02-agent-without-ns3.md)."
    )


def make_backend(
    resolved: ResolvedExperiment,
    ns3_path: Path | None,
    pause_handler: PauseHandler | None = None,
) -> Backend:
    """The experiment's backend; with the edge on, ns-3 builds its hosts and pauses
    for ``pause_handler`` (the episode's EdgeCoSim)."""
    if resolved.backend == "ns3":
        from deltasim.backends.ns3 import Ns3Backend

        problem = missing_ns3(resolved, ns3_path)
        if problem:
            raise FileNotFoundError(problem)
        path = ns3_tree_path(ns3_path)
        assert path is not None
        edge = None
        if resolved.edge is not None:
            from deltasim.edge.resolved import edge_setup

            edge = edge_setup(resolved.edge)
        return Ns3Backend(
            path,
            resolved.program,
            resolved.ns3_args,
            resolved.control_period_ms,
            edge=edge,
            pause_handler=pause_handler,
            pending=getattr(pause_handler, "pending", None),
        )
    from deltasim.backends.replay import ReplayBackend

    assert resolved.replay is not None, "load_experiment resolves replay for backend: replay"
    return ReplayBackend(resolved.replay.run, resolved.control_period_ms, resolved.sim_time_ms)


def make_edge(resolved: ResolvedExperiment) -> EdgeCoSim | None:
    """The edge model of one episode, or None with the edge off."""
    if resolved.edge is None:
        return None
    from deltasim.edge.cosim import EdgeCoSim
    from deltasim.edge.resolved import edge_models

    return EdgeCoSim(resolved.edge, edge_models(resolved.edge), resolved.sim_time_ms)


def scenario_ues(resolved: ResolvedExperiment) -> int | None:
    """Number of UEs (IMSIs 1..n), from the scenario's ``ues`` argument."""
    ues = resolved.ns3_args.get("ues")
    return int(ues) if isinstance(ues, int | str) and str(ues).isdigit() else None


def make_agents(resolved: ResolvedExperiment) -> list[ScheduledAgent]:
    """The experiment's agents, each with its period, decision time and node.

    An agent with ``decision_ms: profile`` gets the cost model of its LLM
    profile; one with ``runs_on: device`` gets an instance per UE that has
    tasks, each deciding the tasks of its UE.
    """
    profiles = resolved.llm.profiles if resolved.llm is not None else {}
    edge = resolved.edge
    ues = sorted({ue for t in edge.tasks for ue in t.ues}) if edge is not None else []
    agents = []
    for a in resolved.agents:
        cls = registry.get(a.kind)
        cost = None
        if not isinstance(a.decision_ms, float):
            assert a.llm_profile is not None, "checked by the loader"
            cost = DecisionCost(profiles[a.llm_profile])

        def make(cls: type[Agent] = cls, a: ResolvedAgent = a) -> Agent:
            if issubclass(cls, AsksLlm):
                return cls(a.name, a.params, a.prompt)
            return cls(a.name, a.params)

        instances = {imsi: make() for imsi in ues} if a.runs_on == DEVICE else {}
        agents.append(
            ScheduledAgent(
                make(),
                every=a.period_ms // resolved.control_period_ms,
                decision_ms=a.decision_ms if isinstance(a.decision_ms, float) else 0.0,
                cost=cost,
                runs_on=a.runs_on,
                instances=instances,
                shadows=tuple(a.shadows),
            )
        )
    return agents


def make_degradations(resolved: ResolvedExperiment) -> list[Degradation]:
    made = [degradation_registry.get(d.kind)(d.name, d.params) for d in resolved.degradations]
    assert all(isinstance(d, ObservationDegradation | ActionDegradation) for d in made), (
        "checked by the loader"
    )
    return made


def _placement_problem(action: SetPlacement, edge: EdgeModel | None) -> str | None:
    if edge is None:
        return f"{action!r} needs the edge, and this experiment has no edge section"
    if action.target not in edge.targets:
        return (
            f"{action!r}: target '{action.target}' is neither 'device' nor a host of "
            f"edge.hosts ({', '.join(sorted(edge.targets - {'device'}))})"
        )
    if action.task_class is not None and action.task_class not in edge.task_classes:
        return (
            f"{action!r}: task class '{action.task_class}' is not in edge.tasks "
            f"({', '.join(sorted(edge.task_classes))})"
        )
    return None


def decide(
    agent: Agent,
    obs: Observation,
    n_ues: int | None,
    edge: EdgeModel | None = None,
    per_task: str | None = None,
) -> list[Action]:
    """Ask one agent; check what it returns.

    Errors name the agent and the step, so that a broken agent is easy to find.
    ``edge`` is the episode's edge model, against which ``SetPlacement``
    actions are checked; ``None`` when the edge is off. ``per_task`` names
    the agent that decides per task, if any: then no ``SetPlacement`` is taken.
    """
    try:
        actions = list(agent.decide(obs))
    except LlmError:  # the cache or a server failed, not the agent; it names both
        raise
    except Exception as exc:
        raise ActionError(f"agent '{agent.name}' failed at t={obs.t_ms} ms: {exc}") from exc
    for action in actions:
        if not isinstance(action, Action):
            raise ActionError(
                f"agent '{agent.name}' returned {action!r}, which is not an Action; "
                "use the types in deltasim.types, e.g. SetLteSplit(imsi, lte_fraction)"
            )
        if (
            isinstance(action, SetLteSplit | SetPlacement)
            and n_ues is not None
            and action.imsi > n_ues
        ):
            raise ActionError(
                f"agent '{agent.name}': {action!r} targets IMSI {action.imsi}, but the "
                f"scenario has {n_ues} UEs (IMSIs 1-{n_ues})"
            )
        if isinstance(action, PlaceTask):
            raise ActionError(
                f"agent '{agent.name}' returned {action!r} at t={obs.t_ms} ms; a PlaceTask "
                "is the answer of TaskAgent.decide_task, at a task's arrival"
            )
        if isinstance(action, SetPlacement):
            problem = _placement_problem(action, edge)
            if problem is None and per_task is not None:
                problem = (
                    f"{action!r}: agent '{per_task}' decides where each task runs, so no "
                    "SetPlacement is taken"
                )
            if problem:
                raise ActionError(f"agent '{agent.name}' at t={obs.t_ms} ms: {problem}")
    return actions


def decide_all(
    agents: list[Agent], obs: Observation, n_ues: int | None, edge: EdgeModel | None = None
) -> list[tuple[str, Action]]:
    """Ask every agent, in order; return (agent name, action) pairs."""
    return [(agent.name, a) for agent in agents for a in decide(agent, obs, n_ues, edge)]


class TaskDecisions:
    """The decisions per task of one episode: the edge model asks, the agent answers.

    At each task's arrival the edge model calls this object with the task and
    the edge at that instant. The agent decides on the newest observation the
    agents received, with ``edge`` replaced by that snapshot; before the first
    one, on an empty observation at t = 0. Its ``PlaceTask`` is checked, then
    sent through :meth:`EdgeAgenticEnv.dispatch`, which adds d_obs, the wait
    for the agent, Δ and d_action to its delay (deltasim.timing). With
    ``runs_on: device`` the instance of the task's UE decides. When and how
    long comes from ``decisions`` (deltasim.decisions): a task that reaches a
    busy agent waits in its queue, and the agent is asked when it takes the
    task, still on the observation of the arrival. A decision sent after the
    arrival makes this return None.

    Args:
        env: the episode's environment.
        scheduled: the agent that decides per task, with its decision time Δ.
        sent: the episode's list of sent actions; each ``PlaceTask`` is added.
        llm: the run's LLM service, told which task is being decided; None
            without an ``llm`` section.
        decisions: the episode's decisions; a new log when None.
    """

    def __init__(
        self,
        env: EdgeAgenticEnv,
        scheduled: ScheduledAgent,
        sent: list[SentAction],
        llm: Llm | None = None,
        decisions: Decisions | None = None,
    ) -> None:
        if env.edge is None:
            raise ValueError("an agent that decides per task needs the edge")
        if not isinstance(scheduled.agent, TaskAgent):
            raise TypeError(
                f"agent '{scheduled.agent.name}' decides per task, so it must derive from "
                "TaskAgent (deltasim.agents)"
            )
        for instance in scheduled.instances.values():
            if not isinstance(instance, TaskAgent):
                raise TypeError(f"agent '{instance.name}': every instance must be a TaskAgent")
        self.env = env
        self.targets = env.edge.targets
        self.scheduled = scheduled
        self.agent = scheduled.agent
        self.decision_ms = scheduled.decision_ms
        self.sent = sent
        self.llm = llm
        self.decisions = decisions if decisions is not None else Decisions(env, sent, llm, 0)
        self.k = 0
        self.delivered = Observation(t_ms=0, kpm={})
        self.count = 0
        self.wall_s = 0.0

    def observe(self, k: int, delivered: Observation) -> None:
        """The observation the agents got at step ``k``."""
        self.k, self.delivered = k, delivered

    def __call__(self, task: TaskView, view: EdgeView) -> SentAction | None:
        obs = replace(self.delivered, edge=view)
        agent = self.scheduled.instances.get(task.imsi, self.agent)
        assert isinstance(agent, TaskAgent), "checked in __init__"
        k = self.k
        scheduled = self.scheduled
        if scheduled.decision_ms != self.decision_ms:
            scheduled = replace(scheduled, decision_ms=self.decision_ms)

        def ask() -> tuple[PlaceTask, float, Agent]:
            return self._ask(agent, task, obs, k)

        sent = self.decisions.arrive(k, obs, scheduled, task, ask)
        if sent is not None:
            self.sent.append(sent)
        return sent

    def _ask(
        self, agent: TaskAgent, task: TaskView, obs: Observation, k: int
    ) -> tuple[PlaceTask, float, Agent]:
        """Call ``decide_task`` and check its answer; return it, the wall time it took
        and the agent (or the UE's instance) that decided."""
        name = agent.name
        where = f"for task {task.task_id} at t={task.arrival_ms:g} ms"
        if self.llm is not None:
            self.llm.at(k, task.arrival_ms, task.task_id)
        self.decisions.begin(name)
        t0 = time.perf_counter()
        try:
            answer = agent.decide_task(task, obs)
        except LlmError:
            raise
        except Exception as exc:
            raise ActionError(f"agent '{name}' failed {where}: {exc}") from exc
        finally:
            wall = time.perf_counter() - t0
            self.wall_s += wall
        if not isinstance(answer, PlaceTask):
            raise ActionError(
                f"agent '{name}' returned {answer!r} {where}, which is not a PlaceTask; "
                "return PlaceTask(task.task_id, target)"
            )
        problem = None
        if answer.task_id != task.task_id:
            problem = f"its task_id is {answer.task_id}, not {task.task_id}"
        elif answer.target not in self.targets:
            targets = self.targets - {"device"}
            problem = (
                f"target '{answer.target}' is neither 'device' nor a host of "
                f"edge.hosts ({', '.join(sorted(targets))})"
            )
        if problem:
            raise ActionError(f"agent '{name}' returned {answer!r} {where}: {problem}")
        self.count += 1
        return answer, wall, agent


def run_episode(
    env: EdgeAgenticEnv,
    agents: Sequence[Agent | ScheduledAgent],
    seed: int,
    episode_dir: Path,
    period_ms: int,
    n_ues: int | None = None,
    llm: Llm | None = None,
    sim_time_ms: int | None = None,
) -> dict[str, Any]:
    """One seed. Returns the row written to summary.csv and episode.json.

    A plain :class:`Agent` decides at every step and takes no time. With
    ``llm`` (the run's LLM service), every agent gets it before its reset, and
    the episode's calls go to llm_calls.jsonl. ``sim_time_ms``, the length of
    the episode, is needed only by the shadows of LLM agents (shadows.csv).
    """
    scheduled = [a if isinstance(a, ScheduledAgent) else ScheduledAgent(a) for a in agents]
    if llm is not None:
        llm.begin_episode(episode_dir / LLM_CALLS.file)
        for s in scheduled:
            for agent in (s.agent, *s.instances.values()):
                agent.use_llm(llm.for_agent(s.agent.name))
    for s in scheduled:
        s.agent.reset(seed)
        for imsi, instance in s.instances.items():
            instance.reset(instance_seed(seed, s.agent.name, imsi))
    t_start = time.perf_counter()
    steps_path = episode_dir / STEPS.file
    status, error, k, kpm_t_ms = "ok", None, 0, 0
    sent: list[SentAction] = []
    shadows = None
    if any(s.shadows for s in scheduled):
        if llm is None or sim_time_ms is None:
            raise ValueError("shadows need the run's LLM service and the episode's length")
        shadows = Shadows(env, llm, scheduled, period_ms, sim_time_ms)
    decisions = Decisions(env, sent, llm, period_ms, shadows)
    per_task = [s for s in scheduled if s.agent.decision_mode == "per_task"]
    if len(per_task) > 1:
        raise ValueError("at most one agent may decide per task (checked by the loader)")
    tasks = TaskDecisions(env, per_task[0], sent, llm, decisions) if per_task else None
    per_task_name = per_task[0].agent.name if per_task else None
    if env.edge is not None:
        env.edge.decide_per_task(tasks)
    with (
        steps_path.open("w", newline="") as fh,
        ObservationLog(episode_dir / OBSERVATIONS.file) as observations,
    ):
        writer = csv.writer(fh)
        writer.writerow(STEPS.header)
        try:
            obs = env.reset(seed, episode_dir / "ns3")
            done = False
            while not done:
                k += 1
                delivered = env.deliver(obs)  # what agents see; obs stays the truth
                observations.write(k, obs, delivered)
                if tasks is not None:
                    tasks.observe(k, delivered)
                if llm is not None:
                    llm.at(k, delivered.t_ms)
                if shadows is not None:
                    shadows.observe(k, obs)  # the truth, for the shadows of use observation
                batch: list[SentAction] = []
                wall_agents = 0.0
                for s in scheduled:
                    if not s.due(k) or s.runs_on == DEVICE:
                        continue  # an agent on every UE decides only the tasks of its UE
                    if decisions.skip(k, delivered, s):
                        continue  # still deciding: the step is skipped (ADR-0003, decision 2)
                    decisions.begin(s.agent.name)
                    t0 = time.perf_counter()
                    decided = decide(s.agent, delivered, n_ues, env.edge, per_task_name)
                    wall = time.perf_counter() - t0
                    wall_agents += wall
                    # Δ, the action degradations and the time model: when each takes effect.
                    batch += decisions.grid(k, delivered, s, decided, wall)
                sent.extend(batch)
                wall_tasks = tasks.wall_s if tasks is not None else 0.0
                result = env.step(batch)
                # Decisions per task happen inside the step: they are the agent's time.
                wall_tasks = (tasks.wall_s if tasks is not None else 0.0) - wall_tasks
                wall_agents += wall_tasks
                rows = sum(len(r) for r in obs.kpm.values())
                kpm_t_ms = max(
                    [kpm_t_ms] + [int(r["timestamp"]) for rs in obs.kpm.values() for r in rs]
                )
                writer.writerow(
                    [
                        k,
                        obs.t_ms,
                        kpm_t_ms,
                        rows,
                        len(batch),
                        f"{env.last_timing.wall_backend_s - wall_tasks:.6f}",
                        f"{wall_agents:.6f}",
                    ]
                )
                obs, done = result.observation, result.done
        except Exception as exc:  # recorded; the run continues with the next seed
            error = f"{type(exc).__name__}: {exc}"
            status = f"error: {error.splitlines()[0]}"  # one line, for summary.csv
            print(f"seed {seed}: {error}", file=sys.stderr)
        finally:
            info = env.close()
            if shadows is not None:
                shadows.finish()
            llm_counts = llm.end_episode() if llm is not None else None
    wall = time.perf_counter() - t_start
    write_decisions(decisions.rows, episode_dir / DECISIONS.file)
    if shadows is not None:
        write_shadows(shadows.rows, episode_dir / SHADOWS.file)
    # Open loop (replay): the actions changed nothing, and the recording's
    # applied.csv and outcome belong to the recorded run, not to these agents.
    edge = env.edge
    problems = write_actions(
        sent,
        info.workdir if info.closed_loop else None,
        episode_dir / ACTIONS.file,
        open_loop=not info.closed_loop,
        edge_applied=edge.applied_actions() if edge is not None else None,
    )
    if problems and status == "ok":
        error = "ActionLogError: " + "; ".join(problems)
        status = f"error: {error.splitlines()[0]}"
        print(f"seed {seed}: {error}", file=sys.stderr)
    edge_summary: dict[str, object] = dict.fromkeys(EDGE_SUMMARY_COLUMNS)
    if edge is not None:
        try:
            edge_outcome = edge.finish(info.workdir, episode_dir)
            edge_summary.update(edge_outcome.summary)
            edge_problems = edge_outcome.problems
        except Exception as exc:  # a bug in the edge outputs must not lose the episode
            edge_problems = [f"{type(exc).__name__}: {exc}"]
        if edge_problems and status == "ok":
            error = "EdgeLogError: " + "; ".join(edge_problems)
            status = f"error: {error.splitlines()[0]}"
            print(f"seed {seed}: {error}", file=sys.stderr)
    digests = kpm_digest(info.workdir) if info.workdir else {}
    sim_time_s = kpm_t_ms / 1000
    row = {
        "seed": seed,
        "status": status,
        "steps": k,
        "sim_time_s": sim_time_s,
        "wall_time_s": round(wall, 3),
        "wall_per_sim_s": round(wall / sim_time_s, 3) if sim_time_s else None,
        "kpm_sha256": hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest(),
        "dl_throughput_mbps": None,
        "dl_delay_ms": None,
        "dl_delivery": None,
        **edge_summary,
        **decisions.summary(),
        **(shadows.summary() if shadows is not None else NO_SHADOWS),
        "llm_cache_hits": llm_counts["cache_hits"] if llm_counts is not None else None,
        "llm_cache_misses": llm_counts["cache_misses"] if llm_counts is not None else None,
    }
    if info.closed_loop and info.workdir and has_outcome(info.workdir):
        outcome = write_outcome(info.workdir, period_ms, episode_dir / OUTCOME.file)
        row["dl_throughput_mbps"] = round(outcome.throughput_mbps, 3)
        row["dl_delay_ms"] = round(outcome.delay_ms, 3) if outcome.delay_ms is not None else None
        row["dl_delivery"] = round(outcome.delivery, 4) if outcome.delivery is not None else None
    write_json(
        episode_dir / "episode.json",
        {
            **row,
            "error": error,
            "backend": info.kind,
            "closed_loop": info.closed_loop,
            "command": list(info.command),
            "ns3_workdir": str(info.workdir) if info.workdir else None,
            "kpm_files_sha256": digests,
            "degradations": env.degradation_summary(),
            "task_decisions": tasks.count if tasks is not None else None,
            "decisions_outside_fit": decisions.outside_fit,
            "wall_task_decisions_s": round(tasks.wall_s, 6) if tasks is not None else None,
            "llm": llm_counts,
            **{k: v for k, v in info.extra.items()},
        },
    )
    return row


def make_llm(resolved: ResolvedExperiment, mode: CacheMode) -> Llm | None:
    """The run's LLM service, or None without an ``llm`` section.

    Raises :class:`deltasim.llm.LlmError` when the cache is missing (replay)
    or a server is not ready (record); call it before anything is written.
    """
    if resolved.llm is None:
        return None
    from deltasim.llm import Llm

    return Llm(resolved.llm, mode)


def run_experiment(
    resolved: ResolvedExperiment,
    ns3_path: Path | None = None,
    output_root: Path | None = None,
    llm_cache: CacheMode = "replay",
) -> Path:
    """Run every seed and write the run directory; return it.

    ``llm_cache`` is the mode of the LLM response cache (deltasim.llm):
    ``replay`` (the default) never asks a server, ``record`` asks for what the
    cache lacks. It matters only with an ``llm`` section.
    """
    llm = make_llm(resolved, llm_cache)  # its errors come before the run directory
    run_dir = make_run_dir(resolved, output_root)
    started = utc_now()
    (run_dir / "config.resolved.yaml").write_text(canonical_config(resolved))
    rows = []
    for seed in resolved.seeds:
        episode_dir = run_dir / f"seed-{seed:04d}"
        episode_dir.mkdir()
        edge = make_edge(resolved)  # a new one each episode, like the backend
        env = EdgeAgenticEnv(
            make_backend(resolved, ns3_path, edge), make_degradations(resolved), edge
        )
        rows.append(
            run_episode(
                env,
                make_agents(resolved),
                seed,
                episode_dir,
                resolved.control_period_ms,
                scenario_ues(resolved),
                llm,
                resolved.sim_time_ms,
            )
        )
    with (run_dir / SUMMARY.file).open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY.header)
        writer.writeheader()
        writer.writerows(rows)
    status = "ok" if all(r["status"] == "ok" for r in rows) else "failed"
    episodes = [
        {
            "seed": r["seed"],
            "dir": f"seed-{r['seed']:04d}",
            "status": r["status"],
            "sim_time_s": r["sim_time_s"],
            "wall_time_s": r["wall_time_s"],
        }
        for r in rows
    ]
    tree = ns3_tree_path(ns3_path) if resolved.backend == "ns3" else None
    ns3_tree = tree_info(tree, find_repo_root()) if tree and (tree / "ns3").is_file() else None
    write_json(
        run_dir / "manifest.json",
        build_manifest(
            resolved,
            run_dir,
            episodes,
            started,
            status,
            ns3_tree,
            llm.manifest() if llm is not None else None,
        ),
    )
    return run_dir
