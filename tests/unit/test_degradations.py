# SPDX-License-Identifier: GPL-2.0-or-later
"""Degradations: the interface, the chain, the built-ins and their wiring.

Most tests run on the reference recording (data/recordings/scenario-a-noop)
through the replay backend, so the observations are real ns-3 reports.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import pytest

from deltasim.agents import Agent
from deltasim.backends.replay import ReplayBackend
from deltasim.config import ConfigError, load_experiment
from deltasim.degradations import (
    DegradationError,
    FieldDegradation,
    ObservationChain,
    ObservationDegradation,
    Stage,
    registry,
)
from deltasim.degradations.base import derive_seed
from deltasim.degradations.loss import ObsLoss
from deltasim.degradations.noise import ObsNoise
from deltasim.degradations.quantization import ObsQuantization
from deltasim.env import EdgeAgenticEnv
from deltasim.observation import measured_ue_fields, ue_value
from deltasim.runner import run_episode, run_experiment
from deltasim.types import Action, NrMetrics, Observation, UeReport
from tests.conftest import CONFIGS, REPO

RECORDING = Path("data/recordings/scenario-a-noop")
REPLAY_A = CONFIGS / "experiments" / "replay-a.yaml"


@pytest.fixture(autouse=True)
def in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO)  # replay.run is relative to the working directory


@pytest.fixture(scope="module")
def truth() -> list[Observation]:
    """The 99 true observations of the recording, as the environment builds them."""
    env = EdgeAgenticEnv(ReplayBackend(REPO / RECORDING, 100, 10_000))
    observations = [env.reset(1, Path("unused"))]
    while True:
        result = env.step([])
        if result.done:
            break
        observations.append(result.observation)
    env.close()
    return observations


def run_chain(
    degradations: Sequence[ObservationDegradation], observations: list[Observation], seed: int = 1
) -> list[Observation]:
    chain = ObservationChain(degradations)
    chain.reset(seed)
    return [chain.apply(obs) for obs in observations]


def values(observations: list[Observation], field: str) -> list[tuple[int, int, Any]]:
    """(step time, imsi, value) of one field in every delivered report."""
    return [
        (obs.t_ms, imsi, ue_value(ue, field))
        for obs in observations
        for imsi, ue in sorted(obs.ues.items())
    ]


def typed(obs: Observation) -> dict[int, UeReport]:
    return {imsi: replace(ue, raw={}) for imsi, ue in obs.ues.items()}


def report(imsi: int, t_ms: int, sinr: float | None, buffer: int | None = 0) -> UeReport:
    return UeReport(imsi=imsi, t_ms=t_ms, nr=NrMetrics(sinr_db=sinr, buffer_bytes=buffer))


def observation(t_ms: int, *reports: UeReport) -> Observation:
    return Observation(t_ms=t_ms, kpm={}, ues={r.imsi: r for r in reports})


# ---------------------------------------------------------------- keyed draws


def test_keyed_draws_depend_on_seed_name_and_key_only() -> None:
    a, b = ObsNoise("a", {}), ObsNoise("a", {})
    a.reset(1)
    b.reset(1)
    first = [a.normal(imsi, 100) for imsi in range(1, 7)]
    assert [b.normal(imsi, 100) for imsi in reversed(range(1, 7))] == first[::-1]
    assert a.normal(3, 100) == first[2]  # asking again gives the same draw
    other = ObsNoise("b", {})
    other.reset(1)
    assert other.normal(3, 100) != first[2]  # another name
    a.reset(2)
    assert a.normal(3, 100) != first[2]  # another episode seed
    assert 0.0 <= a.uniform(3, 100) < 1.0


def test_keyed_draws_are_stable_across_versions() -> None:
    # Pinned: a change here silently changes every degraded result.
    assert derive_seed(1, "obs-noise") == 1808755776903640004
    d = ObsNoise("obs-noise", {})
    d.reset(1)
    assert round(d.uniform(1, 100), 12) == 0.632069828842
    assert round(d.normal(1, 100), 12) == -0.77347546562


def test_keys_must_be_integers_or_strings() -> None:
    d = ObsNoise("n", {})
    d.reset(1)
    with pytest.raises(ValueError, match="needs a key"):
        d.normal()
    with pytest.raises(TypeError, match="integers or strings"):
        d.normal(1.5)


# ---------------------------------------------------------------- obs-noise


def test_noise_of_zero_changes_nothing(truth: list[Observation]) -> None:
    for field in measured_ue_fields():
        out = run_chain([ObsNoise("n", {"field": field, "sigma": 0})], truth)
        assert [typed(o) for o in out] == [typed(o) for o in truth], field


def test_noise_scales_with_sigma_and_reuses_the_draws(truth: list[Observation]) -> None:
    true = values(truth, "nr.sinr_db")
    one = values(
        run_chain([ObsNoise("n", {"field": "nr.sinr_db", "sigma": 1})], truth), "nr.sinr_db"
    )
    two = values(
        run_chain([ObsNoise("n", {"field": "nr.sinr_db", "sigma": 2})], truth), "nr.sinr_db"
    )
    errors = [(o[2] - t[2], w[2] - t[2]) for t, o, w in zip(true, one, two, strict=True)]
    assert all(math.isclose(e2, 2 * e1, abs_tol=1e-9) for e1, e2 in errors)
    sample = [e1 for e1, _ in errors]
    mean = sum(sample) / len(sample)
    sd = math.sqrt(sum((e - mean) ** 2 for e in sample) / (len(sample) - 1))
    assert abs(mean) < 0.15 and 0.85 < sd < 1.15  # N(0, 1) over 594 reports


def test_a_report_delivered_again_keeps_its_noise() -> None:
    noise = ObsNoise("n", {"field": "nr.sinr_db", "sigma": 3})
    out = run_chain(
        [noise], [observation(100, report(1, 100, 10.0)), observation(200, report(1, 100, 10.0))]
    )
    assert out[0].ues[1].nr.sinr_db == out[1].ues[1].nr.sinr_db != 10.0


def test_noise_keeps_counts_whole_and_not_negative() -> None:
    noise = ObsNoise("n", {"field": "nr.buffer_bytes", "sigma": 1000})
    obs = [
        observation(t, *(report(i, t, None, 10) for i in range(1, 7)))
        for t in range(100, 2100, 100)
    ]
    got = [v for _, _, v in values(run_chain([noise], obs), "nr.buffer_bytes")]
    assert all(isinstance(v, int) and v >= 0 for v in got)
    assert 0 in got and max(got) > 10


def test_a_missing_value_stays_missing() -> None:
    out = run_chain(
        [ObsNoise("n", {"field": "nr.sinr_db", "sigma": 3})],
        [observation(100, report(1, 100, None))],
    )
    assert out[0].ues[1].nr.sinr_db is None


# ---------------------------------------------------------------- obs-quantization


def test_quantization_rounds_to_multiples_of_the_step(truth: list[Observation]) -> None:
    out = run_chain([ObsQuantization("q", {"field": "nr.sinr_db", "step": 5})], truth)
    got = [v for _, _, v in values(out, "nr.sinr_db") if v is not None]
    assert got and all(v % 5 == 0 for v in got)
    true = [v for _, _, v in values(truth, "nr.sinr_db") if v is not None]
    assert all(abs(g - t) <= 2.5 for g, t in zip(got, true, strict=True))


def test_quantization_with_step_zero_changes_nothing(truth: list[Observation]) -> None:
    out = run_chain([ObsQuantization("q", {"field": "pdcp.tx_mbps", "step": 0})], truth)
    assert [typed(o) for o in out] == [typed(o) for o in truth]


def test_quantized_counts_stay_whole(truth: list[Observation]) -> None:
    out = run_chain([ObsQuantization("q", {"field": "pdcp.tx_packets", "step": 7.5})], truth)
    got = [v for _, _, v in values(out, "pdcp.tx_packets") if v is not None]
    assert got and all(isinstance(v, int) for v in got)


# ---------------------------------------------------------------- obs-loss


def lost_reports(out: list[Observation], truth: list[Observation]) -> set[tuple[int, int]]:
    """(imsi, t_ms) of the new reports that did not reach the agent."""
    lost = set()
    for delivered, true in zip(out, truth, strict=True):
        for imsi, ue in true.ues.items():
            got = delivered.ues.get(imsi)
            if ue.t_ms == true.t_ms and (got is None or got.t_ms != ue.t_ms):
                lost.add((imsi, ue.t_ms))
    return lost


def test_no_loss_changes_nothing(truth: list[Observation]) -> None:
    out = run_chain([ObsLoss("l", {"probability": 0})], truth)
    assert [typed(o) for o in out] == [typed(o) for o in truth]


def test_with_loss_one_nothing_arrives(truth: list[Observation]) -> None:
    out = run_chain([ObsLoss("l", {"probability": 1})], truth)
    assert all(o.ues == {} for o in out)


def test_lost_reports_leave_the_last_one_that_arrived(truth: list[Observation]) -> None:
    loss = ObsLoss("l", {"probability": 0.3})
    out = run_chain([loss], truth)
    lost = lost_reports(out, truth)
    assert loss.summary() == {"reports": 594, "reports_lost": len(lost)}
    assert 0.2 < len(lost) / 594 < 0.4
    for delivered, true in zip(out, truth, strict=True):
        for imsi, ue in delivered.ues.items():
            assert ue.t_ms <= true.t_ms
            if (imsi, true.ues[imsi].t_ms) not in lost:
                assert ue == typed(true)[imsi]
    first = {imsi for imsi in range(1, 7) if (imsi, 100) in lost}
    assert first and all(imsi not in out[0].ues for imsi in first)


def test_more_loss_loses_the_same_reports_and_more(truth: list[Observation]) -> None:
    lost = [
        lost_reports(run_chain([ObsLoss("l", {"probability": p})], truth), truth)
        for p in (0.1, 0.3, 0.6)
    ]
    assert lost[0] < lost[1] < lost[2]


def test_reset_starts_the_episode_over(truth: list[Observation]) -> None:
    loss = ObsLoss("l", {"probability": 0.5})
    assert run_chain([loss], truth) == run_chain([loss], truth)
    assert run_chain([loss], truth, seed=2) != run_chain([loss], truth, seed=1)


# ---------------------------------------------------------------- the chain


class Trace(ObservationDegradation):
    """Records the order in which degradations run."""

    calls: ClassVar[list[str]] = []

    def degrade(self, obs: Observation) -> Observation:
        Trace.calls.append(self.name)
        return obs


class Late(Trace):
    stage = Stage.TRANSPORT


class Coarse(Trace):
    stage = Stage.ENCODE


class Noisy(Trace):
    stage = Stage.MEASURE


def test_the_chain_runs_by_stage_whatever_the_file_order(truth: list[Observation]) -> None:
    Trace.calls = []
    run_chain(
        [Late("late", {}), Coarse("coarse", {}), Noisy("noisy", {}), Late("late2", {})], truth[:1]
    )
    assert Trace.calls == ["noisy", "coarse", "late", "late2"]


def test_with_degradations_agents_get_typed_reports_only(truth: list[Observation]) -> None:
    assert truth[0].kpm and all(ue.raw for ue in truth[0].ues.values())
    out = run_chain([ObsLoss("l", {"probability": 0})], truth[:1])[0]
    assert out.kpm == {} and all(ue.raw == {} for ue in out.ues.values())
    assert truth[0].kpm and all(ue.raw for ue in truth[0].ues.values())  # truth untouched
    assert run_chain([], truth[:1])[0] is truth[0]


class Broken(ObservationDegradation):
    stage = Stage.MEASURE

    def degrade(self, obs: Observation) -> Observation:
        if self.params.get("wrong_type"):
            return obs.ues  # type: ignore[return-value]
        raise ZeroDivisionError("boom")


def test_errors_name_the_degradation_and_the_time(truth: list[Observation]) -> None:
    with pytest.raises(DegradationError, match=r"'broken' failed at t=100 ms: boom"):
        run_chain([Broken("broken", {})], truth[:1])
    with pytest.raises(DegradationError, match=r"'broken' returned dict at t=100 ms"):
        run_chain([Broken("broken", {"wrong_type": True})], truth[:1])


class NoStage(ObservationDegradation):
    def degrade(self, obs: Observation) -> Observation:
        return obs


def test_a_degradation_must_declare_its_stage() -> None:
    with pytest.raises(DegradationError, match="must declare a stage"):
        ObservationChain([NoStage("x", {})])


class Offset(FieldDegradation):
    """What a user's own degradation looks like: one method."""

    stage = Stage.MEASURE

    def degrade_value(self, value: float, report: UeReport) -> float:
        return value + float(self.params.get("offset", 0))


