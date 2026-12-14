# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import pytest

from deltasim.agents import Agent, NoOpAgent, registry
from deltasim.plugins import PluginError
from deltasim.types import Observation


class OutsideAgent(Agent):
    """Stands for an agent that lives outside the DeltaSim repository."""

    def decide(self, obs: Observation) -> list:
        return []


def test_builtin_agent_is_registered() -> None:
    assert registry.get("noop") is NoOpAgent


def test_unknown_name_lists_the_known_ones() -> None:
    with pytest.raises(PluginError, match="Registered agents: fixed-split, noop"):
        registry.get("noope")


def test_import_path_needs_no_registration() -> None:
    assert registry.get("tests.unit.test_plugins:OutsideAgent") is OutsideAgent


def test_import_path_must_be_an_agent() -> None:
    with pytest.raises(PluginError, match="not a subclass of Agent"):
        registry.get("pathlib:Path")


def test_noop_never_acts() -> None:
    agent = NoOpAgent("noop", {})
    assert list(agent.decide(Observation(t_ms=100, kpm={}))) == []
