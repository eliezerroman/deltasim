# SPDX-License-Identifier: GPL-2.0-or-later
"""Typed actions, their checks, and actions.csv."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim.agents import Agent
from deltasim.outputs.actions import SentAction, write_actions
from deltasim.outputs.schema import ACTIONS
from deltasim.runner import decide_all
from deltasim.timing import Delays
from deltasim.types import Action, ActionError, Observation, SetLteSplit

OBS = Observation(t_ms=300, kpm={})


def test_set_lte_split_fields() -> None:
    a = SetLteSplit(3, 0.7, delay_ms=500)
    assert (a.imsi, a.lte_fraction, a.delay_ms) == (3, 0.7, 500)
    assert SetLteSplit(1, 1).delay_ms == 0.0  # an int fraction is fine


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"imsi": 0, "lte_fraction": 0.5}, "imsi must be an integer >= 1"),
        ({"imsi": "3", "lte_fraction": 0.5}, "imsi must be an integer >= 1"),
        ({"imsi": 1, "lte_fraction": 1.2}, "lte_fraction must be between 0 and 1"),
        ({"imsi": 1, "lte_fraction": "0.5"}, "lte_fraction must be between 0 and 1"),
        ({"imsi": 1, "lte_fraction": 0.5, "delay_ms": -1}, "delay_ms must be a finite number"),
        (
            {"imsi": 1, "lte_fraction": 0.5, "delay_ms": float("inf")},
            "delay_ms must be a finite number",
        ),
    ],
)
def test_set_lte_split_rejects_bad_values(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SetLteSplit(**kwargs)  # type: ignore[arg-type]


class Returns(Agent):
    def decide(self, obs: Observation) -> Sequence[Action]:
        return self.params["actions"]  # type: ignore[no-any-return]


class Breaks(Agent):
    def decide(self, obs: Observation) -> Sequence[Action]:
        return [SetLteSplit(1, 2.0)]


def test_decide_all_keeps_order_and_names() -> None:
    a = Returns("a", {"actions": [SetLteSplit(1, 0.7)]})
    b = Returns("b", {"actions": [SetLteSplit(2, 0.3), SetLteSplit(1, 0.4)]})
    assert decide_all([a, b], OBS, n_ues=6) == [
        ("a", SetLteSplit(1, 0.7)),
        ("b", SetLteSplit(2, 0.3)),
        ("b", SetLteSplit(1, 0.4)),
    ]


def test_decide_all_names_the_agent_on_errors() -> None:
    with pytest.raises(ActionError, match=r"agent 'x' failed at t=300 ms: .*between 0 and 1"):
        decide_all([Breaks("x", {})], OBS, n_ues=6)
    with pytest.raises(ActionError, match=r"agent 'y' returned .*not an Action"):
        decide_all([Returns("y", {"actions": [("qos_split", 1, 0.7)]})], OBS, n_ues=6)
    with pytest.raises(ActionError, match=r"targets IMSI 7, but the scenario has 6 UEs"):
        decide_all([Returns("z", {"actions": [SetLteSplit(7, 0.5)]})], OBS, n_ues=6)


def own_delay(k: int, agent: str, action: Action, action_id: int) -> SentAction:
    """An action whose only delay is the one the agent put on it."""
    return SentAction(k, agent, action, Delays(agent_ms=action.delay_ms), action_id)


SENT = [
    # 500 ms: the agent's 200, d_obs 150, Δ 20, d_action 130.
    SentAction(3, "xapp", SetLteSplit(1, 1.0, delay_ms=500), Delays(200, 150, 20, 130), 1),
    own_delay(3, "xapp", SetLteSplit(2, 1 / 3), 2),
    own_delay(3, "xapp", SetLteSplit(3, 0.2, delay_ms=5000), 3),
]
APPLIED = """action_id,imsi,lte_fraction,t_obs_ms,t_dec_ns,t_apply_ns,t_applied_ns,status
2,2,0.333333333333333,300,305000000,305000000,305000000,applied
1,1,1,300,305000000,805000000,805000000,applied
3,3,0.2,300,305000000,5305000000,,episode_ended
"""


def read(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def test_actions_csv_joins_what_ns3_did(tmp_path: Path) -> None:
    (tmp_path / "applied.csv").write_text(APPLIED)
    assert write_actions(SENT, tmp_path, tmp_path / ACTIONS.file) == []
    rows = read(tmp_path / ACTIONS.file)
    assert list(rows[0]) == ACTIONS.header
    assert [(r["action_id"], r["t_dec_ms"], r["t_applied_ms"], r["status"]) for r in rows] == [
        ("1", "305.000000", "805.000000", "applied"),
        ("2", "305.000000", "305.000000", "applied"),
        ("3", "305.000000", "", "episode_ended"),
    ]
    assert rows[0]["agent"] == "xapp" and rows[0]["type"] == "SetLteSplit"
    delays = ["delay_ms", "agent_delay_ms", "obs_delay_ms", "decision_ms", "action_delay_ms"]
    assert [[r[c] for c in delays] for r in rows] == [
        ["500", "200", "150", "20", "130"],
        ["0", "0", "0", "0", "0"],
        ["5000", "5000", "0", "0", "0"],
    ]


def test_sent_action_delay_is_the_sum_of_its_parts() -> None:
    with pytest.raises(ValueError, match="not the sum of its parts"):
        SentAction(1, "a", SetLteSplit(1, 0.5, delay_ms=100), Delays(agent_ms=50), 1)
    tiny = SentAction(1, "a", SetLteSplit(1, 0.5, delay_ms=0.3), Delays(0.1, 0.2), 1)
    assert tiny.delays.total_ms == pytest.approx(0.3)


def test_actions_csv_catches_an_action_ns3_scheduled_at_another_time(tmp_path: Path) -> None:
    (tmp_path / "applied.csv").write_text(APPLIED.replace("805000000,805000000", "705000000,"))
    problems = write_actions(SENT, tmp_path, tmp_path / ACTIONS.file)
    assert problems == ["action 1: ns-3 scheduled it 400.0 ms after t_dec, not 500 ms"]


def test_actions_csv_reports_lost_wrong_and_unknown_actions(tmp_path: Path) -> None:
    header, _two, one, three = APPLIED.splitlines()  # action 2 never reaches ns-3
    one_wrong = one.replace("1,1,1,", "1,9,1,", 1)  # ns-3 says action 1 was for IMSI 9
    four = "4,4,0.5,300,305000000,305000000,305000000,applied"  # nobody sent action 4
    (tmp_path / "applied.csv").write_text("\n".join([header, one_wrong, three, four]) + "\n")
    problems = write_actions(SENT, tmp_path, tmp_path / ACTIONS.file)
    assert len(problems) == 3
    assert "action 1: ns-3 recorded" in problems[0]
    assert "action 2 (SetLteSplit(" in problems[1] and "never reached ns-3" in problems[1]
    assert "not sent to ns-3: [4]" in problems[2]
    assert read(tmp_path / ACTIONS.file)[1]["status"] == "missing"


def test_actions_csv_without_ns3_checks_nothing(tmp_path: Path) -> None:
    assert write_actions(SENT, None, tmp_path / ACTIONS.file) == []
    assert {r["status"] for r in read(tmp_path / ACTIONS.file)} == {""}
