# SPDX-License-Identifier: GPL-2.0-or-later
"""SetPlacement: the action, the placement table, fixed-placement and the action ids."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from deltasim.agents import Agent, FixedPlacement, registry
from deltasim.backends.base import BackendInfo
from deltasim.backends.ns3.backend import Ns3Backend
from deltasim.edge.placement import PlacementTable
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.actions import write_actions
from deltasim.outputs.schema import ACTIONS
from deltasim.runner import decide_all
from deltasim.timing import AppliedAction, Delays, SentAction
from deltasim.types import (
    Action,
    ActionError,
    EdgeView,
    Observation,
    SetLteSplit,
    SetPlacement,
    StepResult,
    UeReport,
)

MS = 1_000_000


# -- the action ---------------------------------------------------------------


def test_set_placement_fields() -> None:
    a = SetPlacement(3, "mec", delay_ms=20)
    assert (a.imsi, a.target, a.task_class, a.delay_ms) == (3, "mec", None, 20)
    assert SetPlacement(1, "device", "mobilenetv2-224").task_class == "mobilenetv2-224"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((0, "mec"), "imsi must be an integer >= 1"),
        ((True, "mec"), "imsi must be an integer >= 1"),
        ((1, ""), "target must be 'device' or the name of a host"),
        ((1, 3), "target must be 'device' or the name of a host"),
        ((1, "mec", ""), "task_class must be the name of a task class"),
    ],
)
def test_set_placement_rejects_bad_values(args: tuple[Any, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SetPlacement(*args)


# -- the runner's checks against the episode ------------------------------------


@dataclass
class FakeEdge:
    """The parts of the edge model the environment and the runner use."""

    targets: frozenset[str] = frozenset({"device", "mec", "cloud"})
    task_classes: frozenset[str] = frozenset({"mobilenetv2-224"})
    seeds: list[int] = field(default_factory=list)
    placed: list[list[SentAction]] = field(default_factory=list)

    def reset(self, seed: int) -> None:
        self.seeds.append(seed)

    def place(self, sent: Sequence[SentAction]) -> None:
        self.placed.append(list(sent))

    def grid_view(self) -> EdgeView | None:
        return None

    def decide_per_task(self, decider: object) -> None:
        assert decider is None


class Returns(Agent):
    def decide(self, obs: Observation) -> Sequence[Action]:
        return self.params["actions"]  # type: ignore[no-any-return]


OBS = Observation(t_ms=300, kpm={})


def test_placements_are_checked_against_the_episode() -> None:
    ok = [SetPlacement(1, "mec"), SetPlacement(2, "device", "mobilenetv2-224")]
    assert [a for _, a in decide_all([Returns("p", {"actions": ok})], OBS, 6, FakeEdge())] == ok
    cases = [
        (SetPlacement(1, "edge"), r"target 'edge' is neither 'device' nor a host .*\(cloud, mec\)"),
        (SetPlacement(1, "mec", "yolo"), r"task class 'yolo' is not in edge.tasks"),
        (SetPlacement(7, "mec"), r"targets IMSI 7, but the scenario has 6 UEs"),
    ]
    for action, message in cases:
        with pytest.raises(ActionError, match=message):
            decide_all([Returns("p", {"actions": [action]})], OBS, 6, FakeEdge())
    with pytest.raises(ActionError, match=r"agent 'p' at t=300 ms: .*no edge section"):
        decide_all([Returns("p", {"actions": [SetPlacement(1, "mec")]})], OBS, 6)


# -- the placement table --------------------------------------------------------


def sent(action: Action, action_id: int) -> SentAction:
    return SentAction(1, "a", action, Delays(agent_ms=action.delay_ms), action_id)


def test_every_task_runs_on_the_device_before_any_action() -> None:
    assert PlacementTable().target(1, "c", 10 * MS) == ("device", None)


def test_the_initial_target_holds_until_an_action() -> None:
    table = PlacementTable(initial="mec")
    assert table.target(1, "c", 10 * MS) == ("mec", None)


def test_an_action_holds_for_arrivals_strictly_after_t_apply() -> None:
    table = PlacementTable()
    table.add([sent(SetPlacement(1, "mec", delay_ms=20), 4)], t_dec_ns=105 * MS)
    assert table.target(1, "c", 125 * MS) == ("device", None)  # arrives at t_apply
    assert table.target(1, "c", 125 * MS + 1) == ("mec", 4)
    assert table.target(2, "c", 200 * MS) == ("device", None)  # another UE


def test_the_action_applied_last_wins() -> None:
    table = PlacementTable()
    # Sent in this order, but the cloud one (id 2) is applied first.
    table.add(
        [sent(SetPlacement(1, "mec", delay_ms=50), 1), sent(SetPlacement(1, "cloud"), 2)],
        t_dec_ns=105 * MS,
    )
    assert table.target(1, "c", 110 * MS) == ("cloud", 2)
    assert table.target(1, "c", 160 * MS) == ("mec", 1)
    # Same t_apply: the later action id wins.
    table.add([sent(SetPlacement(1, "device"), 3)], t_dec_ns=155 * MS)
    table.add([sent(SetPlacement(1, "cloud"), 4)], t_dec_ns=155 * MS)
    assert table.target(1, "c", 160 * MS) == ("cloud", 4)


def test_a_class_action_holds_for_that_class_only_until_a_later_one_for_all() -> None:
    table = PlacementTable()
    table.add([sent(SetPlacement(1, "mec"), 1)], t_dec_ns=100 * MS)
    table.add([sent(SetPlacement(1, "cloud", "big"), 2)], t_dec_ns=200 * MS)
    assert table.target(1, "small", 300 * MS) == ("mec", 1)
    assert table.target(1, "big", 300 * MS) == ("cloud", 2)
    table.add([sent(SetPlacement(1, "device"), 3)], t_dec_ns=400 * MS)
    assert table.target(1, "big", 500 * MS) == ("device", 3)


def test_the_table_records_what_became_of_each_action() -> None:
    table = PlacementTable()
    table.add(
        [sent(SetPlacement(1, "mec", delay_ms=20), 2), sent(SetPlacement(2, "mec"), 5)],
        t_dec_ns=9_905 * MS,
    )
    applied = table.applied(end_ns=9_910 * MS)
    assert applied == {
        2: AppliedAction(2, 9_905 * MS, 9_925 * MS, None, "episode_ended"),
        5: AppliedAction(5, 9_905 * MS, 9_905 * MS, 9_905 * MS, "applied"),
    }
    assert [e.action_id for e in table.entries] == [2, 5]
    with pytest.raises(TypeError, match="is not a SetPlacement"):
        table.add([sent(SetLteSplit(1, 0.5), 6)], t_dec_ns=0)


# -- fixed-placement --------------------------------------------------------------


def obs_with(imsis: Sequence[int], t_ms: int = 100) -> Observation:
    return Observation(t_ms=t_ms, kpm={}, ues={i: UeReport(i, t_ms) for i in imsis})


def test_fixed_placement_sets_each_ue_once() -> None:
    agent = registry.get("fixed-placement")("fp", {"target": "mec", "per_ue": {2: "cloud"}})
    assert isinstance(agent, FixedPlacement)
    assert agent.decide(obs_with([1, 2])) == [SetPlacement(1, "mec"), SetPlacement(2, "cloud")]
    assert agent.decide(obs_with([1, 2, 3], 200)) == [SetPlacement(3, "mec")]
    assert agent.decide(obs_with([1, 2, 3], 300)) == []
    agent.reset(2)
    assert len(agent.decide(obs_with([1, 2, 3]))) == 3


def test_fixed_placement_defaults_to_the_device() -> None:
    assert FixedPlacement("fp", {}).decide(obs_with([1])) == [SetPlacement(1, "device")]


def test_fixed_placement_params_are_checked() -> None:
    assert FixedPlacement.check_params({"target": "cloud", "per_ue": {"3": "mec"}}) == []
    problems = FixedPlacement.check_params(
        {"target": "MEC", "per_ue": {"x": "mec", 2: 5}, "split": 1}
    )
    assert problems == [
        "split: unknown; expected target, per_ue",
        "target: 'MEC' must be 'device' or the name of a host, e.g. mec",
        "per_ue: key 'x' is not an IMSI (an integer >= 1)",
        "per_ue.2: 5 must be 'device' or the name of a host, e.g. mec",
    ]
    assert FixedPlacement.check_params({"per_ue": [1]}) == [
        "per_ue: must map IMSIs to targets, e.g. {3: cloud}"
    ]


# -- action ids: one numbering for ns-3 and the edge ---------------------------------


class RecordingBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[list[Action], list[int] | None]] = []

    def start(self, seed: int, workdir: Path) -> Observation:
        return Observation(t_ms=100, kpm={})

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        self.calls.append((list(actions), None if action_ids is None else list(action_ids)))
        return StepResult(Observation(t_ms=200, kpm={}), done=False)

    def close(self) -> BackendInfo:
        return BackendInfo(kind="recording", closed_loop=True)


def test_the_environment_numbers_actions_and_routes_placements(tmp_path: Path) -> None:
    edge = FakeEdge()
    backend = RecordingBackend()
    env = EdgeAgenticEnv(backend, edge=edge)
    obs = env.reset(7, tmp_path)
    assert edge.seeds == [7]
    split, place = SetLteSplit(1, 0.7), SetPlacement(1, "mec")
    batch = env.dispatch(1, obs, "a", 0.0, [split, place])
    batch += env.dispatch(1, obs, "b", 0.0, [SetLteSplit(2, 0.2)])
    assert [s.action_id for s in batch] == [1, 2, 3]
    env.step(batch)
    assert backend.calls == [([split, SetLteSplit(2, 0.2)], [1, 3])]
    assert [[s.action_id for s in p] for p in edge.placed] == [[2]]
    assert [s.action_id for s in env.dispatch(2, obs, "a", 0.0, [split])] == [4]
    env.reset(8, tmp_path)  # a new episode numbers from 1 again
    assert [s.action_id for s in env.dispatch(1, obs, "a", 0.0, [split])] == [1]


def test_a_placement_without_the_edge_is_an_error(tmp_path: Path) -> None:
    env = EdgeAgenticEnv(RecordingBackend())
    obs = env.reset(1, tmp_path)
    with pytest.raises(ActionError, match="no edge section"):
        env.step(env.dispatch(1, obs, "a", 0.0, [SetPlacement(1, "mec")]))


def test_sent_action_ids_start_at_one() -> None:
    with pytest.raises(ValueError, match="action_id must be an integer >= 1"):
        SentAction(1, "a", SetLteSplit(1, 0.5), Delays(), 0)


class FakeLockstep:
    """Stands for nsoran's environment: records what Ns3Backend.step sends."""

    def __init__(self) -> None:
        self.sent: list[list[tuple[int, Action]]] = []

    def step(self, numbered: list[tuple[int, Action]]) -> tuple[Any, ...]:
        self.sent.append(numbered)
        return {}, 0.0, False, False, {}


