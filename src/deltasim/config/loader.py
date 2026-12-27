# SPDX-License-Identifier: GPL-2.0-or-later
"""Load, compose and validate an experiment before anything runs.

An experiment names its parts; each part lives in its own file::

    configs/experiments/f0-noop.yaml   -> scenario: {ref: scenario-a}
    configs/scenarios/scenario-a.yaml  -> program, parameters and their limits
    configs/agents/noop.yaml           -> plugin kind and parameters
    configs/degradations/*.yaml        -> the same, for each degradation

Command-line overrides (``--set scenario.params.sim_time_s=5``) are applied
to the experiment file before validation, so they are checked the same way.

With ``backend: replay`` the experiment must describe the network that was
recorded: the same scenario, parameters and control period, no more simulated
time than the recording has, and seeds the recording ran. Otherwise the
resolved config would claim a network the replay does not deliver.

An ``llm:`` section names each model's file by its entry in
``data/registry.toml``, next to ``configs/``; the resolved config copies the
entry's SHA-256, so the hash of a run covers the model it asked. An agent
with ``decision_ms: profile`` names an LLM profile (configs/profiles/, type
``llm``) for one of those models, and may run on a node of the edge
(``runs_on``); the resolved config keeps a copy of each profile and its
device.

An LLM agent (deltasim.agents.llm) names its model (``params.model``, in
``llm.models``) and its prompt (``params.prompt``, a file of
``configs/prompts/``, copied whole into the resolved config). It decides
with ``decision_ms: profile`` unless the experiment says otherwise
(ADR-0003, decision 5), and may have shadows, which ask its question again
(``shadows``; deltasim.shadows).
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from deltasim.config.edge import ResolvedEdge, ResolvedHost, ResolvedTaskSource
from deltasim.config.llm import LlmSpec, ResolvedLlm, ResolvedLlmModel, ResolvedLlmProfile
from deltasim.config.prompt import PROMPTS_DIR, PromptSpec, ResolvedPrompt, template_problems
from deltasim.config.schema import (
    PROFILE,
    AgentRef,
    AgentSpec,
    DecisionMs,
    DegradationRef,
    DegradationSpec,
    Experiment,
    ParamSpec,
    ParamValue,
    ResolvedAgent,
    ResolvedDegradation,
    ResolvedExperiment,
    ResolvedReplay,
    ResolvedShadow,
    ScenarioSpec,
)
from deltasim.plugins import PluginError

M = TypeVar("M", bound=BaseModel)

SIM_TIME_PARAM = "sim_time_s"
RECORDED_CONFIG = "config.resolved.yaml"


class ConfigError(ValueError):
    """A configuration problem, with every message prefixed by its file."""

    def __init__(self, path: Path, problems: Iterable[str]) -> None:
        self.path = path
        self.problems = list(problems)
        lines = "\n".join(f"  - {p}" for p in self.problems)
        super().__init__(f"{path}:\n{lines}")


def load_experiment(
    path: Path,
    overrides: Iterable[str] = (),
    configs_dir: Path | None = None,
) -> ResolvedExperiment:
    """Return the fully resolved experiment or raise :class:`ConfigError`."""
    path = Path(path)
    configs_dir = configs_dir or path.resolve().parent.parent
    raw = read_yaml(path)
    for item in overrides:
        _apply_override(raw, item, path)
    exp = _validate(Experiment, raw, path)

    scenario_path = configs_dir / "scenarios" / f"{exp.scenario.ref}.yaml"
    scenario = _validate(ScenarioSpec, read_yaml(scenario_path), scenario_path)
    ns3_args = _resolve_scenario_args(scenario, exp.scenario.params, path)
    ns3_args[scenario.period_arg] = exp.episode.control_period_ms / 1000

    sim_time_ms = round(float(_param_value(scenario, exp.scenario.params, SIM_TIME_PARAM)) * 1000)
    period_ms = exp.episode.control_period_ms
    if sim_time_ms % period_ms:
        lower = sim_time_ms // period_ms * period_ms
        nearest = [f"{ms / 1000:g}" for ms in (lower, lower + period_ms) if ms > 0]
        raise ConfigError(
            path,
            [
                f"scenario.params.{SIM_TIME_PARAM} is {sim_time_ms / 1000:g} s, not a multiple"
                f" of episode.control_period_ms ({period_ms} ms); use {' or '.join(nearest)}"
            ],
        )

    agents = [_resolve_agent(configs_dir, ref, period_ms) for ref in exp.agents]
    _check_agent_timing(exp.agents, period_ms, path)
    degradations = [_resolve_degradation(configs_dir, ref) for ref in exp.degradations]
    _check_unique_names(degradations, path)
    edge = (
        _resolve_edge(exp, scenario, ns3_args, sim_time_ms, configs_dir, path)
        if exp.edge is not None
        else None
    )
    _check_decision_modes(agents, edge is not None, path)
    _check_obs_delay(agents, degradations, path)
    llm = _resolve_llm(exp.llm, configs_dir.parent / "data", path) if exp.llm else None
    profiles = _resolve_llm_profiles(agents, edge, llm, configs_dir, path)
    if llm is not None and profiles:
        llm = llm.model_copy(update={"profiles": profiles})
    agents = _resolve_llm_agents(exp.agents, agents, llm, edge, path)

    resolved = ResolvedExperiment(
        schema_version=exp.schema_version,
        name=exp.name,
        description=exp.description,
        backend=exp.backend,
        scenario_name=scenario.name,
        program=scenario.program,
        ns3_args=ns3_args,
        control_period_ms=exp.episode.control_period_ms,
        sim_time_ms=sim_time_ms,
        agents=agents,
        degradations=degradations,
        edge=edge,
        llm=llm,
        seeds=exp.seeds,
        output_root=exp.output.root,
    )
    if exp.replay is not None and exp.backend != "replay":
        raise ConfigError(
            path, ["replay: used only with backend: replay; set it, or remove replay"]
        )
    if exp.backend == "replay":
        sim_arg = scenario.params[SIM_TIME_PARAM].ns3
        replay = _resolve_replay(exp.replay.run if exp.replay else None, resolved, sim_arg, path)
        resolved = resolved.model_copy(update={"replay": replay})
    return resolved


# ---------------------------------------------------------------- helpers


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(path, ["file not found"])
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise ConfigError(path, [f"invalid YAML: {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError(path, ["the top level must be a mapping"])
    return data


def _validate(model: type[M], data: Mapping[str, Any], path: Path) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(path, explain_errors(exc, model)) from None


def explain_errors(exc: ValidationError, model: type[BaseModel]) -> list[str]:
    problems = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "(top level)"
        msg = err["msg"]
        if err["type"] == "extra_forbidden" and len(err["loc"]) == 1:
            close = difflib.get_close_matches(str(err["loc"][0]), model.model_fields, n=1)
            if close:
                msg += f"; did you mean '{close[0]}'?"
        problems.append(f"{loc}: {msg}")
    return problems


def _apply_override(raw: dict[str, Any], item: str, path: Path) -> None:
    key, sep, value = item.partition("=")
    if not sep or not key:
        raise ConfigError(path, [f"override '{item}' must look like key.path=value"])
    node: Any = raw
    *parents, leaf = key.split(".")
    for part in parents:
        if isinstance(node, list):
            node = node[_list_index(node, part, key, path)]
        else:
            node = node.setdefault(part, {})
        if not isinstance(node, dict | list):
            raise ConfigError(path, [f"override '{key}': '{part}' is not a mapping or a list"])
    if isinstance(node, list):
        node[_list_index(node, leaf, key, path)] = yaml.safe_load(value)
    else:
        node[leaf] = yaml.safe_load(value)


def _list_index(node: list[Any], part: str, key: str, path: Path) -> int:
    """``agents.0.params.x``: a number picks an item of a list, counting from 0."""
    if not part.isdigit() or int(part) >= len(node):
        raise ConfigError(
            path, [f"override '{key}': '{part}' must be an index from 0 to {len(node) - 1}"]
        )
    return int(part)


def _param_value(spec: ScenarioSpec, given: Mapping[str, ParamValue], name: str) -> ParamValue:
    if name not in spec.params:
        raise ConfigError(Path(f"scenario {spec.name}"), [f"scenario must declare '{name}'"])
    return given.get(name, spec.params[name].default)


def _resolve_scenario_args(
    spec: ScenarioSpec, given: Mapping[str, ParamValue], path: Path
) -> dict[str, ParamValue]:
    problems = []
    for name in given:
        if name not in spec.params:
            close = difflib.get_close_matches(name, spec.params, n=1)
            hint = f"; did you mean '{close[0]}'?" if close else ""
            problems.append(
                f"scenario.params.{name}: not a parameter of scenario '{spec.name}'{hint}"
            )
    args: dict[str, ParamValue] = dict(spec.fixed)
    for name, pspec in spec.params.items():
        value = given.get(name, pspec.default)
        problem = _check_param(name, pspec, value)
        if problem:
            problems.append(f"scenario.params.{name}: {problem}")
        args[pspec.ns3] = value
    if problems:
        raise ConfigError(path, problems)
    return args


def _check_param(name: str, spec: ParamSpec, value: ParamValue) -> str | None:
    expected = {"bool": (bool,), "int": (int,), "float": (int, float), "str": (str,)}[spec.type]
    if isinstance(value, bool) and spec.type != "bool":
        return f"expected {spec.type}, got a boolean"
    if not isinstance(value, expected):
        return f"expected {spec.type}, got {type(value).__name__}"
    if isinstance(value, int | float) and not isinstance(value, bool):
        if spec.min is not None and value < spec.min:
            return f"{value} is below the minimum {spec.min}{spec.unit and ' ' + spec.unit}"
        if spec.max is not None and value > spec.max:
            return f"{value} is above the maximum {spec.max}{spec.unit and ' ' + spec.unit}"
    return None


def _resolve_replay(
    run: Path | None, resolved: ResolvedExperiment, sim_arg: str, path: Path
) -> ResolvedReplay:
    """Check that the recording in ``run`` is the network ``resolved`` describes."""
    if run is None:
        raise ConfigError(
            path,
            ["replay.run: required with backend: replay; the run directory to replay, "
             "e.g. data/recordings/scenario-a-noop or runs/<experiment>/<run>"],
        )  # fmt: skip
    config_file = run / RECORDED_CONFIG
    if not config_file.is_file():
        raise ConfigError(
            path,
            [f"replay.run: {run} is not a run directory written by `deltasim run` "
             f"(no {RECORDED_CONFIG}); paths are relative to {Path.cwd()}"],
        )  # fmt: skip
    text = config_file.read_text()
    try:
        recorded = ResolvedExperiment.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(path, [f"replay.run: cannot read {config_file}: {exc}"]) from None
    if recorded.backend == "replay":
        origin = recorded.replay.run if recorded.replay else "?"
        raise ConfigError(
            path, [f"replay.run: {run} is itself a replay; replay the run it came from ({origin})"]
        )
    problems = []
    for name in ("scenario_name", "program", "control_period_ms"):
        mine, theirs = getattr(resolved, name), getattr(recorded, name)
        if mine != theirs:
            problems.append(f"{name} is {mine!r} here but {theirs!r} in the recording")
    for key in sorted((set(resolved.ns3_args) | set(recorded.ns3_args)) - {sim_arg}):
        mine, theirs = resolved.ns3_args.get(key), recorded.ns3_args.get(key)
        if mine != theirs:
            problems.append(
                f"scenario argument {key} is {mine!r} here but {theirs!r} in the recording"
            )
    if resolved.sim_time_ms > recorded.sim_time_ms:
        problems.append(
            f"scenario.params.{SIM_TIME_PARAM} is {resolved.sim_time_ms / 1000:g} s, but the "
            f"recording has {recorded.sim_time_ms / 1000:g} s"
        )
    missing = [s for s in resolved.seeds if s not in recorded.seeds]
    if missing:
        problems.append(f"seeds {missing} are not in the recording, which has {recorded.seeds}")
    if problems:
        raise ConfigError(
            path, [f"replay.run: {run} does not match this experiment: {p}" for p in problems]
        )
    return ResolvedReplay(run=run, config_sha256=hashlib.sha256(text.encode()).hexdigest())


def _resolve_agent(configs_dir: Path, ref: AgentRef, control_period_ms: int) -> ResolvedAgent:
    from deltasim.agents import registry  # registers the built-in agents
    from deltasim.agents.llm import AsksLlm

    agent_path = configs_dir / "agents" / f"{ref.ref}.yaml"
    spec = _validate(AgentSpec, read_yaml(agent_path), agent_path)
    try:
        cls = registry.get(spec.kind)
    except PluginError as exc:
        raise ConfigError(agent_path, [f"kind: {exc}"]) from None
    params = {**spec.params, **ref.params}
    problems = cls.check_params(params)
    if problems:
        raise ConfigError(agent_path, [f"params.{p}" for p in problems])
    asks = issubclass(cls, AsksLlm)
    # LLM agents take the time of their calls by default (ADR-0003, decision 5).
    decision_ms: DecisionMs = (
        ref.decision_ms if ref.decision_ms is not None else (PROFILE if asks else 0.0)
    )
    return ResolvedAgent(
        name=spec.name,
        kind=spec.kind,
        params=params,
        period_ms=ref.period_ms or control_period_ms,
        decision_ms=decision_ms,
        llm_profile=ref.llm_profile,
        runs_on=ref.runs_on,
        prompt=_resolve_prompt(configs_dir, cls, params) if asks else None,
    )


def _resolve_prompt(configs_dir: Path, cls: type, params: Mapping[str, Any]) -> ResolvedPrompt:
    """The prompt of an LLM agent: its file, checked against the agent's fields."""
    from deltasim.agents.llm import AsksLlm

    assert issubclass(cls, AsksLlm)
    path = configs_dir / PROMPTS_DIR / f"{params['prompt']}.yaml"
    spec = _validate(PromptSpec, read_yaml(path), path)
    fields = cls.fields_for(params)
    problems = [
        *template_problems(spec.system, fields, "system"),
        *template_problems(spec.user, fields, "user"),
    ]
    if problems:
        raise ConfigError(path, problems)
    return ResolvedPrompt(
        name=spec.name,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        system=spec.system,
        user=spec.user,
        max_tokens=spec.max_tokens,
        sampling=spec.sampling.model_dump(exclude_none=True),
    )


