# SPDX-License-Identifier: GPL-2.0-or-later
"""The only module that imports nsoran (GPL-3.0, pinned to 0.0.2).

nsoran's ``NsOranEnv`` owns the semaphore handshake and the ns-3 process. We
subclass it with the smallest possible concrete class and neutralise what does
not fit DeltaSim. Everything here was read in nsoran 0.0.2
(src/nsoran/ns_env.py); re-check it when the pin changes:

* ``setup_sim`` always calls ``configure_and_build_ns3``, which runs
  ``./ns3 build`` (and ``./ns3 configure --enable-examples`` unless
  ``skip_configuration``). The image builds ns-3 once, so we override it.
* ``optimized=True`` looks for libraries in ``build/optimized``. The image
  builds the release profile into the default ``build/`` directory, so we
  pass ``optimized=False``. Checked in the container image (December 2026).
* ``scenario_configuration`` values must be non-empty lists (it keeps
  ``v[0]`` and drops falsy lists), and each becomes ``--name=value``.
* ``reset(seed=...)`` does not reach ns-3; the seed goes as ``RngRun``.
* The datalake reads the ``ues`` parameter, so scenarios must accept it.
* ``reset()`` and ``step()`` call ``_wait_data_availability`` right after
  ns-3 is started or released, and read the KPMs right after it returns.
  With the edge on (F2), ns-3 also pauses between two grid instants; the
  override below answers those pauses itself and returns only at a grid
  pause, so ``step()`` still covers one period T. Nothing of nsoran's
  ``step()`` is copied or replaced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from nsoran.ns_env import NsOranEnv

from deltasim.backends.ns3.edge_protocol import (
    EdgeLink,
    EdgeProtocolError,
    EdgeSetup,
    Pause,
    PauseHandler,
)
from deltasim.kpm import KpmReader
from deltasim.timing import delay_ns
from deltasim.types import Action, KpmRow, SetLteSplit, SetPlacement

CONTROL_FILE = "deltasim_actions.csv"
"""Read by DeltaSim's ControlBridge (ns3/contrib/deltasim), which applies each
action at t_dec + delay_ns. nsoran prefixes every row with its last_timestamp,
the newest cu-up KPM timestamp it has read (t_obs_ms)."""
CONTROL_HEADER = ["t_obs_ms", "action_id", "imsi", "lte_fraction", "delay_ns"]
ACTION_LOG = "actions_sent.csv"


def ns3_cli_value(value: object) -> str:
    """Format a value for the ns-3 command line (booleans as true/false)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class LockstepEnv(NsOranEnv):  # type: ignore[misc]  # nsoran ships no type hints
    """Concrete NsOranEnv for DeltaSim. Internal: use :class:`Ns3Backend`."""

    metadata: ClassVar[dict[str, list[str]]] = {"render_modes": []}

    def __init__(
        self,
        ns3_path: Path,
        program: str,
        ns3_args: Mapping[str, object],
        output_folder: Path,
        edge: EdgeSetup | None = None,
        pause_handler: PauseHandler | None = None,
    ) -> None:
        self._edge = edge
        self._pause_handler = pause_handler
        self.edge_link: EdgeLink | None = None
        self.last_pause: Pause | None = None
        """The last grid pause of the episode (edge on only)."""
        self._reader: KpmReader | None = None
        self._last_rows: dict[str, list[KpmRow]] = {}
        super().__init__(
            ns3_path=str(ns3_path),
            scenario=program,
            scenario_configuration={k: [ns3_cli_value(v)] for k, v in ns3_args.items()},
            output_folder=str(output_folder),
            optimized=False,
            skip_configuration=True,
            control_header=CONTROL_HEADER,
            log_file=ACTION_LOG,
            control_file=CONTROL_FILE,
        )

    # -- neutralised behaviour -------------------------------------------------

    def configure_and_build_ns3(self) -> None:
        """ns-3 is built once by ns3/scripts/build-ns3.sh, never at run time."""

    def start_sim(self) -> None:
        """A new episode: a new run folder, so a new edge link."""
        self.edge_link = EdgeLink(self._edge) if self._edge is not None else None
        self.last_pause = None
        super().start_sim()

    def _wait_data_availability(self, timeout: float = 0.5) -> None:
        """Wait until ns-3 pauses on the grid, or ends.

        nsoran waits 10 s per poll, so the end of every episode cost 10 s of
        wall time (measured in F0); polling every 0.5 s keeps the same logic.

        With the edge on, every pause (grid, event or wake) is handed to the
        pause handler, whose requests are written while ns-3 waits. A pause
        off the grid is then released here, without returning to nsoran, so
        the agent only sees the grid.
        """
        while True:
            super()._wait_data_availability(timeout=timeout)
            link = self.edge_link
            if link is None or self.sim_process.poll() is not None:
                return  # the edge is off, or ns-3 has ended
            sim_path = Path(self.sim_path)
            pause = link.read_pause(sim_path)
            if pause is None:
                raise EdgeProtocolError("ns-3 paused without writing a new edge pause file")
            requests = self._pause_handler(pause) if self._pause_handler is not None else ()
            link.write(sim_path, requests)
            if pause.reason == "grid":
                self.last_pause = pause
                return
            self.controlSemaphore.release()

    def read_streams(self) -> None:
        """nsoran reopens stdout/stderr with mode 'w+' on every poll, keeping
        only the last chunk. Append instead, so the full ns-3 log survives.
        Both files always exist: nsoran opens them to report a crash."""
        events = self.selector.select(timeout=0)
        sim_path = Path(self.sim_path)
        for name in ("stdout", "stderr"):
            (sim_path / name).touch(exist_ok=True)
        for key, _ in events:
            data = key.fileobj.read()
            if data:
                name = "stdout" if key.fileobj is self.sim_process.stdout else "stderr"
                with (sim_path / name).open("a") as fh:
                    fh.write(data)

    # -- NsOranEnv abstract methods ----------------------------------------------

    def _compute_action(self, action: Sequence[tuple[int, Action]]) -> list[tuple[Any, ...]]:
        """Rows of the control file, from (action_id, action) pairs (Ns3Backend.step)."""
        rows = []
        for action_id, a in action:
            if not isinstance(a, SetLteSplit):
                raise NotImplementedError(
                    f"the ns-3 backend cannot apply {type(a).__name__}"
                    + (" (it goes to the edge model)" if isinstance(a, SetPlacement) else "")
                )
            rows.append((action_id, a.imsi, a.lte_fraction, delay_ns(a.delay_ms)))
        return rows

    def _get_obs(self) -> dict[str, list[KpmRow]]:
        sim_path = Path(self.sim_path)
        if self._reader is None or self._reader.directory != sim_path:
            self._reader = KpmReader(sim_path)
        self._last_rows = self._reader.read_new()
        return self._last_rows

    def _compute_reward(self) -> float:
        return 0.0  # rewards are computed by DeltaSim's analysis, not here

    def _init_datalake_usecase(self) -> None:
        pass

    def _fill_datalake_usecase(self) -> None:
        pass
