# SPDX-License-Identifier: GPL-2.0-or-later
"""Values with a source: every number in a profile or task class says where it comes from.

A number is written as ``{value: ..., source: ...}``; the unit is in the key
name (``idle_power_w``, ``exec_time_ms``). A source is one of:

- ``{doi: 10.xxxx/..., where: "Table 4"}``: a paper, and the place in it;
- ``{datasheet: <URL or title>, where: "..."}``: a specification;
- ``{hypothesis: "<why this value>"}``: a choice of the profile's author;
- ``{derived: "<the computation>"}``: worked out from other values;
- ``{study: <JSON file in the repository>, where: <JSON pointer>}``: a value
  measured or fitted by a study of the repository, such as the F3 spike's
  ``studies/f3-spike/results/author-machine/fit-128-512.json`` at
  ``/qwen3-1.7b/r_p`` (RFC 6901: ``/`` between keys).

``doi``, ``datasheet`` and ``study`` take an optional ``note`` (for example,
"secondary source"). A value with no source is refused, and so is a DOI that
``docs/references.bib`` does not have, or a study value that differs from the
file's, when the file is checked inside the repository (ADR-0002, decisions
4 and 9; ADR-0003).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, Generic, TypeVar

from pydantic import BaseModel, Discriminator, Field, StringConstraints, Tag, model_validator
from pydantic_core import PydanticCustomError

from deltasim.config.base import StrictModel

T = TypeVar("T")

Doi = Annotated[str, StringConstraints(pattern=r"^10\.\d{4,9}/\S+$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

SOURCE_KINDS = ("doi", "datasheet", "hypothesis", "derived", "study")
SOURCE_HELP = "{doi, where}, {datasheet, where}, {hypothesis}, {derived} or {study, where}"
STUDY_TOLERANCE = 1e-3
"""A study value may be rounded: it must be within 0.1 % of the file's."""
JsonPointer = Annotated[str, StringConstraints(pattern=r"^(/[^/]*)+$")]


class DoiSource(StrictModel):
    """A paper: its DOI and the place of the number in it."""

    doi: Doi
    where: Text
    note: str = ""


class DatasheetSource(StrictModel):
    """A specification: a URL or document title, and the place in it."""

    datasheet: Text
    where: Text
    note: str = ""


class HypothesisSource(StrictModel):
    """A value chosen by the profile's author, with the reason."""

    hypothesis: Text


class DerivedSource(StrictModel):
    """A value computed from other values, with the computation."""

    derived: Text


class StudySource(StrictModel):
    """A value in a JSON file of a study in the repository, at a JSON pointer."""

    study: Text = Field(description="Path of the JSON file, from the repository's root.")
    where: JsonPointer = Field(description="RFC 6901 pointer, e.g. /qwen3-1.7b/r_p.")
    note: str = ""


def _source_kind(data: Any) -> str | None:
    if isinstance(data, dict):
        found = [k for k in SOURCE_KINDS if k in data]
        return found[0] if len(found) == 1 else None
    for kind, model in _KIND_MODELS.items():
        if isinstance(data, model):
            return kind
    return None


_KIND_MODELS: dict[str, type[StrictModel]] = {
    "doi": DoiSource,
    "datasheet": DatasheetSource,
    "hypothesis": HypothesisSource,
    "derived": DerivedSource,
    "study": StudySource,
}

Source = Annotated[
    Annotated[DoiSource, Tag("doi")]
    | Annotated[DatasheetSource, Tag("datasheet")]
    | Annotated[HypothesisSource, Tag("hypothesis")]
    | Annotated[DerivedSource, Tag("derived")]
    | Annotated[StudySource, Tag("study")],
    Discriminator(
        _source_kind,
        custom_error_type="source_kind",
        custom_error_message=f"a source is exactly one of {SOURCE_HELP}",
        custom_error_context={},
    ),
]

Positive = Annotated[float, Field(gt=0)]
NonNegative = Annotated[float, Field(ge=0)]
PositiveInt = Annotated[int, Field(gt=0)]
Fraction = Annotated[float, Field(ge=0, le=1)]