def _resolve_llm_agents(
    refs: list[AgentRef],
    agents: list[ResolvedAgent],
    llm: ResolvedLlm | None,
    edge: ResolvedEdge | None,
    path: Path,
) -> list[ResolvedAgent]:
    """Check each LLM agent's model and needs, and resolve its shadows.

    A shadow asks the agent's question again (ADR-0003, decision 1): with
    ``use: observation``, the agent's model on the true observation; with
    ``use: model``, another model on the agent's observation. The agent's
    model on the agent's observation would be the agent's own request, whose
    cached answer is the agent's, so it is refused, and so is ``combined``,
    a designed extension. Only LLM agents have shadows, at most one per use.
    """
    from deltasim.agents import registry
    from deltasim.agents.llm import AsksLlm

    models = {m.name for m in llm.models} if llm is not None else set()
    listed = ", ".join(sorted(models))
    problems: list[str] = []
    resolved = []
    for i, (ref, a) in enumerate(zip(refs, agents, strict=True)):
        where = f"agents.{i}"
        cls = registry.get(a.kind)
        if not issubclass(cls, AsksLlm):
            if ref.shadows:
                problems.append(
                    f"{where}.shadows: '{a.name}' asks no LLM; only LLM agents (LlmAgent, "
                    "LlmTaskAgent of deltasim.agents.llm) have shadows"
                )
            resolved.append(a)
            continue
        model = str(a.params["model"])
        if llm is None:
            problems.append(
                f"{where}: '{a.name}' asks model '{model}', which needs an llm section "
                "(docs/how-to/record-llm-answers.md)"
            )
        elif model not in models:
            problems.append(f"{where}.params.model: '{model}' is not in llm.models ({listed})")
        if cls.needs_edge(a.params) and edge is None:
            problems.append(
                f"{where}: '{a.name}' with these params sees and places tasks, which needs "
                "an edge section"
            )
        shadows: list[ResolvedShadow] = []
        for j, s in enumerate(ref.shadows):
            at = f"{where}.shadows.{j}"
            if s.use == "combined":
                problems.append(
                    f"{at}.use: combined (another model on the true observation) is a designed "
                    "extension that is not implemented (ADR-0003, decision 1); use "
                    "observation or model"
                )
                continue
            if any(x.use == s.use for x in shadows):
                problems.append(f"{at}.use: '{a.name}' already has a shadow of use {s.use}")
                continue
            if s.use == "observation":
                if s.model is not None and s.model != model:
                    problems.append(
                        f"{at}.model: use observation asks the agent's model ('{model}'); "
                        "another model on the true observation is use combined, which is "
                        "not implemented. Leave model out"
                    )
                    continue
                shadow_model = model
            elif s.model is None:
                problems.append(f"{at}.model: use model needs the model it asks, from llm.models")
                continue
            elif s.model == model:
                problems.append(
                    f"{at}.model: '{model}' is the agent's model; on the agent's observation "
                    "the shadow would make the agent's own request, whose cached answer is "
                    "the agent's (ADR-0003, decision 1). Name another model, or use observation"
                )
                continue
            elif llm is not None and s.model not in models:
                problems.append(f"{at}.model: '{s.model}' is not in llm.models ({listed})")
                continue
            else:
                shadow_model = s.model
            shadows.append(ResolvedShadow(name=f"{a.name}/{s.use}", use=s.use, model=shadow_model))
        resolved.append(a.model_copy(update={"shadows": shadows}) if shadows else a)
    if problems:
        raise ConfigError(path, problems)
    return resolved


