# SPDX-License-Identifier: GPL-2.0-or-later
"""Time and energy of a decision's inference: pure functions of an LLM profile.

A decision may call the LLM several times; its inference is one job with the
tokens of all its calls (ADR-0003, decision 3 of the PR 4 plan):

- measured: Δ_inf = calls·t_0 + Σn_in/r_p + Σn_out/r_d;
- theoretical: Δ_inf = 2·P·Σn_in/(η_F·F) + Σn_out·S/(η_B·B), with t_0 = 0
  (``kaplan2020scaling`` for 2·P per token).

n_in is ``usage.prompt_tokens`` and n_out ``usage.completion_tokens`` of the
cached answers, so Δ_inf is the same on any machine. Each part (t_0, prefill,
decode) is rounded to the nanosecond, and Δ_inf is their sum.

The job adds p_i to its node's power while it runs, like a task
(deltasim.edge.compute): the device's power model when the device is
theoretical, ``power_w`` − P_idle when it is measured.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from deltasim.edge.compute import NS_PER_S, theoretical_task_power
from deltasim.edge.profiles import (
    DeviceProfile,
    LlmProfile,
    MeasuredLlmProfile,
    MeasuredProfile,
)

__all__ = [
    "InferenceCost",
    "inference_cost",
    "inference_power_w",
    "llm_profile_problems",
    "model_bytes",
    "rates",
]


@dataclass(frozen=True)
class InferenceCost:
    """The inference of one decision on its LLM profile.

    Attributes:
        calls: LLM calls of the decision.
        n_in, n_out: their prompt and completion tokens, summed.
        t0_ns, prefill_ns, decode_ns: the parts of Δ_inf, each rounded to ns.
        task_power_w: p_i, the power the job adds to its node while it runs.
    """

    calls: int
    n_in: int
    n_out: int
    t0_ns: int
    prefill_ns: int
    decode_ns: int
    task_power_w: float

    @property
    def exec_ns(self) -> int:
        """Δ_inf: the time the job holds a slot."""
        return self.t0_ns + self.prefill_ns + self.decode_ns

    @property
    def incremental_energy_j(self) -> float:
        """p_i·Δ_inf: the energy the node spends above idle on the job."""
        return self.task_power_w * self.exec_ns / NS_PER_S


def model_bytes(profile: LlmProfile, registry_size: int | None) -> int | None:
    """S: the profile's ``model.bytes``, else the size of the registry's entry."""
    if profile.model.bytes is not None:
        return profile.model.bytes.value
    return registry_size


def rates(profile: LlmProfile, weights_bytes: int | None) -> tuple[float, float, float]:
    """(t_0 in s, prefill tokens/s, decode tokens/s) of the profile."""
    if isinstance(profile, MeasuredLlmProfile):
        return (
            profile.t0_ms.value / 1000,
            profile.prefill_tokens_per_s.value,
            profile.decode_tokens_per_s.value,
        )
    if weights_bytes is None:
        raise ValueError(f"LLM profile '{profile.name}': S, the bytes of the weights, is unknown")
    assert profile.model.params is not None, "checked by TheoreticalLlmProfile"
    prefill = (
        profile.efficiency_flops.value * profile.peak_flops.value / (2 * profile.model.params.value)
    )
    decode = (
        profile.efficiency_bandwidth.value
        * profile.memory_bandwidth_bytes_per_s.value
        / weights_bytes
    )
    return 0.0, prefill, decode


def inference_power_w(profile: LlmProfile, device: DeviceProfile) -> float:
    """p_i of an inference on the device (its power above idle)."""
    if isinstance(device, MeasuredProfile):
        if profile.power_w is None:
            raise ValueError(
                f"LLM profile '{profile.name}': device '{device.name}' is measured, so "
                "power_w is needed"
            )
        return profile.power_w.value - device.idle_power_w.value
    return theoretical_task_power(device)


def inference_cost(
    profile: LlmProfile,
    device: DeviceProfile,
    calls: Sequence[tuple[int, int]],
    weights_bytes: int | None,
) -> InferenceCost:
    """The job of a decision whose calls had these (n_in, n_out)."""
    n_in = sum(c[0] for c in calls)
    n_out = sum(c[1] for c in calls)
    t0_s, prefill, decode = rates(profile, weights_bytes)
    return InferenceCost(
        calls=len(calls),
        n_in=n_in,
        n_out=n_out,
        t0_ns=round(len(calls) * t0_s * NS_PER_S),
        prefill_ns=round(n_in / prefill * NS_PER_S),
        decode_ns=round(n_out / decode * NS_PER_S),
        task_power_w=inference_power_w(profile, device),
    )


def llm_profile_problems(
    profile: LlmProfile, device: DeviceProfile, registry_size: int | None
) -> list[str]:
    """What is wrong between an LLM profile, its device and the model's registry entry."""
    problems = []
    if device.name != profile.device:
        problems.append(f"device: '{profile.device}' is not '{device.name}'")
    if isinstance(device, MeasuredProfile):
        if profile.power_w is None:
            problems.append(
                f"power_w: device '{device.name}' is measured (per task class), so give the "
                "device's average power during an inference, with its source"
            )
        elif profile.power_w.value < device.idle_power_w.value:
            problems.append(
                f"power_w: {profile.power_w.value:g} W is below the idle power of device "
                f"'{device.name}' ({device.idle_power_w.value:g} W)"
            )
    elif profile.power_w is not None:
        problems.append(
            f"power_w: device '{device.name}' is theoretical, and its power model gives the "
            "power of an inference; remove power_w"
        )
    if not isinstance(profile, MeasuredLlmProfile) and model_bytes(profile, registry_size) is None:
        problems.append(
            f"model.bytes: the registry's entry {profile.model.file} has no size, so give S "
            "with its source"
        )
    return problems
