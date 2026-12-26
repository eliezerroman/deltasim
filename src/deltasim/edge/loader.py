# SPDX-License-Identifier: GPL-2.0-or-later
"""Load and check profiles (``configs/profiles/``) and task classes (``configs/task-classes/``).

Errors are :class:`~deltasim.config.ConfigError`, with the file and one line
per problem, like experiment files. ``deltasim validate`` also checks, inside
the repository, that every DOI is in ``docs/references.bib``, that every
study value is the one of its file, that every task class a measured profile
names has its file, and that an LLM profile's device and model exist.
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
    LlmProfile,
    MeasuredLlmProfile,
    MeasuredProfile,
    RadioProfile,
    TheoreticalLlmProfile,
    TheoreticalProfile,
    fingerprint,
)
from deltasim.edge.sources import SOURCE_KINDS, bib_dois, study_problems, unknown_dois
from deltasim.edge.tasks import TaskClass

M = TypeVar("M", bound=BaseModel)

PROFILES_DIR = "profiles"
TASK_CLASSES_DIR = "task-classes"


def load_task_class(path: Path) -> TaskClass:
    return _load(TaskClass, read_yaml(Path(path)), Path(path))


def load_profile(path: Path) -> DeviceProfile | RadioProfile | LlmProfile:
    """A device profile, a radio profile or an LLM profile (measured or theoretical)."""
    path = Path(path)
    data = read_yaml(path)
    kind = data.get("type")
    if kind == "radio":
        return _load(RadioProfile, data, path)
    modes: dict[str, tuple[type[BaseModel], type[BaseModel]]] = {
        "device": (MeasuredProfile, TheoreticalProfile),
        "llm": (MeasuredLlmProfile, TheoreticalLlmProfile),
    }
    if kind not in modes:
        raise ConfigError(path, [f"type: must be device, radio or llm, not {kind!r}"])
    mode = data.get("mode")
    measured, theoretical = modes[kind]
    if mode == "measured":
        return _load(measured, data, path)  # type: ignore[return-value]
    if mode == "theoretical":
        return _load(theoretical, data, path)  # type: ignore[return-value]
    raise ConfigError(path, [f"mode: must be measured or theoretical, not {mode!r}"])


def _kind(profile: BaseModel) -> str:
    """'a radio', 'an LLM' or 'a device': for 'not ... one'."""
    if isinstance(profile, RadioProfile):
        return "a radio"
    return "an LLM" if isinstance(profile, LlmProfile) else "a device"


def load_device_profile(path: Path) -> DeviceProfile:
    profile = load_profile(path)
    if not isinstance(profile, DeviceProfile):
        raise ConfigError(
            Path(path), [f"type: a device profile is needed here, not {_kind(profile)} one"]
        )
    return profile


def load_radio_profile(path: Path) -> RadioProfile:
    profile = load_profile(path)
    if not isinstance(profile, RadioProfile):
        raise ConfigError(
            Path(path), [f"type: a radio profile is needed here, not {_kind(profile)} one"]
        )
    return profile


def load_llm_profile(path: Path) -> LlmProfile:
    profile = load_profile(path)
    if not isinstance(profile, LlmProfile):
        raise ConfigError(
            Path(path), [f"type: an LLM profile is needed here, not {_kind(profile)} one"]
        )
    return profile


def registry_size(data_dir: Path, file: str) -> tuple[int | None, str | None]:
    """(size, problem): the registry entry's size in bytes, or why it cannot be read."""
    from deltasim.data import REGISTRY, DataError, load_registry

    try:
        registry = load_registry(data_dir)
    except DataError as exc:
        return None, str(exc)
    entry = registry.get(file)
    if entry is None:
        close = difflib.get_close_matches(file, registry, n=1)
        hint = f"; did you mean '{close[0]}'?" if close else ""
        return None, f"'{file}' is not an entry of {data_dir / REGISTRY}{hint}"
    return entry.size, None


def llm_profile_device(
    profile: LlmProfile, configs_dir: Path, problems: list[str]
) -> DeviceProfile | None:
    """The device profile an LLM profile names, from ``configs_dir``/profiles."""
    file = configs_dir / PROFILES_DIR / f"{profile.device}.yaml"
    if not file.is_file():
        problems.append(f"device: there is no device profile file {file}")
        return None
    return load_device_profile(file)  # its own errors name its own file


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
    path: Path,
    configs_dir: Path | None = None,
    bib: Path | None = None,
    root: Path | None = None,
) -> EdgeFileCheck:
    """Load a profile or task class and run the checks across files.

    ``configs_dir`` (default: the folder above the file's) holds the task
    classes a measured profile names and the device of an LLM profile; the
    data registry is in ``data/`` next to it. ``bib``, when given, must have
    every DOI; ``root``, when given, is the repository that holds the study
    files the values cite.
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
    if root is not None:
        problems += study_problems(model, root)
    llm_check: tuple[DeviceProfile, int | None] | None = None
    if isinstance(model, LlmProfile):
        from deltasim.edge.inference import llm_profile_problems

        device = llm_profile_device(model, configs_dir, problems)
        size, problem = registry_size(configs_dir.parent / "data", model.model.file)
        if problem:
            problems.append(f"model.file: {problem}")
        elif device is not None:
            problems += llm_profile_problems(model, device, size)
            llm_check = device, size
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
    summary = _describe_llm(model, *llm_check) if llm_check else _describe(model)
    return EdgeFileCheck(model, f"{summary}, fingerprint {fingerprint(model)[:12]}", warnings)


EXAMPLE_CALL = (400, 50)
"""(n_in, n_out) of the call ``deltasim validate`` times with an LLM profile."""


def _describe_llm(profile: BaseModel, device: DeviceProfile, size: int | None) -> str:
    from deltasim.edge.inference import inference_cost, model_bytes, rates

    assert isinstance(profile, LlmProfile)
    weights = model_bytes(profile, size)
    t0_s, prefill, decode = rates(profile, weights)
    cost = inference_cost(profile, device, [EXAMPLE_CALL], weights)
    fitted = ""
    if isinstance(profile, MeasuredLlmProfile):
        ranges = [
            f"{lo}-{hi} tokens {side}"
            for side, bounds in (("in", profile.fitted_n_in), ("out", profile.fitted_n_out))
            if bounds is not None
            for lo, hi in [bounds]
        ]
        fitted = f", fitted on {' and '.join(ranges)}" if ranges else ""
    return (
        f"{profile.mode} LLM profile of {profile.model.file} on {device.name}: t_0 "
        f"{t0_s * 1000:g} ms, prefill {prefill:.4g} tokens/s, decode {decode:.4g} tokens/s"
        f"{fitted}; a call of {EXAMPLE_CALL[0]} tokens in and {EXAMPLE_CALL[1]} out takes "
        f"{cost.exec_ns / 1e9:.3g} s at {cost.task_power_w:.3g} W above idle"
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
