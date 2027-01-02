# SPDX-License-Identifier: GPL-2.0-or-later
"""The sweep file: its checks, its runs and their folder names."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from deltasim.config import ConfigError
from deltasim.sweep.spec import (
    MAX_NAME,
    SweepError,
    SweepFile,
    expand,
    override_value,
    plan,
    point_names,
    read_sweep,
    short_keys,
)
from tests.conftest import CONFIGS, REPO

F0 = str(CONFIGS / "experiments" / "f0-noop.yaml")


def sweep(**fields: Any) -> SweepFile:
    data: dict[str, Any] = {"schema_version": 1, "name": "s", "experiment": F0, "seeds": [1]}
    return SweepFile.model_validate(data | fields)


def problems(**fields: Any) -> str:
    with pytest.raises(ValueError) as info:
        sweep(**fields)
    return str(info.value)


def test_runs_are_every_variant_level_and_seed_in_order() -> None:
    s = sweep(
        overrides={"scenario.params.sim_time_s": 2},
        factors={"agents.0.params.x": [1, 2], "episode.control_period_ms": [100, 200]},
        variants={"a": {}, "b": {"set": {"agents.0.params.y": "z"}}},
        seeds=[3, 1],
    )
    runs = expand(s, ["scenario.params.num_ues=2"])
    assert len(runs) == 2 * 2 * 2 * 2
    assert [str(r.dir) for r in runs[:4]] == [
        "a,x=1,control_period_ms=100/s3",
        "a,x=1,control_period_ms=100/s1",
        "a,x=1,control_period_ms=200/s3",
        "a,x=1,control_period_ms=200/s1",
    ]
    b = next(r for r in runs if r.variant == "b")
    assert b.overrides == (  # the sweep's set, the variant's, the levels, then --set
        "scenario.params.sim_time_s=2",
        "agents.0.params.y=z",
        "agents.0.params.x=1",
        "episode.control_period_ms=100",
        "scenario.params.num_ues=2",
    )
    assert b.run_overrides[-1] == "seeds=[3]"
    assert b.levels == (("agents.0.params.x", "1"), ("episode.control_period_ms", "100"))
    assert {r.experiment for r in runs} == {Path(F0)}


def test_a_sweep_without_factors_or_variants_has_one_point() -> None:
    assert [str(r.dir) for r in expand(sweep(seeds=[1, 2]))] == ["base/s1", "base/s2"]


def test_a_variant_may_name_its_own_experiment() -> None:
    other = CONFIGS / "experiments" / "f1-fixed-split.yaml"
    s = sweep(experiment=None, variants={"a": {"experiment": F0}, "b": {"experiment": other}})
    assert [r.experiment for r in expand(s)] == [Path(F0), other]
    assert "not: b" in problems(experiment=None, variants={"a": {"experiment": F0}, "b": {}})
    assert "experiment: needed" in problems(experiment=None)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"seeds": [1, 1]}, "seeds must be unique"),
        ({"seeds": []}, "at least 1"),
        ({"seeds": [0]}, "greater than or equal to 1"),
        ({"factors": {"seeds": [[1]]}}, "the sweep sets seeds itself"),
        ({"overrides": {"output.root": "x"}}, "the sweep sets output itself"),
        ({"factors": {"not a key": [1]}}, "is not a key path"),
        ({"factors": {"a.b": []}}, "at least 1"),
        ({"factors": {"a.b": [1, 2, 1]}}, "has the level 1 twice"),
        ({"factors": {"a.b": [1]}, "overrides": {"a.b": 2}}, "a.b is also in set"),
        (
            {"factors": {"a.b": [1]}, "variants": {"v": {"set": {"a.b": 2}}}},
            "a.b is also in variants.v.set",
        ),
        ({"variants": {"Bad Name": {}}}, "should match pattern"),
        ({"design": "fractional"}, "'full'"),
        ({"factors": {"a.b": [[1, 2], (1, 2)]}}, "has the level [1, 2] twice"),
        (
            {"factors": {"a.b": [{"c": 1}]}, "overrides": {"a.b.d": 2}},
            "each level of a.b replaces all of it, so it would undo a.b.d of set",
        ),
        (
            {"factors": {"a": [{"b": 1}]}, "variants": {"v": {"set": {"a.c": 2}}}},
            "so it would undo a.c of variants.v.set",
        ),
    ],
)
def test_the_file_is_checked(fields: dict[str, Any], message: str) -> None:
    assert message in problems(**fields)


def test_set_items_of_the_command_are_checked() -> None:
    s = sweep(factors={"a.b": [1, 2]})
    for item, message in [
        ("a.b=3", "a.b is a factor of the sweep"),
        ("seeds=[2]", "the sweep sets seeds itself"),
        ("no-equals", "must look like key.path=value"),
        ("a={b: 1}", "it would replace the factor a.b"),
    ]:
        with pytest.raises(SweepError, match=message):
            expand(s, [item])


def test_a_factor_may_change_part_of_what_set_gives() -> None:
    runs = expand(sweep(overrides={"a": {"b": 1}}, factors={"a.c": [1, 2]}))
    assert runs[0].overrides == ("a={b: 1}", "a.c=1")  # set first: the level changes inside it


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (200, "200"),
        (0.5, "0.5"),
        ("1", "'1'"),
        ("mec", "mec"),
        (True, "true"),
        (None, "null"),
        ([1, 2], "[1, 2]"),
        ({"ref": "obs-noise"}, "{ref: obs-noise}"),
        ("a: b", "'a: b'"),
    ],
)
def test_a_value_becomes_the_text_of_a_set_item(value: Any, text: str) -> None:
    assert override_value(value) == text
    assert yaml.safe_load(text) == value


def test_point_names() -> None:
    assert short_keys(["a.x", "b.x", "c.y"]) == {"a.x": "a.x", "b.x": "b.x", "c.y": "y"}
    names = point_names(
        [
            (None, (("a.x", "1"), ("b.x", "[1, 2]"))),
            (None, (("a.x", "{ref: obs-noise}"), ("b.x", "'a/b'"))),
        ]
    )
    assert names == ["a.x=1,b.x=_1_2_", "a.x=_ref_obs-noise_,b.x=_a_b_"]
    # two points whose names would be the same end in a hash each
    same = point_names([(None, (("a.x", "a b"),)), (None, (("a.x", "ab"),))])
    assert same[0] != same[1] and all(n.startswith("x=ab-") and len(n) == 13 for n in same)
    long = point_names([("v", (("a.x", "y" * 200),))])[0]
    assert len(long) == MAX_NAME and long.startswith("v,x=yyy")
    assert point_names([("v", ())]) == ["v"]


def test_names_of_existing_points_stay_when_a_level_is_added() -> None:
    before = expand(sweep(factors={"a.b": [1, 2]}))
    after = expand(sweep(factors={"a.b": [1, 2, 4]}))
    assert {str(r.dir) for r in before} < {str(r.dir) for r in after}


def test_plan_resolves_every_run_and_names_the_one_that_fails() -> None:
    planned = plan(expand(sweep(factors={"scenario.params.sim_time_s": [1, 2]})))
    assert len({p.config_sha256 for p in planned}) == 2
    assert planned[0].resolved.sim_time_ms == 1000
    with pytest.raises(
        SweepError, match=r"(?s)point sim_time_s=-1, seed 1: .*sim_time_s: -1 is below"
    ):
        plan(expand(sweep(factors={"scenario.params.sim_time_s": [1, -1]})))
    with pytest.raises(SweepError, match="points a and b give the same configuration"):
        plan(expand(sweep(variants={"a": {}, "b": {}})))


def test_read_sweep_explains_errors(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text("schema_version: 1\nname: s\nexperiment: x.yaml\nseeds: [1]\nextra: 1\n")
    with pytest.raises(ConfigError, match="extra"):
        read_sweep(path)


def test_the_example_sweeps_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # their experiment paths are relative to the repository
    files = sorted((CONFIGS / "sweeps").glob("*.yaml"))
    assert files
    for path in files:
        s = read_sweep(path)
        assert s.name == path.stem
        planned = plan(expand(s))
        assert len({p.config_sha256 for p in planned}) == len(planned)
