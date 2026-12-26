# SPDX-License-Identifier: GPL-2.0-or-later
"""Every number in a profile or task class has a source, and every DOI is in the bibliography."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.config import ConfigError
from deltasim.edge.loader import check_edge_file, load_profile
from deltasim.edge.sources import (
    DatasheetSource,
    DerivedSource,
    DoiSource,
    HypothesisSource,
    Sourced,
    StudySource,
    bib_dois,
    iter_sources,
    unknown_dois,
)
from tests.conftest import CONFIGS, REPO
from tests.unit.edge_helpers import measured_data, write_config

BIB = REPO / "docs" / "references.bib"


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ({"doi": "10.1145/2307636.2307658", "where": "Table 4"}, DoiSource),
        ({"datasheet": "https://example.org/spec", "where": "p. 2", "note": "x"}, DatasheetSource),
        ({"hypothesis": "a round number"}, HypothesisSource),
        ({"derived": "224 x 224 x 3"}, DerivedSource),
        ({"study": "studies/x/fit.json", "where": "/model/r_p"}, StudySource),
    ],
)
def test_the_five_kinds_of_source(source: dict[str, str], kind: type) -> None:
    value = Sourced[float].model_validate({"value": 1.5, "source": source})
    assert value.value == 1.5
    assert isinstance(value.source, kind)


def _problems(tmp_path: Path, **changes: object) -> list[str]:
    data = measured_data()
    data.update(changes)
    with pytest.raises(ConfigError) as err:
        load_profile(write_config(tmp_path, "profiles", data))
    return err.value.problems


def test_a_value_without_a_source_is_refused(tmp_path: Path) -> None:
    assert _problems(tmp_path, idle_power_w={"value": 1.0}) == [
        "idle_power_w has no source: add {doi, where}, {datasheet, where}, {hypothesis},"
        " {derived} or {study, where}"
    ]


def test_a_bare_number_is_refused(tmp_path: Path) -> None:
    assert _problems(tmp_path, idle_power_w=1.0) == [
        "idle_power_w is a bare value; write {value: 1.0, source: ...}"
    ]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ({"bogus": "x"}, "idle_power_w.source: a source is exactly one of"),
        ({"hypothesis": "x", "derived": "y"}, "idle_power_w.source: a source is exactly one of"),
        ({"doi": "10.1109/IC2E52221.2021.00016"}, "idle_power_w.source.where: Field required"),
        ({"hypothesis": "  "}, "idle_power_w.source.hypothesis: String should have at least"),
        (
            {"doi": "https://doi.org/10.1109/X", "where": "Table 1"},
            "idle_power_w.source.doi: 'https://doi.org/10.1109/X' is not a DOI",
        ),
    ],
)
def test_bad_sources_are_explained(tmp_path: Path, source: dict[str, str], expected: str) -> None:
    problems = _problems(tmp_path, idle_power_w={"value": 1.0, "source": source})
    assert len(problems) == 1
    assert problems[0].startswith(expected)


def test_a_doi_missing_from_the_bibliography_is_refused(tmp_path: Path) -> None:
    data = measured_data()
    data["idle_power_w"] = {"value": 1.0, "source": {"doi": "10.9999/not.cited", "where": "p. 1"}}
    path = write_config(tmp_path, "profiles", data)
    (tmp_path / "task-classes").mkdir()
    (tmp_path / "task-classes" / "job.yaml").write_text(
        (CONFIGS / "task-classes" / "mobilenetv2-224.yaml")
        .read_text()
        .replace("name: mobilenetv2-224", "name: job")
    )
    with pytest.raises(ConfigError) as err:
        check_edge_file(path, bib=BIB)
    assert err.value.problems == [
        "idle_power_w: DOI 10.9999/not.cited is not in docs/references.bib;"
        " add its BibTeX entry there (checked against Crossref)"
    ]
    check_edge_file(path)  # without a bibliography the DOI is not checked


def test_dois_ignore_case() -> None:
    profile = load_profile(CONFIGS / "profiles" / "jetson-nano-tensorrt.yaml")
    known = {doi.upper() for doi in bib_dois(BIB)}
    assert unknown_dois(profile, {d.lower() for d in known}) == []


def test_every_doi_of_the_library_is_in_the_bibliography() -> None:
    known = bib_dois(BIB)
    files = sorted((CONFIGS / "profiles").glob("*.yaml"))
    assert len(files) >= 12
    cited = set()
    for path in files:
        profile = load_profile(path)
        assert unknown_dois(profile, known) == [], path
        cited |= {s.doi for _, s in iter_sources(profile) if isinstance(s, DoiSource)}
    assert "10.1109/IC2E52221.2021.00016" in cited  # DeepEdgeBench
    assert "10.1145/3452296.3472923" in cited  # Narayanan et al. 2021