def test_a_field_degradation_needs_only_degrade_value(truth: list[Observation]) -> None:
    out = run_chain([Offset("o", {"field": "pdcp.delay_ms", "offset": 2.5})], truth)
    for (_, _, got), (_, _, true) in zip(
        values(out, "pdcp.delay_ms"), values(truth, "pdcp.delay_ms"), strict=True
    ):
        assert got == (None if true is None else true + 2.5)
    assert Offset.check_params({"field": "pdcp.lte_share"}) == [
        "field: 'pdcp.lte_share'; one of " + ", ".join(measured_ue_fields())
    ]


# ---------------------------------------------------------------- configuration


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    """A copy of configs/ to add files to."""
    import shutil

    shutil.copytree(CONFIGS, tmp_path / "configs")
    return tmp_path / "configs"


def test_the_experiment_resolves_its_degradations(configs: Path) -> None:
    write(
        configs / "degradations" / "noisy-sinr.yaml",
        "schema_version: 1\nname: noisy-sinr\nkind: obs-noise\n"
        "params: {field: nr.sinr_db, sigma: 2}\nlabels: {cause: sensor, level: 2}\n",
    )
    resolved = load_experiment(
        configs / "experiments" / "replay-a.yaml",
        ["degradations=[{ref: noisy-sinr, params: {sigma: 4}, labels: {level: 4}}, "
         "{ref: noisy-sinr, name: noisy-delay, params: {field: pdcp.delay_ms}}]"],
    )  # fmt: skip
    got = [(d.name, d.params, d.labels) for d in resolved.degradations]
    assert got == [
        ("noisy-sinr", {"field": "nr.sinr_db", "sigma": 4}, {"cause": "sensor", "level": 4}),
        ("noisy-delay", {"field": "pdcp.delay_ms", "sigma": 2}, {"cause": "sensor", "level": 2}),
    ]
    assert {d.kind for d in resolved.degradations} == {"obs-noise"}


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ("[{ref: obs-noise}, {ref: obs-noise}]", "the name 'obs-noise' is used twice"),
        (
            "[{ref: obs-loss, params: {probability: 2}}]",
            "params.probability: 2 must be between 0 and 1",
        ),
        ("[{ref: obs-noise, params: {field: x}}]", "params.field: 'x'; one of nr.sinr_db"),
        ("[{ref: obs-quantization, params: {step: fine}}]", "params.step: required, a number"),
        ("[{ref: missing}]", "file not found"),
        ("[{ref: obs-loss, typo: 1}]", "degradations.0.typo"),
    ],
)
def test_configuration_errors_are_clear(override: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message.replace(".", r"\.").replace("[", r"\[")):
        load_experiment(REPLAY_A, [f"degradations={override}"])


