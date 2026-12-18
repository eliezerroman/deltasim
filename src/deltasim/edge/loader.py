# SPDX-License-Identifier: GPL-2.0-or-later
"""Load and check profiles (``configs/profiles/``) and task classes (``configs/task-classes/``).

Errors are :class:`~deltasim.config.ConfigError`, with the file and one line
per problem, like experiment files. ``deltasim validate`` also checks, inside
the repository, that every DOI is in ``docs/references.bib`` and that every
task class a measured profile names has its file.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from deltasim.config.loader import ConfigError, read_yaml
from deltasim.edge.compute import ceiling_warnings
from deltasim.edge.profiles import (
    DeviceProfile,
    MeasuredProfile,
    RadioProfile,
    TheoreticalProfile,
    fingerprint,
)
from deltasim.edge.sources import SOURCE_KINDS, bib_dois, unknown_dois
from deltasim.edge.tasks import TaskClass

M = TypeVar("M", bound=BaseModel)

PROFILES_DIR = "profiles"
TASK_CLASSES_DIR = "task-classes"


def load_task_class(path: Path) -> TaskClass:
    return _load(TaskClass, read_yaml(Path(path)), Path(path))


def load_profile(path: Path) -> DeviceProfile | RadioProfile:
    """A device profile (measured or theoretical) or a radio profile."""
    path = Path(path)
    data = read_yaml(path)
    kind = data.get("type")
    if kind == "radio":
        return _load(RadioProfile, data, path)
    if kind != "device":
        raise ConfigError(path, [f"type: must be device or radio, not {kind!r}"])
    mode = data.get("mode")
    if mode == "measured":
        return _load(MeasuredProfile, data, path)
    if mode == "theoretical":
        return _load(TheoreticalProfile, data, path)
    raise ConfigError(path, [f"mode: must be measured or theoretical, not {mode!r}"])


def load_device_profile(path: Path) -> DeviceProfile:
    profile = load_profile(path)
    if isinstance(profile, RadioProfile):
        raise ConfigError(Path(path), ["type: a device profile is needed here, not a radio one"])
    return profile


def load_radio_profile(path: Path) -> RadioProfile:
    profile = load_profile(path)
    if not isinstance(profile, RadioProfile):
        raise ConfigError(Path(path), ["type: a radio profile is needed here, not a device one"])
    return profile


def edge_file_kind(path: Path) -> str | None:
    """'profile' or 'task-class' from the file's folder, or None for other configs."""
    parent = Path(path).resolve().parent.name
    return {PROFILES_DIR: "profile", TASK_CLASSES_DIR: "task-class"}.get(parent)


@dataclass
class EdgeFileCheck:
    model: BaseModel
    summary: str
    warnings: list[str] = field(default_factory=list)


def check_edge_file(
    path: Path, configs_dir: Path | None = None, bib: Path | None = None
) -> EdgeFileCheck:
    """Load a profile or task class and run the checks across files.

    ``configs_dir`` (default: the folder above the file's) holds the task
    classes a measured profile names. ``bib``, when given, must have every DOI.
    """
    path = Path(path)
    configs_dir = configs_dir or path.resolve().parent.parent
    kind = edge_file_kind(path)
    model: BaseModel
    if kind == "profile":
        model = load_profile(path)
    elif kind == "task-class":
        model = load_task_class(path)
    else:
        raise ValueError(f"{path} is not in a {PROFILES_DIR}/ or {TASK_CLASSES_DIR}/ folder")

    problems = unknown_dois(model, bib_dois(bib)) if bib is not None else []
    if isinstance(model, MeasuredProfile):
        for name in model.task_classes:
            file = configs_dir / TASK_CLASSES_DIR / f"{name}.yaml"
            if not file.is_file():
                problems.append(f"task_classes.{name}: there is no task class file {file}")
            else:
                load_task_class(file)  # its own errors name its own file
    if problems:
        raise ConfigError(path, problems)

    warnings = ceiling_warnings(model) if isinstance(model, DeviceProfile) else []
    return EdgeFileCheck(
        model, f"{_describe(model)}, fingerprint {fingerprint(model)[:12]}", warnings
    )


def _describe(model: BaseModel) -> str:
    if isinstance(model, MeasuredProfile):
        return (
            f"measured device profile, {len(model.task_classes)} task class(es),"
            f" {model.slots} slot(s)"
        )
    if isinstance(model, TheoreticalProfile):
        power = "CMOS power" if model.kappa is not None else "linear power"
        return (
            f"theoretical device profile, {model.cores.value} cores at"
            f" {model.freq_hz.value / 1e9:g} GHz, {model.slots} slot(s), {power}"
        )
    if isinstance(model, RadioProfile):
        return "radio profile"
    assert isinstance(model, TaskClass)
    return (
        f"task class, W = {model.work.value:g} {model.work.unit},"
        f" {model.d_in_bytes.value} B in, {model.d_out_bytes.value} B out"
    )


# ---------------------------------------------------------------- errors


def _load(model: type[M], data: dict[str, Any], path: Path) -> M:
    try:
        loaded = model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(path, _explain(exc, model)) from None
    name = getattr(loaded, "name", path.stem)
    if name != path.stem:
        raise ConfigError(
            path, [f"name: '{name}' differs from the file name; files are found by name"]
        )
    return loaded


def _explain(exc: ValidationError, model: type[BaseModel]) -> list[str]:
    problems = []
    for err in exc.errors():
        loc = _plain_loc(err["loc"])
        where = ".".join(str(part) for part in loc)
        kind, msg = err["type"], err["msg"].removeprefix("Value error, ")
        if kind in ("bare_value", "no_source"):
            problems.append(f"{where} {msg}")
        elif (
            kind == "missing"
            and len(loc) == 3
            and loc[0] == "task_classes"
            and loc[2] == "exec_time_ms"
        ):
            problems.append(
                f"task class '{loc[1]}' has no exec_time_ms. Add it under task_classes,"
                " or use mode: theoretical with freq_hz and kappa or max_power_w"
            )
        elif kind == "string_pattern_mismatch" and loc and loc[-1] == "doi":
            problems.append(
                f"{where}: {err['input']!r} is not a DOI; write it as 10.xxxx/...,"
                " without https://doi.org/"
            )
        else:
            if kind == "extra_forbidden" and len(loc) == 1:
                close = difflib.get_close_matches(str(loc[0]), model.model_fields, n=1)
                if close:
                    msg += f"; did you mean '{close[0]}'?"
            problems.append(f"{where or '(top level)'}: {msg}")
    return problems


def _plain_loc(loc: tuple[int | str, ...]) -> tuple[int | str, ...]:
    """Drop the union tag pydantic puts after 'source' (source.doi.where -> source.where)."""
    out: list[int | str] = []
    for i, part in enumerate(loc):
        if i and loc[i - 1] == "source" and part in SOURCE_KINDS and i + 1 < len(loc):
            continue
        out.append(part)
    return tuple(out)
