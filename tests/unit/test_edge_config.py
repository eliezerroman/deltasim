# SPDX-License-Identifier: GPL-2.0-or-later
"""The edge section of an experiment: resolved against the scenario and the files."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from deltasim.config import ConfigError, load_experiment
from deltasim.edge.loader import load_profile, load_task_class
from deltasim.edge.profiles import fingerprint
from deltasim.edge.resolved import edge_models, edge_setup
from deltasim.outputs.manifest import canonical_config
from tests.conftest import CONFIGS

EDGE = {
    "ue_profile": "jetson-nano-tensorrt",
    "radio": {"nr": "nr-mmwave-narayanan2021", "lte": "lte-huang2012"},
    "hosts": {"mec": "xeon-e5645", "cloud": "xeon-e5645"},
    "start_ms": 1000,
    "tasks": [{"task_class": "mobilenetv2-224", "arrival": {"kind": "poisson", "rate_hz": 2}}],
}


def experiment(folder: Path, edge: dict[str, object] | None = EDGE, **extra: object) -> Path:
    data = {
        "schema_version": 1,
        "name": "edge-test",
        "scenario": {"ref": "scenario-a", "params": {"sim_time_s": 2}},
        "agents": [{"ref": "noop"}],
        "seeds": [1],
        **({"edge": edge} if edge is not None else {}),
        **extra,
    }
    path = folder / "edge-test.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def test_the_edge_section_resolves(tmp_path: Path) -> None:
    resolved = load_experiment(experiment(tmp_path), configs_dir=CONFIGS)
    edge = resolved.edge
    assert edge is not None
    assert (edge.connect_at_ms, edge.tcp_min_rto_ms, edge.start_ms) == (500, 200, 1000)
    assert [(h.name, h.rate_bps, h.delay_ns, h.profile) for h in edge.hosts] == [
        ("mec", 10**10, 1_000_000, "xeon-e5645"),
        ("cloud", 10**10, 20_000_000, "xeon-e5645"),
    ]
    assert edge.tasks[0].ues == [1, 2, 3, 4, 5, 6]  # "all": every UE of the scenario
    assert edge_setup(edge).ns3_args() == {
        "edgeHosts": "mec:10000000000bps:1000000ns,cloud:10000000000bps:20000000ns",
        "edgeConnectAtMs": 500,
        "edgeTcpMinRtoMs": 200,
    }


def test_the_run_keeps_its_own_copy_of_every_file(tmp_path: Path) -> None:
    edge = load_experiment(experiment(tmp_path), configs_dir=CONFIGS).edge
    assert edge is not None
    models = edge_models(edge)
    assert sorted(models.profiles) == [
        "jetson-nano-tensorrt",
        "lte-huang2012",
        "nr-mmwave-narayanan2021",
        "xeon-e5645",
    ]
    for name, profile in models.profiles.items():
        assert fingerprint(profile) == fingerprint(
            load_profile(CONFIGS / "profiles" / f"{name}.yaml")
        )
    task_class = load_task_class(CONFIGS / "task-classes" / "mobilenetv2-224.yaml")
    assert fingerprint(models.task_classes["mobilenetv2-224"]) == fingerprint(task_class)
    assert models.radio["nr"].name == "nr-mmwave-narayanan2021"
    assert models.hosts["cloud"].name == "xeon-e5645"


def test_a_changed_profile_changes_the_config(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    path = experiment(tmp_path)
    before = canonical_config(load_experiment(path, configs_dir=configs))
    profile = configs / "profiles" / "xeon-e5645.yaml"
    profile.write_text(profile.read_text().replace("slots: 2", "slots: 1"))
    assert canonical_config(load_experiment(path, configs_dir=configs)) != before


def test_without_edge_nothing_changes(tmp_path: Path, f0_config: Path) -> None:
    resolved = load_experiment(experiment(tmp_path, edge=None), configs_dir=CONFIGS)
    assert resolved.edge is None
    assert "edge" not in yaml.safe_load(canonical_config(load_experiment(f0_config)))


def test_a_list_of_ues(tmp_path: Path) -> None:
    edge = {**EDGE, "tasks": [{**EDGE["tasks"][0], "ues": [2, 5]}]}  # type: ignore[dict-item]
    resolved = load_experiment(experiment(tmp_path, edge), configs_dir=CONFIGS).edge
    assert resolved is not None and resolved.tasks[0].ues == [2, 5]


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (["edge.start_ms=300"], "300 ms is before the scenario's connect_at_ms (500 ms)"),
        (["edge.start_ms=2000"], "is not before the end of the episode (2000 ms)"),
        (["edge.hosts={edge: xeon-e5645}"], "not a host of scenario 'scenario-a'"),
        (["edge.hosts={device: xeon-e5645}"], "'device' is reserved"),
        (["edge.hosts={ue-1: xeon-e5645}"], "reserved for the UEs' own nodes"),
        (["edge.ue_profile=missing"], "edge.ue_profile: there is no file"),
        (["edge.tasks.0.task_class=missing"], "edge.tasks.0.task_class: there is no file"),
        (["edge.tasks.0.ues=[1, 9]"], "IMSI 9 is not in the scenario, which has 6 UEs"),
        (["edge.tasks.0.ues=[1, 1]"], "an IMSI appears twice"),
        (["edge.tasks.0.arrival={kind: poisson, rate_hz: 0}"], "greater than 0"),
        (["edge.initial_target=edge"], "'edge' is neither 'device' nor a host of edge.hosts"),
        (["edge.radio.nr=xeon-e5645"], "a radio profile is needed here"),
        (["edge.ue_profile=lte-huang2012"], "a device profile is needed here"),
        (
            ["backend=replay", "replay.run=data/recordings/scenario-a-noop"],
            "the replay backend has no network to carry tasks",
        ),
    ],
)
def test_errors_name_the_field(tmp_path: Path, overrides: list[str], message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_experiment(experiment(tmp_path), overrides, configs_dir=CONFIGS)
    assert message in str(info.value)


def test_a_class_twice_at_one_ue(tmp_path: Path) -> None:
    edge = {**EDGE, "tasks": [EDGE["tasks"][0], EDGE["tasks"][0]]}  # type: ignore[index]
    with pytest.raises(ConfigError, match="UE 1 already has tasks of class 'mobilenetv2-224'"):
        load_experiment(experiment(tmp_path, edge), configs_dir=CONFIGS)


def test_a_profile_that_cannot_run_the_class(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    data = yaml.safe_load((configs / "profiles" / "example-theoretical.yaml").read_text())
    data["name"] = "no-mac"
    del data["ops_per_cycle"]["mac"]  # MobileNetV2's work is in multiply-adds
    (configs / "profiles" / "no-mac.yaml").write_text(yaml.safe_dump(data))
    edge = {**EDGE, "hosts": {"mec": "no-mac"}}
    with pytest.raises(ConfigError, match="profile 'no-mac' cannot run tasks of class"):
        load_experiment(experiment(tmp_path, edge), configs_dir=configs)


def test_a_scenario_without_hosts(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    shutil.copytree(CONFIGS, configs)
    scenario = configs / "scenarios" / "scenario-a.yaml"
    data = yaml.safe_load(scenario.read_text())
    del data["edge"]
    scenario.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="scenario 'scenario-a' has no edge hosts"):
        load_experiment(experiment(tmp_path), configs_dir=configs)


def test_tasks_start_on_the_device_unless_the_experiment_says_otherwise(tmp_path: Path) -> None:
    default = load_experiment(experiment(tmp_path), configs_dir=CONFIGS)
    assert default.edge is not None and default.edge.initial_target == "device"
    # the default is left out of config.resolved.yaml: older runs keep their hash
    assert "initial_target" not in canonical_config(default)
    mec = load_experiment(experiment(tmp_path), ["edge.initial_target=mec"], configs_dir=CONFIGS)
    assert mec.edge is not None and mec.edge.initial_target == "mec"
    assert "initial_target: mec" in canonical_config(mec)
