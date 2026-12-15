# SPDX-License-Identifier: GPL-2.0-or-later
"""Pydantic models for every YAML file under configs/.

Every model forbids unknown fields, so a typo fails before the simulation
starts, with the file and the key path in the message.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

SCHEMA_VERSION = 1

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=64)]
ParamValue = bool | int | float | str


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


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
    """An agent used by an experiment: a file reference plus overrides."""

    ref: Slug
    params: dict[str, Any] = Field(default_factory=dict)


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
    agents: Annotated[list[PluginRef], Field(min_length=1)]
    degradations: list[DegradationRef] = Field(default_factory=list)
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
    seeds: list[int]
    output_root: Path
