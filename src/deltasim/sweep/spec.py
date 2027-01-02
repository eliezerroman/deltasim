# SPDX-License-Identifier: GPL-2.0-or-later
"""The sweep file and the runs it describes.

A sweep file, configs/sweeps/<name>.yaml::

    schema_version: 1
    name: cell-radius
    experiment: configs/experiments/f2-fixed-placement.yaml
    set:                                  # every run
      scenario.params.sim_time_s: 10
    factors:                              # every combination of their levels
      scenario.params.cell_radius_m: [100, 200, 400]
    seeds: [1, 2, 3, 4]

Keys are those of ``deltasim run --set``, and values are YAML. The runs are
every variant (``variants``, or the experiment alone), times every
combination of the factors' levels (``design: full``), times every seed. A
point is a variant with one level of each factor; a run is one point on one
seed. Each point is named after its variant and levels (:func:`point_names`),
so adding a level or a seed later keeps the names of the runs already made.

Every run is resolved (:func:`plan`) before the first one starts, so a key
that no experiment has fails at once, with the point it belongs to.
"""

from __future__ import annotations

import hashlib
import itertools
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

import yaml
from pydantic import ConfigDict, Field, ValidationError, model_validator

from deltasim.config.base import Slug, StrictModel
from deltasim.config.loader import ConfigError, explain_errors, load_experiment, read_yaml
from deltasim.config.schema import ResolvedExperiment
from deltasim.outputs.manifest import config_sha256

SWEEP_SCHEMA_VERSION = 1
RESERVED_KEYS = ("seeds", "output")
"""Keys a sweep sets itself: each run's seed and its folder."""
BASE_POINT = "base"
"""The name of the one point of a sweep with neither variants nor factors."""
MAX_NAME = 100
"""Longer point names keep their first characters and end in a short hash."""
_UNSAFE = re.compile(r"[^A-Za-z0-9._+-]+")
_KEY = re.compile(r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*$")


class SweepError(ValueError):
    """A problem with a sweep file, its runs or its folder."""


class Variant(StrictModel):
    """A named group of changes, crossed with the factors."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    experiment: Path | None = Field(
        default=None,
        description="Its own experiment file, relative to the working directory; "
        "the sweep's `experiment` if not given.",
    )
    overrides: dict[str, Any] = Field(
        default_factory=dict,
        alias="set",
        description="Changes for the runs of this variant, after the sweep's `set`.",
    )


class SweepOutput(StrictModel):
    root: Path = Field(
        default=Path("runs/sweeps"),
        description="The sweep's folder is `<root>/<name>/`; `deltasim sweep --output-root` "
        "replaces it.",
    )


class SweepFile(StrictModel):
    """configs/sweeps/<name>.yaml, as written by the user."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    schema_version: Literal[1] = Field(description="Always 1.")
    name: Slug = Field(description="The name of the sweep's folder.")
    description: str = Field(default="", description="One line on what the sweep measures.")
    experiment: Path | None = Field(
        default=None,
        description="The experiment file every run starts from, relative to the working "
        "directory (as for `deltasim run`). Needed unless every variant names its own.",
    )
    overrides: dict[str, Any] = Field(
        default_factory=dict,
        alias="set",
        description="Changes for every run, as `deltasim run --set`: `key.path: value`.",
    )
    factors: dict[str, Annotated[list[Any], Field(min_length=1)]] = Field(
        default_factory=dict,
        description="Each factor's key and its levels. The runs cover every combination.",
    )
    variants: dict[Slug, Variant] = Field(
        default_factory=dict,
        description="Named groups of changes, each crossed with the factors: for "
        "configurations that are not a grid.",
    )
    design: Literal["full"] = Field(
        default="full", description="`full`: every combination of the levels (a full factorial)."
    )
    seeds: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1)] = Field(
        description="The seeds every point runs on."
    )
    output: SweepOutput = Field(default=SweepOutput(), description="Where the sweep's folder goes.")

    @model_validator(mode="after")
    def _check(self) -> SweepFile:
        problems = []
        if len(set(self.seeds)) != len(self.seeds):
            problems.append("seeds must be unique")
        if self.experiment is None:
            missing = [name for name, v in self.variants.items() if v.experiment is None]
            if not self.variants or missing:
                problems.append(
                    "experiment: needed, unless every variant names its own"
                    + (f" (not: {', '.join(missing)})" if self.variants else "")
                )
        groups = [("set", self.overrides), ("factors", self.factors)] + [
            (f"variants.{name}.set", v.overrides) for name, v in self.variants.items()
        ]
        for where, keys in groups:
            problems += [f"{where}: {p}" for key in keys for p in key_problems(key)]
        for key in self.factors:
            clash = [where for where, keys in groups if where != "factors" and key in keys]
            if clash:
                problems.append(f"factors: {key} is also in {', '.join(clash)}; keep it in one")
            # the levels go after the set: a level of a.b would undo a set of a.b.c
            inside = [
                f"{k} of {where}"
                for where, keys in groups
                if where != "factors"
                for k in keys
                if k.startswith(key + ".")
            ]
            if inside:
                problems.append(
                    f"factors: each level of {key} replaces all of it, so it would undo "
                    f"{', '.join(inside)}; put that change in the levels"
                )
        for key, levels in self.factors.items():
            texts = [override_value(level) for level in levels]
            twice = sorted({t for t in texts if texts.count(t) > 1})
            if twice:
                problems.append(f"factors: {key} has the level {', '.join(twice)} twice")
        for where, values in groups:
            for key, value in _values(where, values):
                if yaml.safe_load(override_value(value)) != value:
                    problems.append(f"{where}: the value of {key} does not survive YAML")
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _values(where: str, values: Mapping[str, Any]) -> Iterable[tuple[str, Any]]:
    for key, value in values.items():
        if where == "factors":
            yield from ((key, level) for level in value)
        else:
            yield key, value