def test_ns3_backend_writes_the_given_ids_or_numbers_itself() -> None:
    backend = Ns3Backend(Path("/nowhere"), "deltasim-scenario-a", {}, 100)
    fake = FakeLockstep()
    backend._env = fake  # type: ignore[assignment]
    a, b = SetLteSplit(1, 0.7), SetLteSplit(2, 0.3)
    backend.step([a, b], [4, 9])
    backend.step([a, b])  # no ids: 1, 2, ... of its own
    backend.step([a])
    assert fake.sent == [[(4, a), (9, b)], [(1, a), (2, b)], [(3, a)]]
    with pytest.raises(ValueError, match="2 actions but 1 action ids"):
        backend.step([a, b], [1])


def test_the_ns3_adapter_writes_the_ids_and_refuses_placements() -> None:
    # nsoran comes with the ns3 extra; a plain `uv sync` (the replay backend) lacks it.
    pytest.importorskip("nsoran")
    from deltasim.backends.ns3.nsoran_adapter import LockstepEnv

    rows = LockstepEnv._compute_action(None, [(4, SetLteSplit(1, 0.7, delay_ms=12.5))])
    assert rows == [(4, 1, 0.7, 12_500_000)]
    with pytest.raises(NotImplementedError, match="it goes to the edge model"):
        LockstepEnv._compute_action(None, [(5, SetPlacement(1, "mec"))])