def _check_agent_timing(agents: list[AgentRef], control_period_ms: int, path: Path) -> None:
    """A period is a whole number of control periods.

    Δ may be longer than the period: a busy agent skips the steps that come
    while it decides (ADR-0003, decision 2; deltasim.decisions).
    """
    problems = []
    for i, ref in enumerate(agents):
        period = ref.period_ms or control_period_ms
        if period % control_period_ms:
            lower = period // control_period_ms * control_period_ms
            nearest = " or ".join(str(ms) for ms in (lower, lower + control_period_ms) if ms > 0)
            problems.append(
                f"agents.{i}.period_ms: {period} is not a multiple of "
                f"episode.control_period_ms ({control_period_ms} ms); use {nearest}"
            )
    if problems:
        raise ConfigError(path, problems)


def _check_obs_delay(
    agents: list[ResolvedAgent], degradations: list[ResolvedDegradation], path: Path
) -> None:
    """d_obs is shorter than the period of an agent that decides per step on a host.

    Otherwise its decision would not yet have entered the node's queue when
    its next step comes, so whether it is busy then is not known. The run
    checks the same for degradations of other kinds (deltasim.decisions).
    """
    from deltasim.agents import registry
    from deltasim.config.edge import DEVICE
    from deltasim.degradations import registry as degradation_registry
    from deltasim.degradations.delay import ObsDelay

    d_obs = sum(
        float(d.params["delay_ms"])
        for d in degradations
        if issubclass(degradation_registry.get(d.kind), ObsDelay)
    )
    problems = [
        f"agents.{i}.runs_on: the observations reach agent '{a.name}' {d_obs:g} ms late "
        f"(obs-delay), not less than its period ({a.period_ms} ms), so its decision has not "
        f"entered the queue of '{a.runs_on}' when its next step comes and whether it is busy "
        f"then is not known. Not modelled; lengthen period_ms beyond {d_obs:g} ms, or "
        "shorten the delay"
        for i, a in enumerate(agents)
        if a.runs_on not in (None, DEVICE)
        and registry.get(a.kind).decision_mode != "per_task"
        and d_obs >= a.period_ms
    ]
    if problems:
        raise ConfigError(path, problems)