class Sourced(StrictModel, Generic[T]):
    """A number and where it comes from."""

    value: T
    source: Source

    @model_validator(mode="before")
    @classmethod
    def _needs_a_source(cls, data: Any) -> Any:
        if isinstance(data, BaseModel):
            return data
        if not isinstance(data, dict):
            raise PydanticCustomError(
                "bare_value",
                "is a bare value; write {value: {given}, source: ...}",
                {"given": data},
            )
        if "source" not in data:
            raise PydanticCustomError("no_source", f"has no source: add {SOURCE_HELP}")
        return data


# ---------------------------------------------------------------- DOIs


def iter_sources(model: BaseModel, prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Every source in a model, with the dotted path of its value."""
    for path, sourced in iter_sourced(model, prefix):
        yield path, sourced.source


def iter_sourced(model: BaseModel, prefix: str = "") -> Iterator[tuple[str, Sourced[Any]]]:
    """Every value with a source in a model, with its dotted path."""
    for name in type(model).model_fields:
        yield from _walk(getattr(model, name), f"{prefix}{name}")


def _walk(item: Any, path: str) -> Iterator[tuple[str, Sourced[Any]]]:
    if isinstance(item, Sourced):
        yield path, item
        return
    if isinstance(item, BaseModel):
        yield from iter_sourced(item, f"{path}.")
    elif isinstance(item, dict):
        for key, value in item.items():
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(item, list | tuple):
        for i, value in enumerate(item):
            yield from _walk(value, f"{path}.{i}")


_BIB_DOI = re.compile(r"^\s*doi\s*=\s*[{\"]\s*([^}\"\s]+)\s*[}\"]", re.IGNORECASE | re.MULTILINE)


def bib_dois(bib: Path) -> set[str]:
    """The DOIs of a BibTeX file, in lower case (DOIs ignore case)."""
    return {m.group(1).lower() for m in _BIB_DOI.finditer(bib.read_text(encoding="utf-8"))}


def unknown_dois(model: BaseModel, known: set[str]) -> list[str]:
    """One problem for each DOI cited in the model that ``known`` does not have."""
    problems = []
    for path, source in iter_sources(model):
        if isinstance(source, DoiSource) and source.doi.lower() not in known:
            problems.append(
                f"{path}: DOI {source.doi} is not in docs/references.bib;"
                " add its BibTeX entry there (checked against Crossref)"
            )
    return problems


# ---------------------------------------------------------------- studies


def study_problems(model: BaseModel, root: Path) -> list[str]:
    """One problem for each study value that its file, under ``root``, does not hold.

    The value must be a number within 0.1 % of the file's (it may be rounded).
    """
    problems = []
    files: dict[Path, Any] = {}
    for path, sourced in iter_sourced(model):
        source = sourced.source
        if not isinstance(source, StudySource):
            continue
        file = root / source.study
        where = f"{path}: study {source.study}"
        if file not in files:
            try:
                files[file] = json.loads(file.read_text(encoding="utf-8"))
            except FileNotFoundError:
                files[file] = None
            except ValueError as exc:
                problems.append(f"{where} is not JSON: {exc}")
                files[file] = None
                continue
        data = files[file]
        if data is None:
            if not file.is_file():
                problems.append(f"{where} is not a file under {root}")
            continue
        found = _pointer(data, source.where)
        if found is None or isinstance(found, bool) or not isinstance(found, int | float):
            problems.append(f"{where} has no number at {source.where}")
            continue
        value = sourced.value
        if not math.isclose(value, found, rel_tol=STUDY_TOLERANCE, abs_tol=0.0):
            problems.append(
                f"{path}: {value!r} is not the value of {source.study} at {source.where}"
                f" ({found!r}); copy it again from the study"
            )
    return problems


def _pointer(data: Any, pointer: str) -> Any:
    """The item of ``data`` at an RFC 6901 pointer, or None."""
    for raw in pointer.split("/")[1:]:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict) and key in data:
            data = data[key]
        elif isinstance(data, list) and key.isdigit() and int(key) < len(data):
            data = data[int(key)]
        else:
            return None
    return data