def test_a_kind_must_be_an_observation_degradation_with_a_stage(configs: Path) -> None:
    for kind, message in (
        ("fixed-split", "unknown degradation"),
        ("tests.unit.test_degradations:Agentish", "is not a subclass of Degradation"),
        ("tests.unit.test_degradations:NoStage", "must set stage"),
    ):
        write(
            configs / "degradations" / "mine.yaml", f"schema_version: 1\nname: mine\nkind: {kind}\n"
        )
        with pytest.raises(ConfigError, match=message):
            load_experiment(
                configs / "experiments" / "replay-a.yaml", ["degradations=[{ref: mine}]"]
            )


class Agentish:
    """Not a degradation at all."""


def test_validate_shows_the_order_they_act_in(capsys: pytest.CaptureFixture[str]) -> None:
    from deltasim.cli import main

    order = "degradations=[{ref: obs-loss}, {ref: obs-quantization}, {ref: obs-noise}]"
    assert main(["validate", str(REPLAY_A), "--set", order]) == 0
    out = capsys.readouterr().out
    assert out.endswith(
        "degradations, in the order they act:\n  obs-noise (measure)\n"
        "  obs-quantization (encode)\n  obs-loss (transport)\n"
    )


def test_every_builtin_has_a_config_file_and_a_reference_row() -> None:
    names = set(registry.names())
    assert {"obs-noise", "obs-quantization", "obs-loss"} <= names
    page = (REPO / "docs" / "reference" / "degradations.md").read_text()
    for name in names:
        assert f"| `{name}` |" in page, name
        resolved = load_experiment(REPLAY_A, [f"degradations=[{{ref: {name}}}]"])
        assert resolved.degradations[0].kind == name