def _check_decision_modes(agents: list[ResolvedAgent], has_edge: bool, path: Path) -> None:
    """At most one agent decides where each task runs, and only with the edge on."""
    from deltasim.agents import registry

    per_task = [
        (i, a) for i, a in enumerate(agents) if registry.get(a.kind).decision_mode == "per_task"
    ]
    problems = []
    if per_task and not has_edge:
        i, agent = per_task[0]
        problems.append(
            f"agents.{i}: '{agent.name}' decides where each task runs (per task), "
            "which needs an edge section"
        )
    if len(per_task) > 1:
        names = ", ".join(f"agents.{i} ('{a.name}')" for i, a in per_task)
        problems.append(
            f"{names} decide per task; at most one agent may, and it decides every task"
        )
    if problems:
        raise ConfigError(path, problems)


def _resolve_llm_profiles(
    agents: list[ResolvedAgent],
    edge: ResolvedEdge | None,
    llm: ResolvedLlm | None,
    configs_dir: Path,
    path: Path,
) -> dict[str, ResolvedLlmProfile]:
    """Check each agent's decision_ms, llm_profile and runs_on; load the LLM profiles.

    An LLM profile must be for a model of ``llm.models`` and run on the device
    profile of the node the agent runs on. Every problem is reported at once;
    a profile file that does not validate raises its own error.
    """
    from deltasim.agents import registry
    from deltasim.agents.llm import AsksLlm
    from deltasim.config.edge import DEVICE
    from deltasim.edge.inference import llm_profile_problems, model_bytes
    from deltasim.edge.loader import (
        PROFILES_DIR,
        load_device_profile,
        load_llm_profile,
        registry_size,
    )

    problems: list[str] = []
    profiles: dict[str, ResolvedLlmProfile] = {}
    hosts = {h.name: h.profile for h in edge.hosts} if edge is not None else {}
    files = {m.file for m in llm.models} if llm is not None else set()
    file_of = {m.name: m.file for m in llm.models} if llm is not None else {}
    for i, a in enumerate(agents):
        where = f"agents.{i}"
        profile_mode = a.decision_ms == PROFILE
        asks = issubclass(registry.get(a.kind), AsksLlm)
        if profile_mode and a.llm_profile is None:
            hint = (
                "; an LLM agent decides with decision_ms: profile unless the experiment says "
                "otherwise (ADR-0003, decision 5). For the ideal agent, which decides in no "
                "time, set decision_ms: 0"
                if asks
                else ""
            )
            problems.append(
                f"{where}.llm_profile: decision_ms: profile needs the agent's LLM profile "
                f"(configs/profiles/<name>.yaml of type llm){hint}"
            )
        if profile_mode and llm is None:
            problems.append(
                f"{where}.decision_ms: profile needs an llm section, with the model the agent asks"
            )
        if not profile_mode and a.llm_profile is not None:
            problems.append(f"{where}.llm_profile: used only with decision_ms: profile")
        node_device: str | None = None
        if a.runs_on is not None:
            if not profile_mode:
                problems.append(
                    f"{where}.runs_on: needs decision_ms: profile; a fixed decision_ms "
                    "does not occupy a node"
                )
            if edge is None:
                problems.append(f"{where}.runs_on: needs an edge section, with its nodes")
            elif a.runs_on == DEVICE:
                node_device = edge.ue_profile
                if registry.get(a.kind).decision_mode != "per_task":
                    problems.append(
                        f"{where}.runs_on: device runs one instance of the agent per UE, "
                        f"each deciding the tasks of its UE, so '{a.name}' must decide per "
                        "task (TaskAgent)"
                    )
            elif a.runs_on in hosts:
                node_device = hosts[a.runs_on]
            else:
                problems.append(
                    f"{where}.runs_on: '{a.runs_on}' is neither 'device' nor a host of "
                    f"edge.hosts ({', '.join(hosts)})"
                )
        if not profile_mode or a.llm_profile is None or llm is None:
            continue
        file = configs_dir / PROFILES_DIR / f"{a.llm_profile}.yaml"
        if not file.is_file():
            problems.append(f"{where}.llm_profile: there is no file {file}")
            continue
        profile = load_llm_profile(file)
        named = f"{where}.llm_profile: profile '{profile.name}'"
        if profile.model.file not in files:
            problems.append(
                f"{named} is for {profile.model.file}, which no entry of llm.models names "
                f"({', '.join(sorted(files))})"
            )
        model = a.params.get("model") if asks else None
        if model in file_of and file_of[model] != profile.model.file:
            problems.append(
                f"{named} is for {profile.model.file}, but the agent asks model '{model}' "
                f"({file_of[model]}): Δ would be the time of another model"
            )
        if node_device is not None and profile.device != node_device:
            node = (
                "every UE (edge.ue_profile)"
                if a.runs_on == DEVICE
                else f"host '{a.runs_on}' (edge.hosts.{a.runs_on})"
            )
            problems.append(
                f"{named} runs on device profile '{profile.device}', but {node} is '{node_device}'"
            )
        device_file = configs_dir / PROFILES_DIR / f"{profile.device}.yaml"
        if not device_file.is_file():
            problems.append(f"{named}: there is no device profile file {device_file}")
            continue
        device = load_device_profile(device_file)
        size, problem = registry_size(configs_dir.parent / "data", profile.model.file)
        found = llm_profile_problems(profile, device, size)
        problems += [f"{named}: {p}" for p in ([problem] if problem else []) + found]
        profiles[profile.name] = ResolvedLlmProfile(
            profile=profile.model_dump(mode="json"),
            device=device.model_dump(mode="json"),
            weights_bytes=model_bytes(profile, size),
        )
    if problems:
        raise ConfigError(path, problems)
    return profiles