# -- actions.csv with both kinds of action -----------------------------------------


MIXED = [
    sent(SetLteSplit(1, 0.7, delay_ms=20), 1),
    sent(SetPlacement(1, "mec", delay_ms=20), 2),
    sent(SetLteSplit(2, 0.3), 3),
    sent(SetPlacement(2, "cloud", "mobilenetv2-224"), 4),
]
APPLIED = """action_id,imsi,lte_fraction,t_obs_ms,t_dec_ns,t_apply_ns,t_applied_ns,status
3,2,0.3,100,105000000,105000000,105000000,applied
1,1,0.7,100,105000000,125000000,125000000,applied
"""
EDGE = {
    2: AppliedAction(2, 105 * MS, 125 * MS, 125 * MS, "applied"),
    4: AppliedAction(4, 105 * MS, 105 * MS, 105 * MS, "applied"),
}


def read(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def test_actions_csv_joins_ns3_and_edge_records(tmp_path: Path) -> None:
    (tmp_path / "applied.csv").write_text(APPLIED)
    out = tmp_path / ACTIONS.file
    assert write_actions(MIXED, tmp_path, out, edge_applied=EDGE) == []
    rows = read(out)
    assert list(rows[0]) == ACTIONS.header
    columns = ["action_id", "type", "imsi", "lte_fraction", "target", "task_class"]
    assert [[r[c] for c in columns] for r in rows] == [
        ["1", "SetLteSplit", "1", "0.7", "", ""],
        ["2", "SetPlacement", "1", "", "mec", ""],
        ["3", "SetLteSplit", "2", "0.3", "", ""],
        ["4", "SetPlacement", "2", "", "cloud", "mobilenetv2-224"],
    ]
    times = ["t_obs_ms", "t_dec_ms", "t_apply_ms", "t_applied_ms", "status"]
    assert [r[c] for c in times for r in rows[:2]] == [
        "100",
        "",  # the edge model has no KPM timestamp
        "105.000000",
        "105.000000",
        "125.000000",
        "125.000000",
        "125.000000",
        "125.000000",
        "applied",
        "applied",
    ]


def test_actions_csv_checks_the_edge_records(tmp_path: Path) -> None:
    (tmp_path / "applied.csv").write_text(APPLIED)
    out = tmp_path / ACTIONS.file
    late = {2: AppliedAction(2, 105 * MS, 135 * MS, 135 * MS, "applied")}
    problems = write_actions(MIXED, tmp_path, out, edge_applied={**late, 7: EDGE[4]})
    assert problems == [
        "action 2: the edge model applied it 30.0 ms after t_dec, not 20 ms",
        "action 4 (SetPlacement(delay_ms=0.0, imsi=2, target='cloud', "
        "task_class='mobilenetv2-224')) never reached the edge model",
        "the edge model recorded actions that were not sent to it: [7]",
    ]
    assert read(out)[3]["status"] == "missing"


def test_actions_csv_catches_a_placement_in_ns3_and_repeated_ids(tmp_path: Path) -> None:
    extra = "2,1,0.5,100,105000000,105000000,105000000,applied\n"
    (tmp_path / "applied.csv").write_text(APPLIED + extra)
    twice = [*MIXED, sent(SetLteSplit(3, 0.5), 3)]
    problems = write_actions(twice, tmp_path, tmp_path / ACTIONS.file, edge_applied=EDGE)
    assert problems[0] == "action ids sent more than once: [3]"
    assert problems[-1] == "applied.csv has actions that were not sent to ns-3: [2]"


def test_without_the_edge_placements_are_logged_unchecked(tmp_path: Path) -> None:
    (tmp_path / "applied.csv").write_text(APPLIED)
    assert write_actions(MIXED, tmp_path, tmp_path / ACTIONS.file) == []
    assert [r["status"] for r in read(tmp_path / ACTIONS.file)] == ["applied", "", "applied", ""]