# ---------------------------------------------------------------- runs


def actions(run_dir: Path) -> list[dict[str, str]]:
    with (run_dir / "seed-0001" / "actions.csv").open() as fh:
        return list(csv.DictReader(fh))


NULL_LEVELS = (
    "degradations=[{ref: obs-noise, params: {sigma: 0}},"
    " {ref: obs-quantization, params: {step: 0}},"
    " {ref: obs-loss, params: {probability: 0}}]"
)
SOME_LEVELS = (
    "degradations=[{ref: obs-noise, params: {sigma: 5}},"
    " {ref: obs-loss, params: {probability: 0.4}, labels: {group: test}}]"
)


def test_degradations_at_level_zero_change_no_decision(tmp_path: Path) -> None:
    plain = run_experiment(load_experiment(REPLAY_A), output_root=tmp_path / "a")
    null = run_experiment(load_experiment(REPLAY_A, [NULL_LEVELS]), output_root=tmp_path / "b")
    assert actions(null) == actions(plain)


def test_a_degraded_run_is_reproducible_and_says_what_was_degraded(tmp_path: Path) -> None:
    resolved = load_experiment(REPLAY_A, [SOME_LEVELS])
    first = run_experiment(resolved, output_root=tmp_path / "a")
    second = run_experiment(resolved, output_root=tmp_path / "b")
    assert actions(first) == actions(second)
    assert [a["k"] for a in actions(first)] != ["1"] * 6  # loss delayed some first reports
    episode = json.loads((first / "seed-0001" / "episode.json").read_text())
    assert episode["status"] == "ok"
    assert set(episode["degradations"]) == {"obs-noise", "obs-loss"}
    assert episode["degradations"]["obs-loss"]["reports"] == 594
    manifest = json.loads((first / "manifest.json").read_text())
    assert [(d["name"], d["labels"]) for d in manifest["degradations"]] == [
        ("obs-noise", {}),
        ("obs-loss", {"group": "test"}),
    ]
    assert "degradations" in (first / "config.resolved.yaml").read_text()