def _resolve_degradation(configs_dir: Path, ref: DegradationRef) -> ResolvedDegradation:
    from deltasim.degradations import (  # registers the built-ins
        ActionDegradation,
        ObservationDegradation,
        registry,
    )
    from deltasim.degradations.base import OBSERVATION_STAGES

    spec_path = configs_dir / "degradations" / f"{ref.ref}.yaml"
    spec = _validate(DegradationSpec, read_yaml(spec_path), spec_path)
    try:
        cls = registry.get(spec.kind)
    except PluginError as exc:
        raise ConfigError(spec_path, [f"kind: {exc}"]) from None
    if not issubclass(cls, ObservationDegradation | ActionDegradation):
        raise ConfigError(
            spec_path,
            [f"kind: {spec.kind} is neither an ObservationDegradation nor an "
             "ActionDegradation (deltasim.degradations)"],
        )  # fmt: skip
    if issubclass(cls, ObservationDegradation) and (
        getattr(cls, "stage", None) not in OBSERVATION_STAGES
    ):
        stages = ", ".join(f"Stage.{s.name}" for s in OBSERVATION_STAGES)
        raise ConfigError(spec_path, [f"kind: {spec.kind} must set stage, one of {stages}"])
    params = {**spec.params, **ref.params}
    problems = cls.check_params(params)
    if problems:
        raise ConfigError(spec_path, [f"params.{p}" for p in problems])
    return ResolvedDegradation(
        name=ref.name or spec.name,
        kind=spec.kind,
        params=params,
        labels={**spec.labels, **ref.labels},
    )