def count(n: int, thing: str = "run") -> str:
    """``1 run``, ``2 runs``."""
    return f"{n} {thing}" + ("" if n == 1 else "s")


def key_problems(key: str) -> list[str]:
    """Why ``key`` cannot be a key of a sweep, or nothing."""
    if not _KEY.match(key):
        return [f"'{key}' is not a key path like scenario.params.sim_time_s"]
    if key.split(".")[0] in RESERVED_KEYS:
        return [f"{key}: the sweep sets {key.split('.')[0]} itself"]
    return []


def override_value(value: Any) -> str:
    """``value`` as the text after ``=`` of a ``--set``, on one line (YAML flow style)."""
    text: str = yaml.safe_dump(value, default_flow_style=True, width=1_000_000, sort_keys=False)
    if text.endswith("\n...\n"):  # a plain scalar ends the document
        text = text[: -len("\n...\n")]
    return text.strip()


def read_sweep(path: Path) -> SweepFile:
    """The sweep file at ``path``, validated, or :class:`ConfigError`."""
    try:
        return SweepFile.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise ConfigError(path, explain_errors(exc, SweepFile)) from None


@dataclass(frozen=True)
class SweepRun:
    """One point of a sweep on one seed."""

    point: str
    variant: str | None
    levels: tuple[tuple[str, str], ...]
    """Each factor's key and its level, as override text."""
    seed: int
    experiment: Path
    overrides: tuple[str, ...]
    """The ``--set`` items of the run, seed and folder excluded."""

    @property
    def dir(self) -> PurePosixPath:
        """The run's folder in the sweep's folder: ``<point>/s<seed>``."""
        return PurePosixPath(self.point, f"s{self.seed}")

    @property
    def run_overrides(self) -> tuple[str, ...]:
        """Its ``--set`` items, with the seed."""
        return (*self.overrides, f"seeds=[{self.seed}]")


def short_keys(keys: Sequence[str]) -> dict[str, str]:
    """Each key's last part (``cell_radius_m``), or the whole key where two share it."""
    last = [key.rsplit(".", 1)[-1] for key in keys]
    return {
        key: (short if last.count(short) == 1 else key)
        for key, short in zip(keys, last, strict=True)
    }


def point_names(points: Sequence[tuple[str | None, tuple[tuple[str, str], ...]]]) -> list[str]:
    """A folder name for each (variant, levels): ``<variant>,<key>=<level>,...``.

    Keys are shortened (:func:`short_keys`) and characters other than
    letters, digits and ``._+-`` become ``_``. A name longer than
    :data:`MAX_NAME`, or one that two points would share, ends in a hash of
    its variant and levels instead.
    """
    keys = list(dict.fromkeys(key for _, levels in points for key, _ in levels))
    short = short_keys(keys)
    names = []
    for variant, levels in points:
        parts = ([variant] if variant else []) + [
            f"{short[key]}={_UNSAFE.sub('_', text.replace(' ', ''))}" for key, text in levels
        ]
        names.append(",".join(parts) or BASE_POINT)
    shared = {name for name in names if names.count(name) > 1}
    for i, (name, point) in enumerate(zip(names, points, strict=True)):
        if len(name) > MAX_NAME or name in shared:
            digest = hashlib.sha256(repr(point).encode()).hexdigest()[:8]
            names[i] = f"{name[: MAX_NAME - 9]}-{digest}"
    return names


