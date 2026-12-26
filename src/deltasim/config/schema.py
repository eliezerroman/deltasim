# SPDX-License-Identifier: GPL-2.0-or-later
"""Pydantic models for every YAML file under configs/.

Every model forbids unknown fields, so a typo fails before the simulation
starts, with the file and the key path in the message.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, PlainValidator, field_validator, model_validator
from pydantic_core import PydanticCustomError

from deltasim.config.base import ParamValue, Slug, StrictModel
from deltasim.config.edge import EdgeSpec, ResolvedEdge, ScenarioEdge
from deltasim.config.llm import LlmSpec, ResolvedLlm

SCHEMA_VERSION = 1

__all__ = [
    "PROFILE",
    "SCHEMA_VERSION",
    "AgentRef",
    "AgentSpec",
    "DecisionMs",
    "DegradationRef",
    "DegradationSpec",
    "EpisodeSpec",
    "Experiment",
    "OutputSpec",
    "ParamSpec",
    "ParamValue",
    "PluginRef",
    "ReplaySpec",
    "ResolvedAgent",
    "ResolvedDegradation",
    "ResolvedExperiment",
    "ResolvedReplay",
    "ScenarioRef",
    "ScenarioSpec",
    "Slug",
    "StrictModel",
]


# ---------------------------------------------------------------- scenarios


class ParamSpec(StrictModel):
    """One parameter a scenario program accepts on its command line."""

    ns3: str = Field(description="Name on the ns-3 command line, e.g. simTime.")
    type: Literal["bool", "int", "float", "str"]
    default: ParamValue
    min: float | None = None
    max: float | None = None
    unit: str = ""
    description: str = ""


class ScenarioSpec(StrictModel):
    """configs/scenarios/<name>.yaml: an ns-3 program and its parameters."""

    schema_version: Literal[1]
    name: Slug
    description: str = ""
    program: str = Field(description="ns-3 program name, e.g. deltasim-scenario-a.")
    period_arg: str = Field(
        default="indicationPeriodicity",
        description="ns-3 argument (seconds) that receives episode.control_period_ms.",
    )
    params: dict[str, ParamSpec]
    fixed: dict[str, ParamValue] = Field(
        default_factory=dict,
        description="ns-3 arguments DeltaSim always sets (not user-editable).",
    )
    edge: ScenarioEdge | None = Field(
        default=None,
        description="Hosts the program can build for the edge (F2); used only by "
        "experiments with an edge section.",
    )


class ScenarioRef(StrictModel):
    ref: Slug
    params: dict[str, ParamValue] = Field(default_factory=dict)


# ---------------------------------------------------------------- plugins


class AgentSpec(StrictModel):
    """configs/agents/<name>.yaml."""

    schema_version: Literal[1]
    name: Slug
    kind: str = Field(description="Registered plugin name or 'module:Class'.")
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)


class DegradationSpec(StrictModel):
    """configs/degradations/<name>.yaml."""

    schema_version: Literal[1]
    name: Slug
    kind: str = Field(description="Registered plugin name or 'module:Class'.")
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    labels: dict[str, ParamValue] = Field(
        default_factory=dict,
        description="Free-form tags copied to the manifest, to group results in the analysis.",
    )


class PluginRef(StrictModel):
    """A plugin used by an experiment: a file reference plus overrides."""

    ref: Slug
    params: dict[str, Any] = Field(default_factory=dict)


PROFILE = "profile"
"""``decision_ms: profile``: Δ from the tokens of the agent's LLM calls (F3)."""


def _decision_ms(value: Any) -> float | str:
    """A number of ms >= 0, or ``profile``; one message for either."""
    if value == PROFILE:
        return PROFILE
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PydanticCustomError(
            "decision_ms", "Input should be a number of ms >= 0, or 'profile'"
        )
    if not math.isfinite(value) or value < 0:
        raise PydanticCustomError("decision_ms", "Input should be greater than or equal to 0")
    return float(value)


DecisionMs = Annotated[
    float | Literal["profile"], PlainValidator(_decision_ms, json_schema_input_type=float | str)
]