def _resolve_edge(
    exp: Experiment,
    scenario: ScenarioSpec,
    ns3_args: Mapping[str, ParamValue],
    sim_time_ms: int,
    configs_dir: Path,
    path: Path,
) -> ResolvedEdge:
    """Check the experiment's edge section against the scenario and the files.

    Every problem of the section is reported at once; a profile or task class
    file that does not validate raises its own error, naming that file.
    """
    from deltasim.config.edge import DEVICE
    from deltasim.edge.compute import EdgeModelError, task_cost
    from deltasim.edge.loader import (
        PROFILES_DIR,
        TASK_CLASSES_DIR,
        load_device_profile,
        load_radio_profile,
        load_task_class,
    )

    spec = exp.edge
    assert spec is not None
    if exp.backend == "replay":
        raise ConfigError(
            path,
            ["edge: the replay backend has no network to carry tasks; remove the edge "
             "section, or use backend: ns3"],
        )  # fmt: skip
    net = scenario.edge
    if net is None:
        raise ConfigError(
            path,
            [f"edge: scenario '{scenario.name}' has no edge hosts; declare them in its "
             f"edge block (configs/scenarios/{scenario.name}.yaml)"],
        )  # fmt: skip

    problems: list[str] = []
    for host in spec.hosts:
        if host not in net.hosts:
            problems.append(
                f"edge.hosts.{host}: not a host of scenario '{scenario.name}', which has "
                f"{', '.join(net.hosts)}"
            )
    if spec.initial_target != DEVICE and spec.initial_target not in spec.hosts:
        problems.append(
            f"edge.initial_target: '{spec.initial_target}' is neither '{DEVICE}' nor a host "
            f"of edge.hosts ({', '.join(spec.hosts)})"
        )
    if spec.start_ms < net.connect_at_ms:
        problems.append(
            f"edge.start_ms: {spec.start_ms} ms is before the scenario's connect_at_ms "
            f"({net.connect_at_ms} ms); no task can leave before the TCP connections open"
        )
    if spec.start_ms >= sim_time_ms:
        problems.append(
            f"edge.start_ms: {spec.start_ms} ms is not before the end of the episode "
            f"({sim_time_ms} ms), so no task would arrive"
        )
    ues = ns3_args.get("ues")
    n_ues = ues if isinstance(ues, int) and not isinstance(ues, bool) else None
    if n_ues is None:
        problems.append(f"edge: scenario '{scenario.name}' has no integer 'ues' parameter")

    def missing(kind_dir: str, name: str, where: str) -> Path | None:
        file = configs_dir / kind_dir / f"{name}.yaml"
        if file.is_file():
            return file
        problems.append(f"{where}: there is no file {file}")
        return None

    files = {
        "edge.ue_profile": (PROFILES_DIR, spec.ue_profile),
        "edge.radio.nr": (PROFILES_DIR, spec.radio.nr),
        "edge.radio.lte": (PROFILES_DIR, spec.radio.lte),
        **{f"edge.hosts.{h}": (PROFILES_DIR, p) for h, p in spec.hosts.items()},
        **{
            f"edge.tasks.{i}.task_class": (TASK_CLASSES_DIR, t.task_class)
            for i, t in enumerate(spec.tasks)
        },
    }
    found = {where: missing(d, name, where) for where, (d, name) in files.items()}
    if problems:
        raise ConfigError(path, problems)

    def file(where: str) -> Path:
        found_file = found[where]
        assert found_file is not None
        return found_file

    device = {spec.ue_profile: load_device_profile(file("edge.ue_profile"))}
    for host, name in spec.hosts.items():
        device[name] = load_device_profile(file(f"edge.hosts.{host}"))
    radio = {
        spec.radio.nr: load_radio_profile(file("edge.radio.nr")),
        spec.radio.lte: load_radio_profile(file("edge.radio.lte")),
    }
    classes = {
        t.task_class: load_task_class(file(f"edge.tasks.{i}.task_class"))
        for i, t in enumerate(spec.tasks)
    }

    users = [("edge.ue_profile", spec.ue_profile)]
    users += [(f"edge.hosts.{h}", p) for h, p in spec.hosts.items()]
    for where, name in users:
        for task_class in classes.values():
            try:
                task_cost(device[name], task_class)
            except EdgeModelError as exc:
                problems.append(f"{where}: profile '{name}' cannot run tasks of class "
                                f"'{task_class.name}': {exc}")  # fmt: skip

    assert n_ues is not None
    seen: set[tuple[int, str]] = set()
    sources = []
    for i, t in enumerate(spec.tasks):
        imsis = list(range(1, n_ues + 1)) if t.ues == "all" else list(t.ues)
        for imsi in imsis:
            if imsi > n_ues:
                problems.append(
                    f"edge.tasks.{i}.ues: IMSI {imsi} is not in the scenario, which has "
                    f"{n_ues} UEs (IMSIs 1-{n_ues})"
                )
            elif (imsi, t.task_class) in seen:
                problems.append(
                    f"edge.tasks.{i}: UE {imsi} already has tasks of class '{t.task_class}'; "
                    "use one entry per class and UE"
                )
            seen.add((imsi, t.task_class))
        sources.append(ResolvedTaskSource(task_class=t.task_class, arrival=t.arrival, ues=imsis))

    hosts = []
    for host, profile in spec.hosts.items():
        link = net.hosts[host]
        rate_bps = round(link.rate_mbps * 1e6)
        if rate_bps < 1:
            problems.append(f"edge.hosts.{host}: the scenario's rate_mbps is below 1 b/s")
        hosts.append(
            ResolvedHost(
                name=host,
                rate_bps=rate_bps,
                delay_ns=round(link.delay_ms * 1e6),
                profile=profile,
            )
        )
    if problems:
        raise ConfigError(path, problems)

    return ResolvedEdge(
        connect_at_ms=net.connect_at_ms,
        tcp_min_rto_ms=net.tcp_min_rto_ms,
        start_ms=spec.start_ms,
        initial_target=spec.initial_target,
        ue_profile=spec.ue_profile,
        radio={"nr": spec.radio.nr, "lte": spec.radio.lte},
        hosts=hosts,
        tasks=sources,
        profiles={
            name: model.model_dump(mode="json") for name, model in {**device, **radio}.items()
        },
        task_classes={name: c.model_dump(mode="json") for name, c in classes.items()},
    )