def expand(sweep: SweepFile, extra: Sequence[str] = ()) -> list[SweepRun]:
    """Every run of ``sweep``, point by point, each point's seeds in order.

    ``extra`` are ``--set`` items for every run, after the file's; they may
    not change a factor, the seeds or the folders.
    """
    problems = []
    for item in extra:
        key, sep, _ = item.partition("=")
        if not sep:
            problems.append(f"--set {item}: must look like key.path=value")
        elif key in sweep.factors:
            problems.append(f"--set {item}: {key} is a factor of the sweep; change its levels")
        elif under := [f for f in sweep.factors if f.startswith(key + ".")]:
            problems.append(f"--set {item}: it would replace the factor {', '.join(under)}")
        else:
            problems += [f"--set {item}: {p}" for p in key_problems(key)]
    if problems:
        raise SweepError("; ".join(problems))
    common = [f"{key}={override_value(value)}" for key, value in sweep.overrides.items()]
    variants: list[tuple[str | None, Variant]] = list(sweep.variants.items()) or [(None, Variant())]
    grid = list(
        itertools.product(
            *(
                [(key, override_value(level)) for level in levels]
                for key, levels in sweep.factors.items()
            )
        )
    )
    points = [(name, levels) for name, _ in variants for levels in grid]
    names = iter(point_names(points))
    runs = []
    for name, variant in variants:
        experiment = variant.experiment or sweep.experiment
        assert experiment is not None  # SweepFile checked it
        own = [f"{key}={override_value(value)}" for key, value in variant.overrides.items()]
        for levels in grid:
            point = next(names)
            overrides = (*common, *own, *(f"{k}={v}" for k, v in levels), *extra)
            runs += [
                SweepRun(point, name, tuple(levels), seed, experiment, overrides)
                for seed in sweep.seeds
            ]
    return runs


@dataclass(frozen=True)
class PlannedRun:
    """A run, resolved as ``deltasim run`` will resolve it, and its config hash."""

    run: SweepRun
    resolved: ResolvedExperiment
    config_sha256: str


def plan(runs: Sequence[SweepRun], configs_dir: Path | None = None) -> list[PlannedRun]:
    """Resolve every run as ``deltasim run`` will, or raise :class:`SweepError`.

    Two runs with the same configuration are an error too, such as two
    variants that change nothing.
    """
    planned = []
    seen: dict[str, SweepRun] = {}
    for run in runs:
        try:
            resolved = load_experiment(run.experiment, run.run_overrides, configs_dir)
        except ConfigError as exc:
            raise SweepError(f"point {run.point}, seed {run.seed}: {exc}") from None
        digest = config_sha256(resolved)
        if digest in seen:
            raise SweepError(
                f"points {seen[digest].point} and {run.point} give the same configuration "
                f"(seed {run.seed}): they would be the same run twice; keep one"
            )
        seen[digest] = run
        planned.append(PlannedRun(run, resolved, digest))
    return planned


def sweep_record(
    sweep: SweepFile, path: Path, extra: Sequence[str], planned: Sequence[PlannedRun]
) -> dict[str, Any]:
    """sweep.json: the file, its factors and every run, for ``deltasim collect``."""
    return {
        "schema_version": SWEEP_SCHEMA_VERSION,
        "name": sweep.name,
        "file": str(path),
        "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "set": list(extra),
        "design": sweep.design,
        "factors": list(sweep.factors),
        "variants": list(sweep.variants),
        "seeds": sweep.seeds,
        "runs": [
            {
                "point": p.run.point,
                "variant": p.run.variant,
                "levels": dict(p.run.levels),
                "seed": p.run.seed,
                "dir": str(p.run.dir),
                "experiment": str(p.run.experiment),
                "config_sha256": p.config_sha256,
            }
            for p in planned
        ],
    }
