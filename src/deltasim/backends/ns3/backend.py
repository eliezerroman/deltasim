# SPDX-License-Identifier: GPL-2.0-or-later
"""Ns3Backend: the real ns-O-RAN simulation, one control period per step."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from deltasim.backends.base import BackendInfo
from deltasim.types import Action, Observation, StepResult

if TYPE_CHECKING:
    from deltasim.backends.ns3.nsoran_adapter import LockstepEnv


class Ns3Backend:
    """Runs one ns-3 process per episode in lockstep with Python.

    Args:
        ns3_path: root of a built ns-O-RAN tree (``DELTASIM_NS3_PATH``).
        program: scenario program, e.g. ``deltasim-scenario-a``.
        ns3_args: resolved scenario arguments (ns-3 names).
        control_period_ms: T, the period between two synchronisation points.
    """

    def __init__(
        self,
        ns3_path: Path,
        program: str,
        ns3_args: Mapping[str, object],
        control_period_ms: int,
    ) -> None:
        self.ns3_path = ns3_path
        self.program = program
        self.ns3_args = dict(ns3_args)
        self.period_ms = control_period_ms
        self._env: LockstepEnv | None = None
        self._k = 0

    def start(self, seed: int, workdir: Path) -> Observation:
        # Imported here so that `deltasim validate` works without nsoran.
        from deltasim.backends.ns3.nsoran_adapter import LockstepEnv

        workdir.mkdir(parents=True, exist_ok=True)
        self._env = LockstepEnv(
            ns3_path=self.ns3_path,
            program=self.program,
            ns3_args={**self.ns3_args, "RngRun": seed},
            output_folder=workdir,
        )
        kpm, _ = self._env.reset(seed=seed)
        self._k = 1
        return Observation(t_ms=self._k * self.period_ms, kpm=kpm)

    def step(self, actions: Sequence[Action]) -> StepResult:
        assert self._env is not None, "call start() first"
        kpm, _reward, terminated, truncated, _ = self._env.step(list(actions))
        self._k += 1
        obs = Observation(t_ms=self._k * self.period_ms, kpm=kpm)
        return StepResult(obs, done=bool(terminated or truncated), info={"truncated": truncated})

    def close(self) -> BackendInfo:
        env, self._env = self._env, None
        if env is None:
            return BackendInfo(kind="ns3", closed_loop=True)
        env.close()
        return BackendInfo(
            kind="ns3",
            closed_loop=True,
            command=[env.script_executable]
            + [f"--{k}={v}" for k, v in env.scenario_configuration.items()],
            workdir=Path(env.sim_path),
            extra={"nsoran_run_id": env.sim_result["meta"]["id"]},
        )
