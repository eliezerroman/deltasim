# SPDX-License-Identifier: GPL-2.0-or-later
"""The fixed-split baseline agent and agent parameters in the configuration."""

from __future__ import annotations

import pytest

from deltasim.agents import FixedSplit
from deltasim.config import ConfigError, load_experiment
from deltasim.types import Observation, SetLteSplit, UeReport
from tests.conftest import CONFIGS

F1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"


def obs(t_ms: int, *imsis: int) -> Observation:
    return Observation(t_ms=t_ms, kpm={}, ues={i: UeReport(imsi=i, t_ms=t_ms) for i in imsis})


def test_each_ue_is_set_once_when_first_seen() -> None:
    agent = FixedSplit("fixed-split", {"lte_fraction": 0.3, "per_ue": {2: 0.9}})
    agent.reset(seed=1)
    assert agent.decide(obs(100, 1, 2)) == [SetLteSplit(1, 0.3), SetLteSplit(2, 0.9)]
    assert agent.decide(obs(200, 1, 2)) == []
    assert agent.decide(obs(300, 1, 2, 3)) == [SetLteSplit(3, 0.3)]
    agent.reset(seed=2)  # a new episode starts from scratch
    assert agent.decide(obs(100, 1)) == [SetLteSplit(1, 0.3)]


def test_default_is_the_50_50_baseline() -> None:
    assert FixedSplit("f", {}).decide(obs(100, 4)) == [SetLteSplit(4, 0.5)]


def test_agent_params_can_be_overridden_per_list_item() -> None:
    resolved = load_experiment(F1, ["agents.0.params.lte_fraction=0.7"])
    assert resolved.agents[0].params == {"lte_fraction": 0.7, "per_ue": {}}
    resolved = load_experiment(F1, ["agents.0.params.per_ue={3: 0.7}"])
    assert resolved.agents[0].params["per_ue"] == {3: 0.7}


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ("agents.0.params.lte_fraction=1.5", "params.lte_fraction: 1.5 must be a number"),
        ("agents.0.params.per_ue={0: 0.5}", "params.per_ue: key 0 is not an IMSI"),
        ("agents.0.params.split=0.5", "params.split: unknown; expected lte_fraction, per_ue"),
        ("agents.2.params.lte_fraction=0.5", "'2' must be an index from 0 to 0"),
    ],
)
def test_bad_agent_params_fail_at_load(override: str, message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_experiment(F1, [override])
    assert message in str(info.value)


def test_booleans_are_not_fractions() -> None:
    assert FixedSplit.check_params({"lte_fraction": True}) == [
        "lte_fraction: True must be a number between 0 and 1"
    ]
