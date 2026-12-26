# SPDX-License-Identifier: GPL-2.0-or-later
"""Ns3Backend: the real ns-O-RAN simulation, one control period per step."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from deltasim.backends.base import BackendInfo
from deltasim.backends.ns3.edge_protocol import EdgeSetup, PauseHandler, Request
from deltasim.types import Action, Observation, StepResult

if TYPE_CHECKING:
    from deltasim.backends.ns3.nsoran_adapter import LockstepEnv

STDERR_TAIL_LINES = 20


class Ns3ProcessError(RuntimeError):
    """ns-3 exited with an error; the message ends with the tail of its stderr."""


def stderr_tail(sim_path: Path, lines: int = STDERR_TAIL_LINES) -> str:
    path = sim_path / "stderr"
    if not path.is_file():
        return "(no stderr file)"
    text = path.read_text(errors="replace").strip()
    return "\n".join(text.splitlines()[-lines:]) if text else "(stderr is empty)"


class Ns3Backend:
    """Runs one ns-3 process per episode in lockstep with Python.

    Args:
        ns3_path: root of a built ns-O-RAN tree (``DELTASIM_NS3_PATH``).
        program: scenario program, e.g. ``deltasim-scenario-a``.
        ns3_args: resolved scenario arguments (ns-3 names).
        control_period_ms: T, the period between two synchronisation points.
        edge: the edge hosts (F2); ``None`` leaves the edge off.
        pause_handler: called at every pause of ns-3 with the edge on, grid
            pauses included; what it returns is sent to ns-3 before it goes
            on (see ``edge_protocol.py``). ``start`` and ``step`` still
            return at grid pauses only.
        pending: with the edge on, what the edge model asked for after the
            handler returned at a grid pause (the pauses an agent's late
            decisions need, F3); ``step`` writes it while ns-3 is still
            paused there, before the actions. No change to ns-3: it reads
            ``edge_requests.csv`` when it is released, as after a handler.
    """

    def __init__(
        self,
        ns3_path: Path,
        program: str,
        ns3_args: Mapping[str, object],
        control_period_ms: int,
        *,
        edge: EdgeSetup | None = None,
        pause_handler: PauseHandler | None = None,
        pending: Callable[[], Sequence[Request]] | None = None,
    ) -> None:
        if (pause_handler is not None or pending is not None) and edge is None:
            raise ValueError("a pause handler needs the edge (edge=EdgeSetup(...))")
        self.ns3_path = ns3_path
        self.program = program
        self.ns3_args = {**ns3_args, **(edge.ns3_args() if edge is not None else {})}
        self.period_ms = control_period_ms
        self.edge = edge
        self.pause_handler = pause_handler
        self.pending = pending
        self._env: LockstepEnv | None = None
        self._k = 0
        self._next_action_id = 1

    def start(self, seed: int, workdir: Path) -> Observation:
        # Imported here so that `deltasim validate` works without nsoran.
        from deltasim.backends.ns3.nsoran_adapter import LockstepEnv

        workdir.mkdir(parents=True, exist_ok=True)
        self._env = LockstepEnv(
            ns3_path=self.ns3_path,
            program=self.program,
            ns3_args={**self.ns3_args, "RngRun": seed},
            output_folder=workdir,
            edge=self.edge,
            pause_handler=self.pause_handler,
        )
        self._next_action_id = 1
        kpm, _ = self._env.reset(seed=seed)
        self._check_process()
        self._k = 1
        return Observation(t_ms=self._k * self.period_ms, kpm=kpm)

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        """Send ``actions`` to ns-3 and run one period.

        The ``ControlBridge`` records each action in ``applied.csv`` under its
        id in ``action_ids`` (it only requires them to be unique). Without
        ids, actions are numbered 1, 2, ... per episode; give ids at every
        step or at none, or the two numberings may collide.
        """
        assert self._env is not None, "call start() first"
        if action_ids is None:
            action_ids = range(self._next_action_id, self._next_action_id + len(actions))
            self._next_action_id += len(actions)
        if len(action_ids) != len(actions):
            raise ValueError(f"{len(actions)} actions but {len(action_ids)} action ids")
        numbered = list(zip(action_ids, actions, strict=True))
        link = getattr(self._env, "edge_link", None)
        if self.pending is not None and link is not None:
            # ns-3 is still paused on the grid: these join the handler's requests.
            link.write(Path(self._env.sim_path), self.pending())
        kpm, _reward, terminated, truncated, _ = self._env.step(numbered)
        self._check_process()
        self._k += 1
        obs = Observation(t_ms=self._k * self.period_ms, kpm=kpm)
        return StepResult(obs, done=bool(terminated or truncated), info={"truncated": truncated})

    def _check_process(self) -> None:
        """nsoran only prints a crash and ends the episode as if time had run out.
        Raise instead, so that a broken run is never recorded as ok."""
        env = self._env
        process = getattr(env, "sim_process", None)
        code = process.poll() if process is not None else None
        if env is None or code in (None, 0):
            return
        sim_path = Path(env.sim_path)
        raise Ns3ProcessError(
            f"ns-3 exited with code {code} (run folder {sim_path}). "
            f"Last lines of its stderr:\n{stderr_tail(sim_path)}"
        )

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
