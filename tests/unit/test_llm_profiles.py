# SPDX-License-Identifier: GPL-2.0-or-later
"""LLM profiles (F3): schema, study values, the device and model checks, and Δ_inf."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from deltasim.config import ConfigError
from deltasim.edge.inference import inference_cost, inference_power_w, rates
from deltasim.edge.loader import (
    check_edge_file,
    load_device_profile,
    load_llm_profile,
    load_profile,
)
from deltasim.edge.profiles import MeasuredLlmProfile, TheoreticalLlmProfile
from deltasim.edge.sources import study_problems
from tests.conftest import CONFIGS, REPO
from tests.unit.edge_helpers import measured, theoretical, v, write_config

MODEL = "models/Qwen3-1.7B-Q4_K_M.gguf"
SIZE = 1282439264  # its size in data/registry.toml


def measured_llm(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "name": "llm",
        "type": "llm",
        "mode": "measured",
        "model": {"file": MODEL},
        "device": "server",
        "t0_ms": v(2.0),
        "prefill_tokens_per_s": v(200.0),
        "decode_tokens_per_s": v(20.0),
    }
    data.update(changes)
    return data


def theoretical_llm(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "name": "llm",
        "type": "llm",
        "mode": "theoretical",
        "model": {"file": MODEL, "params": v(1e9), "bytes": v(1_000_000_000)},
        "device": "server",
        "peak_flops": v(1e12),
        "memory_bandwidth_bytes_per_s": v(50e9),
        "efficiency_flops": v(0.5),
        "efficiency_bandwidth": v(0.4),
    }
    data.update(changes)
    return data


def setup_configs(tmp_path: Path, llm: dict[str, Any], device: dict[str, Any]) -> Path:
    """configs/profiles with the LLM profile and its device, and data/registry.toml."""
    configs = tmp_path / "configs"
    write_config(configs, "profiles", device)
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", tmp_path / "data")
    return write_config(configs, "profiles", llm)


def device_data(model: Any) -> dict[str, Any]:
    return {**model.model_dump(mode="json"), "name": "server"}


# ---------------------------------------------------------------- schema


def test_the_theoretical_mode_needs_the_parameters(tmp_path: Path) -> None:
    data = theoretical_llm(model={"file": MODEL})
    with pytest.raises(ConfigError) as err:
        load_profile(write_config(tmp_path, "profiles", data))
    assert err.value.problems == [
        "(top level): model.params: the theoretical mode needs P, the parameters outside the "
        "embeddings (the model card's non-embedding count)"
    ]


def test_a_fitted_range_is_lowest_then_highest(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as err:
        load_profile(write_config(tmp_path, "profiles", measured_llm(fitted_n_in=[512, 128])))
    assert err.value.problems == ["(top level): fitted_n_in: [512, 128] is not [lowest, highest]"]


def test_an_llm_profile_is_not_a_device_profile() -> None:
    with pytest.raises(ConfigError) as err:
        load_device_profile(CONFIGS / "profiles" / "qwen3-8b-ryzen-5-5500.yaml")
    assert err.value.problems == ["type: a device profile is needed here, not an LLM one"]
    with pytest.raises(ConfigError) as err:
        load_llm_profile(CONFIGS / "profiles" / "ryzen-5-5500.yaml")
    assert err.value.problems == ["type: an LLM profile is needed here, not a device one"]


# ---------------------------------------------------------------- checks across files


def test_a_measured_device_needs_the_power_of_an_inference(tmp_path: Path) -> None:
    path = setup_configs(tmp_path, measured_llm(), device_data(measured()))
    with pytest.raises(ConfigError) as err:
        check_edge_file(path)
    assert err.value.problems == [
        "power_w: device 'server' is measured (per task class), so give the device's "
        "average power during an inference, with its source"
    ]
    path = setup_configs(tmp_path / "2", measured_llm(power_w=v(0.5)), device_data(measured()))
    with pytest.raises(ConfigError) as err:
        check_edge_file(path)
    assert err.value.problems == ["power_w: 0.5 W is below the idle power of device 'server' (1 W)"]
    path = setup_configs(tmp_path / "3", measured_llm(power_w=v(4.0)), device_data(measured()))
    assert "3 W above idle" in check_edge_file(path).summary


def test_a_theoretical_device_gives_the_power_itself(tmp_path: Path) -> None:
    path = setup_configs(tmp_path, measured_llm(power_w=v(4.0)), device_data(theoretical()))
    with pytest.raises(ConfigError) as err:
        check_edge_file(path)
    assert err.value.problems == [
        "power_w: device 'server' is theoretical, and its power model gives the power of an "
        "inference; remove power_w"
    ]


def test_the_device_and_the_model_must_exist(tmp_path: Path) -> None:
    llm = measured_llm(device="nowhere", model={"file": "models/Qwen3-1.7B.gguf"})
    path = setup_configs(tmp_path, llm, device_data(theoretical()))
    with pytest.raises(ConfigError) as err:
        check_edge_file(path)
    assert err.value.problems == [
        f"device: there is no device profile file {tmp_path / 'configs/profiles/nowhere.yaml'}",
        "model.file: 'models/Qwen3-1.7B.gguf' is not an entry of "
        f"{tmp_path / 'data/registry.toml'}; did you mean '{MODEL}'?",
    ]


def test_the_bytes_of_the_weights_default_to_the_registry(tmp_path: Path) -> None:
    llm = theoretical_llm(model={"file": MODEL, "params": v(1e9)})
    path = setup_configs(tmp_path, llm, device_data(theoretical()))
    check = check_edge_file(path)
    # decode: 0.4 x 50e9 / 1282439264 bytes = 15.6 tokens/s
    assert "decode 15.6 tokens/s" in check.summary


# ---------------------------------------------------------------- study values


def test_a_study_value_must_be_the_files(tmp_path: Path) -> None:
    (tmp_path / "studies").mkdir()
    (tmp_path / "studies" / "fit.json").write_text(json.dumps({"m/1.7b": {"r_p": 224.0076}}))

    def problems(value: float, where: str, study: str = "studies/fit.json") -> list[str]:
        source = {"study": study, "where": where}
        data = measured_llm(prefill_tokens_per_s={"value": value, "source": source})
        return study_problems(MeasuredLlmProfile.model_validate(data), tmp_path)

    assert problems(224.0, "/m~11.7b/r_p") == []  # rounded, within 0.1 %
    assert problems(230.0, "/m~11.7b/r_p") == [
        "prefill_tokens_per_s: 230.0 is not the value of studies/fit.json at /m~11.7b/r_p "
        "(224.0076); copy it again from the study"
    ]
    assert problems(224.0, "/m~11.7b/r_d") == [
        "prefill_tokens_per_s: study studies/fit.json has no number at /m~11.7b/r_d"
    ]
    assert problems(224.0, "/x", "studies/none.json") == [
        f"prefill_tokens_per_s: study studies/none.json is not a file under {tmp_path}"
    ]


def test_the_library_cites_the_spikes_fit() -> None:
    profile = load_llm_profile(CONFIGS / "profiles" / "qwen3-1-7b-ryzen-5-5500.yaml")
    assert study_problems(profile, REPO) == []
    changed = profile.model_copy(
        update={"decode_tokens_per_s": profile.decode_tokens_per_s.model_copy(update={"value": 30})}
    )
    assert len(study_problems(changed, REPO)) == 1


# ---------------------------------------------------------------- Δ_inf


def test_measured_inference_time_sums_the_calls() -> None:
    profile = MeasuredLlmProfile.model_validate(measured_llm())
    cost = inference_cost(profile, theoretical(), [(300, 30), (100, 10)], None)
    assert (cost.calls, cost.n_in, cost.n_out) == (2, 400, 40)
    assert cost.t0_ns == 4_000_000  # 2 calls x 2 ms
    assert cost.prefill_ns == 2_000_000_000  # 400 / 200 tokens/s
    assert cost.decode_ns == 2_000_000_000  # 40 / 20 tokens/s
    assert cost.exec_ns == 4_004_000_000
    # theoretical() is linear, 10 W idle and 50 W with its 1 slot busy
    assert cost.task_power_w == 40.0
    assert cost.incremental_energy_j == pytest.approx(40.0 * 4.004)


def test_each_part_is_rounded_to_the_nanosecond() -> None:
    profile = MeasuredLlmProfile.model_validate(
        measured_llm(t0_ms=v(1.0000004), decode_tokens_per_s=v(3.0))
    )
    cost = inference_cost(profile, theoretical(), [(1, 1)], None)
    assert cost.t0_ns == 1_000_000  # 1.0000004 ms
    assert cost.decode_ns == 333_333_333  # 1/3 s
    assert cost.exec_ns == cost.t0_ns + cost.prefill_ns + cost.decode_ns


def test_a_decision_without_calls_costs_nothing() -> None:
    profile = MeasuredLlmProfile.model_validate(measured_llm())
    assert inference_cost(profile, theoretical(), [], None).exec_ns == 0


def test_theoretical_inference_time_is_a_roofline() -> None:
    profile = TheoreticalLlmProfile.model_validate(theoretical_llm())
    t0, prefill, decode = rates(profile, 1_000_000_000)
    assert t0 == 0
    assert prefill == pytest.approx(0.5 * 1e12 / (2 * 1e9))  # 250 tokens/s
    assert decode == pytest.approx(0.4 * 50e9 / 1e9)  # 20 tokens/s
    cost = inference_cost(profile, theoretical(kappa=1e-27, max_w=None), [(500, 20)], 10**9)
    assert (cost.t0_ns, cost.prefill_ns, cost.decode_ns) == (0, 2 * 10**9, 10**9)
    assert cost.task_power_w == pytest.approx(1e-27 * 4 * 2e9**3)  # κ·n_t·f³


def test_a_measured_device_uses_power_w() -> None:
    profile = MeasuredLlmProfile.model_validate(measured_llm(power_w=v(3.5)))
    assert inference_power_w(profile, measured(idle_w=1.0)) == 2.5
