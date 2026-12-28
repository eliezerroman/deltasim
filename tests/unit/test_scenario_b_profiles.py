# SPDX-License-Identifier: GPL-2.0-or-later
"""Scenario B's files hold what their sources say (PR 7).

The two theoretical LLM profiles take η_F and η_B from the author's
measurement of Qwen3-1.7B on the Ryzen 5 5500; the same η must predict the
measured Qwen3-8B closely, which is the check of the method. The links of
scenario-b.yaml are worked out from Xu et al. (IMC '21).
"""

from __future__ import annotations

import pytest
import yaml

from deltasim.config import load_experiment
from deltasim.data import load_registry
from deltasim.edge.loader import load_profile
from deltasim.edge.profiles import MeasuredLlmProfile, TheoreticalLlmProfile
from tests.conftest import CONFIGS, REPO

PROFILES = CONFIGS / "profiles"
F_RYZEN = 6 * 3.6e9 * 32  # cores x base clock x FP32 FLOP per cycle (two 256-bit FMA)
B_RYZEN = 2 * 8 * 2400e6  # the author's two channels of DDR4-2400, 8 B each
PARAMS = {"Qwen3-1.7B": 1.4e9, "Qwen3-8B": 6.95e9}  # non-embedding, the model cards


def size(file: str) -> int:
    entry = load_registry(REPO / "data")[file].size
    assert entry is not None
    return entry


def measured(name: str) -> MeasuredLlmProfile:
    profile = load_profile(PROFILES / f"{name}.yaml")
    assert isinstance(profile, MeasuredLlmProfile)
    return profile


@pytest.mark.parametrize("name", ["qwen3-1-7b-xeon-e5645", "qwen3-1-7b-raspberry-pi-4"])
def test_the_efficiencies_are_the_ryzen_measurement(name: str) -> None:
    profile = load_profile(PROFILES / f"{name}.yaml")
    assert isinstance(profile, TheoreticalLlmProfile)
    ryzen = measured("qwen3-1-7b-ryzen-5-5500")
    s = size("models/Qwen3-1.7B-Q4_K_M.gguf")
    eta_f = 2 * PARAMS["Qwen3-1.7B"] * ryzen.prefill_tokens_per_s.value / F_RYZEN
    eta_b = ryzen.decode_tokens_per_s.value * s / B_RYZEN
    assert profile.efficiency_flops.value == round(eta_f, 3)
    assert profile.efficiency_bandwidth.value == round(eta_b, 3)


def test_the_same_efficiencies_predict_the_measured_8b() -> None:
    small = measured("qwen3-1-7b-ryzen-5-5500")
    big = measured("qwen3-8b-ryzen-5-5500")
    s_small = size("models/Qwen3-1.7B-Q4_K_M.gguf")
    s_big = size("models/Qwen3-8B-Q4_K_M.gguf")
    eta_f = 2 * PARAMS["Qwen3-1.7B"] * small.prefill_tokens_per_s.value / F_RYZEN
    eta_b = small.decode_tokens_per_s.value * s_small / B_RYZEN
    prefill = eta_f * F_RYZEN / (2 * PARAMS["Qwen3-8B"])
    decode = eta_b * B_RYZEN / s_big
    assert prefill / big.prefill_tokens_per_s.value - 1 == pytest.approx(-0.086, abs=0.01)
    assert decode / big.decode_tokens_per_s.value - 1 == pytest.approx(0.022, abs=0.01)


def test_the_links_are_worked_out_from_the_measured_rtts() -> None:
    hosts = yaml.safe_load((CONFIGS / "scenarios" / "scenario-b.yaml").read_text())["edge"]["hosts"]
    rtt_edge_ms, cloud_over_edge = 11.7, 1.35  # 5G medians, xu2021cloud section 3.1
    after_three_hops = {"mec": 0.021, "cloud": 0.178}  # xu2021cloud Table 3, 5G
    assert hosts["mec"]["delay_ms"] == round(rtt_edge_ms * after_three_hops["mec"] / 2, 3)
    assert hosts["cloud"]["delay_ms"] == round(
        rtt_edge_ms * cloud_over_edge * after_three_hops["cloud"] / 2, 3
    )


@pytest.mark.parametrize(
    "name",
    sorted(p.stem for p in (CONFIGS / "experiments").glob("f3-b-*.yaml")),
)
def test_every_variant_shares_the_scenario_and_its_edge(name: str) -> None:
    resolved = load_experiment(CONFIGS / "experiments" / f"{name}.yaml")
    reference = load_experiment(CONFIGS / "experiments" / "f3-b-fixed-placement.yaml")
    assert resolved.edge is not None and reference.edge is not None
    assert resolved.scenario_name == reference.scenario_name == "scenario-b"
    assert resolved.ns3_args == reference.ns3_args
    assert resolved.edge.model_dump() == reference.edge.model_dump()
    assert resolved.edge.initial_target == "mec"


def test_scenario_b_runs_scenario_a_program() -> None:
    a = yaml.safe_load((CONFIGS / "scenarios" / "scenario-a.yaml").read_text())
    b = yaml.safe_load((CONFIGS / "scenarios" / "scenario-b.yaml").read_text())
    assert b["program"] == a["program"] and b["fixed"] == a["fixed"]
    assert {k: v["ns3"] for k, v in b["params"].items()} == {
        k: v["ns3"] for k, v in a["params"].items()
    }
