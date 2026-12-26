# SPDX-License-Identifier: GPL-2.0-or-later
"""decision_ms: profile, llm_profile and runs_on in an experiment (F3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.config import ConfigError, load_experiment
from deltasim.outputs.manifest import canonical_config
from tests.unit.llm_helpers import LLM, ON_MEC, ON_UE, llm_configs

PROFILE = ["agents.0.decision_ms=profile", f"agents.0.llm_profile={ON_MEC}"]
MEASURED = "llm_profile=qwen3-1-7b-ryzen-5-5500"


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    return llm_configs(tmp_path)


def load(configs: Path, experiment: str, *overrides: str):  # type: ignore[no-untyped-def]
    return load_experiment(configs / "experiments" / f"{experiment}.yaml", list(overrides), configs)


def problems(configs: Path, experiment: str, *overrides: str) -> list[str]:
    with pytest.raises(ConfigError) as err:
        load(configs, experiment, *overrides)
    return err.value.problems


def test_a_profile_agent_keeps_a_copy_of_its_profile(configs: Path) -> None:
    resolved = load(configs, "f0-noop", LLM, "agents.0.decision_ms=profile", f"agents.0.{MEASURED}")
    (agent,) = resolved.agents
    assert (agent.decision_ms, agent.llm_profile, agent.runs_on) == (
        "profile",
        "qwen3-1-7b-ryzen-5-5500",
        None,
    )
    assert resolved.llm is not None
    copy = resolved.llm.profiles["qwen3-1-7b-ryzen-5-5500"]
    assert copy.profile["decode_tokens_per_s"]["value"] == 27.81
    assert copy.device["name"] == "ryzen-5-5500"
    assert copy.weights_bytes == 1282439264  # the registry's size
    text = canonical_config(resolved)
    assert "decision_ms: profile" in text and "runs_on" not in text


def test_without_profiles_the_config_is_unchanged(configs: Path) -> None:
    text = canonical_config(load(configs, "f0-noop", LLM))
    assert "profiles" not in text and "llm_profile" not in text and "runs_on" not in text


def test_an_agent_on_a_host(configs: Path) -> None:
    resolved = load(configs, "f2-fixed-placement", LLM, *PROFILE, "agents.0.runs_on=mec")
    assert resolved.agents[0].runs_on == "mec"
    assert resolved.llm is not None and ON_MEC in resolved.llm.profiles


def test_the_profile_must_be_the_ues(configs: Path) -> None:
    found = problems(
        configs,
        "f2-greedy-latency",
        LLM,
        "agents.0.decision_ms=profile",
        f"agents.0.llm_profile={ON_UE}",
        "agents.0.runs_on=device",
        "edge.ue_profile=jetson-nano-tensorrt",
    )
    assert found == [
        f"agents.0.llm_profile: profile '{ON_UE}' runs on device profile "
        "'raspberry-pi-4-fp32', but every UE (edge.ue_profile) is 'jetson-nano-tensorrt'"
    ]


def test_an_agent_on_every_ue(configs: Path) -> None:
    resolved = load(
        configs,
        "f2-greedy-latency",
        LLM,
        "agents.0.decision_ms=profile",
        f"agents.0.llm_profile={ON_UE}",
        "agents.0.runs_on=device",
    )
    assert resolved.agents[0].runs_on == "device"


@pytest.mark.parametrize(
    ("experiment", "overrides", "expected"),
    [
        (
            "f0-noop",
            [LLM, "agents.0.decision_ms=profile"],
            "agents.0.llm_profile: decision_ms: profile needs the agent's LLM profile "
            "(configs/profiles/<name>.yaml of type llm)",
        ),
        (
            "f0-noop",
            ["agents.0.decision_ms=profile", f"agents.0.{MEASURED}"],
            "agents.0.decision_ms: profile needs an llm section, with the model the agent asks",
        ),
        (
            "f0-noop",
            [LLM, f"agents.0.{MEASURED}"],
            "agents.0.llm_profile: used only with decision_ms: profile",
        ),
        (
            "f0-noop",
            [LLM, *PROFILE, "agents.0.runs_on=mec"],
            "agents.0.runs_on: needs an edge section, with its nodes",
        ),
        (
            "f2-fixed-placement",
            [LLM, "agents.0.runs_on=mec"],
            "agents.0.runs_on: needs decision_ms: profile; a fixed decision_ms does not "
            "occupy a node",
        ),
        (
            "f2-fixed-placement",
            [LLM, *PROFILE, "agents.0.runs_on=edge"],
            "agents.0.runs_on: 'edge' is neither 'device' nor a host of edge.hosts (mec, cloud)",
        ),
        (
            "f2-fixed-placement",
            [
                LLM,
                "agents.0.decision_ms=profile",
                f"agents.0.llm_profile={ON_UE}",
                "agents.0.runs_on=device",
                "edge.ue_profile=raspberry-pi-4-fp32",
            ],
            "agents.0.runs_on: device runs one instance of the agent per UE, each deciding the "
            "tasks of its UE, so 'fixed-placement' must decide per task (TaskAgent)",
        ),
        (
            "f2-fixed-placement",
            [LLM, "agents.0.decision_ms=profile", f"agents.0.{MEASURED}", "agents.0.runs_on=mec"],
            "agents.0.llm_profile: profile 'qwen3-1-7b-ryzen-5-5500' runs on device profile "
            "'ryzen-5-5500', but host 'mec' (edge.hosts.mec) is 'xeon-e5645'",
        ),
        (
            "f0-noop",
            [LLM, "agents.0.decision_ms=profile", "agents.0.llm_profile=nowhere"],
            "agents.0.llm_profile: there is no file",
        ),
        (
            "f0-noop",
            [
                LLM,
                "llm.models.0.file=models/Qwen3-8B-Q4_K_M.gguf",
                "agents.0.decision_ms=profile",
                f"agents.0.{MEASURED}",
            ],
            "agents.0.llm_profile: profile 'qwen3-1-7b-ryzen-5-5500' is for "
            "models/Qwen3-1.7B-Q4_K_M.gguf, which no entry of llm.models names "
            "(models/Qwen3-8B-Q4_K_M.gguf)",
        ),
    ],
)
def test_bad_agent_settings_are_explained(
    configs: Path, experiment: str, overrides: list[str], expected: str
) -> None:
    found = problems(configs, experiment, *overrides)
    assert len(found) == 1, found
    assert found[0].startswith(expected), found


def test_no_agent_has_a_bound_on_its_decision_time(configs: Path) -> None:
    # a busy agent skips steps or queues tasks (ADR-0003, decision 2)
    load(configs, "f0-noop", LLM, "agents.0.decision_ms=profile", f"agents.0.{MEASURED}")
    assert load(configs, "f0-noop", "agents.0.decision_ms=150").agents[0].decision_ms == 150


OBS_DELAY = "degradations=[{ref: obs-delay, params: {delay_ms: %s}}]"


def test_an_agent_on_a_host_sees_its_observations_within_its_period(configs: Path) -> None:
    on_mec = [LLM, *PROFILE, "agents.0.runs_on=mec"]
    load(configs, "f2-fixed-placement", *on_mec, OBS_DELAY % 99.5)
    found = problems(configs, "f2-fixed-placement", *on_mec, OBS_DELAY % 100)
    assert found == [
        "agents.0.runs_on: the observations reach agent 'fixed-placement' 100 ms late "
        "(obs-delay), not less than its period (100 ms), so its decision has not entered the "
        "queue of 'mec' when its next step comes and whether it is busy then is not known. "
        "Not modelled; lengthen period_ms beyond 100 ms, or shorten the delay"
    ]
    load(configs, "f2-fixed-placement", *on_mec, OBS_DELAY % 100, "agents.0.period_ms=200")
    load(configs, "f2-fixed-placement", LLM, *PROFILE, OBS_DELAY % 100)  # no node


def test_an_agent_per_task_may_see_its_observations_late(configs: Path) -> None:
    load(configs, "f2-greedy-latency", LLM, *PROFILE, "agents.0.runs_on=mec", OBS_DELAY % 500)