def _resolve_llm(spec: LlmSpec, data_dir: Path, path: Path) -> ResolvedLlm:
    """Each model's file must be an entry of the registry, whose SHA-256 is copied.

    The file itself is not needed here: a replay never asks a server, so it
    runs without the models. The cache file is checked when the run starts,
    because whether it must exist depends on --llm-cache.
    """
    from deltasim.data import REGISTRY, DataError, load_registry

    try:
        registry = load_registry(data_dir)
    except DataError as exc:
        raise ConfigError(path, [f"llm.models: {exc}"]) from None
    problems = []
    models = []
    for i, model in enumerate(spec.models):
        entry = registry.get(model.file)
        if entry is None:
            close = difflib.get_close_matches(model.file, registry, n=1)
            hint = f"; did you mean '{close[0]}'?" if close else ""
            problems.append(
                f"llm.models.{i}.file: '{model.file}' is not an entry of "
                f"{data_dir / REGISTRY}{hint}"
            )
            continue
        models.append(
            ResolvedLlmModel(name=model.name, file=model.file, sha256=entry.sha256, url=model.url)
        )
    if problems:
        raise ConfigError(path, problems)
    return ResolvedLlm(models=models, cache=spec.cache, timeout_s=spec.timeout_s)


def _check_unique_names(degradations: list[ResolvedDegradation], path: Path) -> None:
    seen: set[str] = set()
    for i, d in enumerate(degradations):
        if d.name in seen:
            raise ConfigError(
                path,
                [f"degradations.{i}: the name '{d.name}' is used twice; give this one its own "
                 f"name, e.g. name: {d.name}-2"],
            )  # fmt: skip
        seen.add(d.name)