class AgentRef(PluginRef):
    """An agent used by an experiment, when it decides and where it runs (deltasim.timing)."""

    period_ms: Annotated[int, Field(gt=0)] | None = Field(
        default=None,
        description="Decision period: it decides on the first observation and then every "
        "period_ms. A multiple of episode.control_period_ms; default: every control period.",
    )
    decision_ms: DecisionMs = Field(
        default=0.0,
        description="Decision time Δ in simulated ms, added to the delay of every action "
        "it returns; a number of at most period_ms, or 'profile': the time of the tokens of "
        "its LLM calls on its llm_profile, plus the wait in the queue of the node it runs on.",
    )
    llm_profile: Slug | None = Field(
        default=None,
        description="configs/profiles/<name>.yaml of type llm, for decision_ms: profile.",
    )
    runs_on: str | None = Field(
        default=None,
        description="Where the agent runs with decision_ms: profile: 'device' (one instance "
        "per UE, for agents that decide per task) or a host of edge.hosts. Its inferences "
        "queue on that node with the tasks. Default: on no node (no queue).",
    )


class DegradationRef(PluginRef):
    """A degradation used by an experiment.

    ``name`` replaces the file's name in this experiment; it is needed to use
    the same file twice (names are unique within an experiment, because they
    seed each degradation's random draws and label its results). ``labels``
    are merged over the file's.
    """

    name: Slug | None = None
    labels: dict[str, ParamValue] = Field(default_factory=dict)


# ---------------------------------------------------------------- experiment


class EpisodeSpec(StrictModel):
    control_period_ms: Annotated[int, Field(gt=0, le=10_000)] = 100


class OutputSpec(StrictModel):
    root: Path = Path("runs")


class ReplaySpec(StrictModel):
    """Which earlier run the replay backend delivers again."""

    run: Path
    """A run directory written by ``deltasim run`` (it holds config.resolved.yaml),
    relative to the working directory."""


class Experiment(StrictModel):
    """configs/experiments/<name>.yaml, as written by the user."""

    schema_version: Literal[1]
    name: Slug
    description: str = ""
    backend: Literal["ns3", "replay"] = "ns3"
    replay: ReplaySpec | None = None
    scenario: ScenarioRef
    episode: EpisodeSpec = EpisodeSpec()
    agents: Annotated[list[AgentRef], Field(min_length=1)]
    degradations: list[DegradationRef] = Field(default_factory=list)
    edge: EdgeSpec | None = None
    llm: LlmSpec | None = None
    seeds: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1)]
    output: OutputSpec = OutputSpec()

    @field_validator("seeds")
    @classmethod
    def _unique_seeds(cls, seeds: list[int]) -> list[int]:
        if len(set(seeds)) != len(seeds):
            raise ValueError("seeds must be unique")
        return seeds


class ResolvedAgent(StrictModel):
    name: str
    kind: str
    params: dict[str, Any]
    period_ms: int
    decision_ms: float | Literal["profile"] = 0.0
    llm_profile: str | None = None
    runs_on: str | None = None


class ResolvedDegradation(StrictModel):
    name: str
    kind: str
    params: dict[str, Any]
    labels: dict[str, ParamValue] = Field(default_factory=dict)


class ResolvedReplay(StrictModel):
    """The recording a replay delivers, identified by the hash of its config."""

    run: Path
    config_sha256: str


class ResolvedExperiment(StrictModel):
    """Everything a run needs, after composition and defaults.

    This is what is written to config.resolved.yaml and hashed into the
    manifest's ``config_sha256``.
    """

    schema_version: Literal[1]
    name: str
    description: str
    backend: Literal["ns3", "replay"]
    replay: ResolvedReplay | None = None
    scenario_name: str
    program: str
    ns3_args: dict[str, ParamValue]
    control_period_ms: int
    sim_time_ms: int
    agents: list[ResolvedAgent]
    degradations: list[ResolvedDegradation] = Field(default_factory=list)
    edge: ResolvedEdge | None = None
    llm: ResolvedLlm | None = None
    seeds: list[int]
    output_root: Path

    @model_validator(mode="before")
    @classmethod
    def _agents_decide_every_period(cls, data: Any) -> Any:
        """An agent without ``period_ms`` decides every control period.

        config.resolved.yaml leaves the default out (see canonical_config),
        and so do files written before agents had a period.
        """
        if isinstance(data, dict) and isinstance(data.get("agents"), list):
            period = data.get("control_period_ms")
            agents = [
                {"period_ms": period, **a} if isinstance(a, dict) else a for a in data["agents"]
            ]
            data = {**data, "agents": agents}
        return data
