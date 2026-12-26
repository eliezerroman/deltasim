# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import sys
from pathlib import Path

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
    with pytest.raises(
        PluginError,
        match="Registered agents: fixed-placement, fixed-split, greedy-latency, llm-device, "
        "llm-rapp, noop",
    ):
        registry.get("noope")


def test_import_path_needs_no_registration() -> None:
    assert registry.get("tests.unit.test_plugins:OutsideAgent") is OutsideAgent


def test_import_path_finds_code_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As in the tutorials: my_agents/ next to configs/, no PYTHONPATH needed."""
    (tmp_path / "my_agents_here").mkdir()
    (tmp_path / "my_agents_here" / "late.py").write_text(
        "from deltasim.agents import Agent\n\n"
        "class Late(Agent):\n"
        "    def decide(self, obs):\n"
        "        return []\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))  # undone after the test
    assert registry.get("my_agents_here.late:Late").__name__ == "Late"
    assert sys.path[-1] == str(tmp_path)


def test_import_path_must_be_an_agent() -> None:
    with pytest.raises(PluginError, match="not a subclass of Agent"):
        registry.get("pathlib:Path")


def test_noop_never_acts() -> None:
    agent = NoOpAgent("noop", {})
    assert list(agent.decide(Observation(t_ms=100, kpm={}))) == []
