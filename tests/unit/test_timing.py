# SPDX-License-Identifier: GPL-2.0-or-later
"""The time model: agent periods and decision times, obs-delay, action-delay.

Runs use the reference recording through the replay backend; the ns-3
integration test (tests/integration/test_degradations.py) checks that ns-3
applies the actions at the instant computed here.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from deltasim.agents import Agent
from deltasim.backends.replay import ReplayBackend
from deltasim.config import ConfigError, load_experiment
from deltasim.degradations import (
    ActionChain,
    ActionDegradation,
    ActionOrigin,
    Degradation,
    DegradationError,
    ObservationDegradation,
    Stage,
)
from deltasim.degradations.delay import ActionDelay, ObsDelay
from deltasim.env import EdgeAgenticEnv
from deltasim.outputs.manifest import config_sha256
from deltasim.runner import run_episode, run_experiment
from deltasim.timing import Delays, ScheduledAgent
from deltasim.types import Action, Observation, SetLteSplit
from tests.conftest import CONFIGS, REPO

RECORDING = REPO / "data" / "recordings" / "scenario-a-noop"
REPLAY_A = CONFIGS / "experiments" / "replay-a.yaml"
F0 = CONFIGS / "experiments" / "f0-noop.yaml"
DELAYS = "[{ref: obs-delay, params: {delay_ms: 150}}, {ref: action-delay, params: {delay_ms: 30}}]"
PARTS = ["delay_ms", "agent_delay_ms", "obs_delay_ms", "decision_ms", "action_delay_ms"]


@pytest.fixture(autouse=True)
def in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # replay.run is relative to the working directory


def actions(run_dir: Path) -> list[dict[str, str]]:
    with (run_dir / "seed-0001" / "actions.csv").open() as fh:
        return list(csv.DictReader(fh))


class Spy(Agent):
    """Remembers what it was given; returns the actions in params, once."""

    def reset(self, seed: int) -> None:
        self.seen: list[Observation] = []

    def decide(self, obs: Observation) -> Sequence[Action]:
        self.seen.append(obs)
        return self.params.get("actions", []) if len(self.seen) == 1 else []


def replay(
    tmp_path: Path, agents: Sequence[Agent | ScheduledAgent], degradations: Sequence[Degradation]
) -> None:
    env = EdgeAgenticEnv(ReplayBackend(RECORDING, 100, 1000), degradations)
    episode_dir = tmp_path / "episode"
    episode_dir.mkdir(parents=True)
    run_episode(env, agents, 1, episode_dir, 100)


# ---------------------------------------------------------------- periods


def test_an_agent_decides_on_the_first_observation_and_then_every_period(
    tmp_path: Path,
) -> None:
    every_step, every_third = Spy("a", {}), Spy("b", {})
    replay(tmp_path, [every_step, ScheduledAgent(every_third, every=3)], [])
    assert [o.t_ms for o in every_step.seen] == list(range(100, 1000, 100))
    assert [o.t_ms for o in every_third.seen] == [100, 400, 700]


def test_period_and_decision_time_come_from_the_experiment() -> None:
    resolved = load_experiment(REPLAY_A, ["agents.0.period_ms=300", "agents.0.decision_ms=12.5"])
    (agent,) = resolved.agents
    assert (agent.period_ms, agent.decision_ms) == (300, 12.5)
    default = load_experiment(REPLAY_A).agents[0]
    assert (default.period_ms, default.decision_ms) == (100, 0.0)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (["agents.0.period_ms=150"], "agents.0.period_ms: 150 is not a multiple of "
         "episode.control_period_ms (100 ms); use 100 or 200"),
        (["agents.0.period_ms=50"], "use 100"),
        (["agents.0.decision_ms=101"], "agents.0.decision_ms: 101 ms is longer than the "
         "agent's period (100 ms)"),
        (["agents.0.decision_ms=-1"], "agents.0.decision_ms: Input should be greater than "
         "or equal to 0"),
        (["agents.0.period_ms=0"], "agents.0.period_ms: Input should be greater than 0"),
    ],
)  # fmt: skip
def test_timing_errors_name_the_field(overrides: list[str], message: str) -> None:
    with pytest.raises(ConfigError) as err:
        load_experiment(REPLAY_A, overrides)
    assert message in str(err.value)


def test_a_decision_time_equal_to_the_period_is_allowed() -> None:
    resolved = load_experiment(REPLAY_A, ["agents.0.period_ms=200", "agents.0.decision_ms=200"])
    assert resolved.agents[0].decision_ms == 200


def test_default_timing_keeps_the_config_hash() -> None:
    one_seed = ["seeds=[1]"]
    plain = config_sha256(load_experiment(F0, one_seed))
    assert plain.startswith("21f9618")  # f0-noop, seed 1, before agents had a period
    explicit = ["agents.0.period_ms=100", "agents.0.decision_ms=0"]
    assert config_sha256(load_experiment(F0, one_seed + explicit)) == plain
    assert config_sha256(load_experiment(F0, [*one_seed, "agents.0.decision_ms=5"])) != plain


def test_validate_shows_when_agents_decide(capsys: pytest.CaptureFixture[str]) -> None:
    from deltasim.cli import main

    assert main(["validate", str(REPLAY_A)]) == 0
    assert "agents, when they decide" not in capsys.readouterr().out
    timed = ["--set", "agents.0.period_ms=200", "--set", "agents.0.decision_ms=20"]
    assert main(["validate", str(REPLAY_A), *timed]) == 0
    assert capsys.readouterr().out.endswith(
        "agents, when they decide:\n  fixed-split: every 200 ms, taking 20 ms\n"
    )
    swapped = "[{ref: action-delay}, {ref: obs-delay}]"
    assert main(["validate", str(REPLAY_A), "--set", f"degradations={swapped}"]) == 0
    assert capsys.readouterr().out.endswith("  obs-delay (transport)\n  action-delay (action)\n")


# ---------------------------------------------------------------- delays


def test_delays_add_up_in_actions_csv(tmp_path: Path) -> None:
    resolved = load_experiment(REPLAY_A, [f"degradations={DELAYS}", "agents.0.decision_ms=20"])
    run = run_experiment(resolved, output_root=tmp_path)
    rows = actions(run)
    assert len(rows) == 6
    assert {tuple(r[c] for c in PARTS) for r in rows} == {("200", "0", "150", "20", "30")}
    assert {r["status"] for r in rows} == {"open_loop"}
    episode = json.loads((run / "seed-0001" / "episode.json").read_text())
    assert episode["degradations"] == {"obs-delay": {}, "action-delay": {"actions": 6}}
    manifest = json.loads((run / "manifest.json").read_text())
    assert [(a["name"], a["period_ms"], a["decision_ms"]) for a in manifest["agents"]] == [
        ("fixed-split", 100, 20.0)
    ]


def test_the_agents_own_delay_is_kept(tmp_path: Path) -> None:
    spy = Spy("spy", {"actions": [SetLteSplit(1, 0.7, delay_ms=12.5)]})
    replay(
        tmp_path,
        [ScheduledAgent(spy, decision_ms=7)],
        [ObsDelay("d", {"delay_ms": 0.5}), ActionDelay("a", {"delay_ms": 30})],
    )
    with (tmp_path / "episode" / "actions.csv").open() as fh:
        (row,) = csv.DictReader(fh)
    assert [row[c] for c in PARTS] == ["50", "12.5", "0.5", "7", "30"]
    assert spy.seen[0].age_ms == 0.5


def test_obs_delay_sets_the_age_and_changes_no_value(tmp_path: Path) -> None:
    plain, late = Spy("p", {}), Spy("l", {})
    replay(tmp_path / "a", [plain], [ObsDelay("x", {"delay_ms": 0})])
    replay(
        tmp_path / "b", [late], [ObsDelay("x", {"delay_ms": 150}), ObsDelay("y", {"delay_ms": 5})]
    )
    assert {o.age_ms for o in plain.seen} == {0}
    assert {o.age_ms for o in late.seen} == {155}
    assert [replace(o, age_ms=0) for o in late.seen] == plain.seen


def test_delays_at_zero_change_no_decision(tmp_path: Path) -> None:
    zero = (
        "degradations=[{ref: obs-delay, params: {delay_ms: 0}},"
        " {ref: action-delay, params: {delay_ms: 0}}]"
    )
    plain = run_experiment(load_experiment(REPLAY_A), output_root=tmp_path / "a")
    null = run_experiment(
        load_experiment(REPLAY_A, [zero, "agents.0.period_ms=100", "agents.0.decision_ms=0"]),
        output_root=tmp_path / "b",
    )
    assert actions(null) == actions(plain)


# ---------------------------------------------------------------- the action chain


class Late(ActionDegradation):
    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        return replace(action, delay_ms=action.delay_ms + 10 * (origin.index + 1))


class Early(ActionDegradation):
    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        return replace(action, delay_ms=0)


class NotAnAction(ActionDegradation):
    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        return "late"  # type: ignore[return-value]


class Fails(ActionDegradation):
    def degrade(self, action: Action, origin: ActionOrigin) -> Action:
        raise ValueError("no link")


ORIGIN = ActionOrigin(agent="xapp", k=3, t_ms=300, index=0)
SPLIT = SetLteSplit(2, 0.5, delay_ms=5)


def test_action_degradations_run_in_file_order_and_see_where_actions_come_from() -> None:
    chain = ActionChain([Late("a", {}), ActionDelay("b", {"delay_ms": 30})])
    chain.reset(1)
    assert chain.apply(SPLIT, ORIGIN) == SetLteSplit(2, 0.5, delay_ms=45)
    assert chain.apply(SPLIT, replace(ORIGIN, index=2)).delay_ms == 65
    assert Late.stage is Stage.ACTION
    assert chain.summary() == {"a": {}, "b": {"actions": 2}}


@pytest.mark.parametrize(
    ("degradation", "message"),
    [
        (Early("e", {}), r"degradation 'e' at t=300 ms \(xapp, SetLteSplit\(.*\)\) shortened "
         r"the delay from 5 to 0 ms"),
        (NotAnAction("n", {}), r"returned str, not an Action"),
        (Fails("f", {}), r"degradation 'f' at t=300 ms .* failed: no link"),
    ],
)  # fmt: skip
def test_action_chain_errors_say_which_degradation_and_when(
    degradation: ActionDegradation, message: str
) -> None:
    chain = ActionChain([degradation])
    chain.reset(1)
    with pytest.raises(DegradationError, match=message):
        chain.apply(SPLIT, ORIGIN)


def test_dispatch_composes_the_delay(tmp_path: Path) -> None:
    env = EdgeAgenticEnv(
        ReplayBackend(RECORDING, 100, 1000),
        [ObsDelay("d", {"delay_ms": 150}), ActionDelay("a", {"delay_ms": 30})],
    )
    obs = env.deliver(env.reset(1, tmp_path))
    (sent,) = env.dispatch(1, obs, "xapp", 20, [SetLteSplit(1, 0.7, delay_ms=12.5)])
    assert sent.delays == Delays(agent_ms=12.5, observation_ms=150, decision_ms=20, action_ms=30)
    assert sent.action == SetLteSplit(1, 0.7, delay_ms=212.5)
    env.close()


def test_the_environment_rejects_other_degradations() -> None:
    class Neither(Degradation):
        pass

    with pytest.raises(DegradationError, match="neither an ObservationDegradation nor an "):
        EdgeAgenticEnv(ReplayBackend(RECORDING, 100, 1000), [Neither("x", {})])


class ActionStaged(ObservationDegradation):
    stage = Stage.ACTION

    def degrade(self, obs: Observation) -> Observation:
        return obs


def test_an_observation_degradation_cannot_act_on_actions(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    for sub in ("scenarios", "agents", "experiments"):
        (configs / sub).mkdir(parents=True)
        for f in (CONFIGS / sub).glob("*.yaml"):
            (configs / sub / f.name).write_text(f.read_text())
    (configs / "degradations").mkdir()
    (configs / "degradations" / "odd.yaml").write_text(
        "schema_version: 1\nname: odd\nkind: tests.unit.test_timing:ActionStaged\n"
    )
    with pytest.raises(ConfigError, match=r"must set stage, one of Stage\.MEASURE, Stage\.ENCODE"):
        load_experiment(
            configs / "experiments" / "replay-a.yaml",
            ["degradations=[{ref: odd}]"],
        )