class Spy(Agent):
    """Remembers what it was given."""

    def reset(self, seed: int) -> None:
        self.seen: list[Observation] = []

    def decide(self, obs: Observation) -> Sequence[Action]:
        self.seen.append(obs)
        return []


def spy_run(tmp_path: Path, degradations: Sequence[ObservationDegradation]) -> Spy:
    spy = Spy("spy", {})
    env = EdgeAgenticEnv(ReplayBackend(REPO / RECORDING, 100, 1000), degradations)
    tmp_path.mkdir()
    run_episode(env, [spy], 1, tmp_path, 100)
    return spy


def test_agents_cannot_read_the_truth_under_degradation(tmp_path: Path) -> None:
    plain = spy_run(tmp_path / "a", [])
    assert all(o.kpm for o in plain.seen)
    noisy = spy_run(tmp_path / "b", [ObsNoise("n", {"field": "nr.sinr_db", "sigma": 1})])
    assert all(o.kpm == {} and all(ue.raw == {} for ue in o.ues.values()) for o in noisy.seen)
    true = [ue.nr.sinr_db for o in plain.seen for ue in o.ues.values()]
    seen = [ue.nr.sinr_db for o in noisy.seen for ue in o.ues.values()]
    assert all(a != b for a, b in zip(true, seen, strict=True) if a is not None)


def test_steps_csv_keeps_the_true_kpm_rows(tmp_path: Path) -> None:
    plain = run_experiment(load_experiment(REPLAY_A), output_root=tmp_path / "a")
    lossy = run_experiment(
        load_experiment(REPLAY_A, ["degradations=[{ref: obs-loss, params: {probability: 1}}]"]),
        output_root=tmp_path / "b",
    )
    steps = [(p / "seed-0001" / "steps.csv").read_text().splitlines() for p in (plain, lossy)]
    assert [line.split(",")[:4] for line in steps[0]] == [line.split(",")[:4] for line in steps[1]]
    assert actions(lossy) == []
