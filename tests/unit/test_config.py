# SPDX-License-Identifier: GPL-2.0-or-later
"""Configuration errors must surface before anything runs, with clear messages."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.config import ConfigError, load_experiment
from tests.conftest import CONFIGS


def test_every_shipped_experiment_is_valid() -> None:
    for path in sorted((CONFIGS / "experiments").glob("*.yaml")):
        load_experiment(path)


def test_f0_resolves_to_ns3_arguments(f0_config: Path) -> None:
    resolved = load_experiment(f0_config)
    assert resolved.program == "deltasim-scenario-a"
    assert resolved.ns3_args["simTime"] == 10
    assert resolved.ns3_args["indicationPeriodicity"] == 0.1  # from control_period_ms
    assert resolved.ns3_args["useSemaphores"] is True  # fixed by the scenario
    assert resolved.sim_time_ms == 10_000
    assert [a.kind for a in resolved.agents] == ["noop"]


def test_override_from_command_line(f0_config: Path) -> None:
    resolved = load_experiment(f0_config, ["scenario.params.ues=3", "seeds=[7]"])
    assert resolved.ns3_args["ues"] == 3
    assert resolved.seeds == [7]


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ("agent=[]", "did you mean 'agents'"),
        ("seeds=[1,1]", "seeds must be unique"),
        ("seeds=[0]", "greater than or equal to 1"),
        ("episode.control_period_ms=0", "greater than 0"),
        ("scenario.params.uess=3", "did you mean 'ues'"),
        ("scenario.params.ues=0", "below the minimum"),
        ("scenario.params.ues=two", "expected int"),
        (
            "scenario.params.sim_time_s=0.35",
            "is 0.35 s, not a multiple of episode.control_period_ms (100 ms); use 0.3 or 0.4",
        ),
        ("scenario.ref=scenario-z", "file not found"),
    ],
)
def test_errors_name_the_field(f0_config: Path, override: str, message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_experiment(f0_config, [override])
    assert message in str(info.value)


def test_unknown_agent_kind(tmp_path: Path, f0_config: Path) -> None:
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents"):
        (configs / sub).mkdir(parents=True)
    (configs / "scenarios" / "scenario-a.yaml").write_text(
        (CONFIGS / "scenarios" / "scenario-a.yaml").read_text()
    )
    (configs / "agents" / "noop.yaml").write_text(
        "schema_version: 1\nname: noop\nkind: no-such-agent\n"
    )
    exp = configs / "experiments" / "x.yaml"
    exp.write_text(f0_config.read_text())
    with pytest.raises(ConfigError, match="unknown agent 'no-such-agent'"):
        load_experiment(exp)
