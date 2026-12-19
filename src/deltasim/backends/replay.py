# SPDX-License-Identifier: GPL-2.0-or-later
"""ReplayBackend: the KPM rows of an earlier run, delivered as ns-3 delivered them.

It reads the KPM files of one seed of a run written by ``deltasim run`` with
the same reader the ns-3 backend uses, and at step k delivers the rows whose
timestamp falls in the period ((k-1)·T, k·T]. An agent therefore sees the
same ``obs.kpm`` (and the same ``obs.ues``) as it would have seen in that ns-3
run, in seconds and without ns-3 or nsoran installed.

It is open loop: the actions agents return are counted and logged, but they
cannot change a network that was recorded. Use it to develop and test an
agent, a degradation or the log; measure an agent with the ns3 backend.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from deltasim.backends.base import BackendInfo
from deltasim.kpm import KpmReader, find_kpm_dir
from deltasim.types import Action, KpmRow, Observation, StepResult


class ReplayError(RuntimeError):
    """The recording cannot deliver what the experiment asks for."""


def by_period(kpm: dict[str, list[KpmRow]], period_ms: int) -> dict[int, dict[str, list[KpmRow]]]:
    """Rows grouped by the step that delivers them: k for t in ((k-1)·T, k·T]."""
    periods: dict[int, dict[str, list[KpmRow]]] = defaultdict(lambda: defaultdict(list))
    for file_name, rows in kpm.items():
        for row in rows:
            try:
                t_ms = int(row["timestamp"])
            except (KeyError, ValueError):
                raise ReplayError(f"{file_name}: a row without a valid timestamp: {row}") from None
            k = max(1, -(-t_ms // period_ms))  # ceil, and rows at t <= T go to the first step
            periods[k][file_name].append(row)
    return {k: dict(files) for k, files in periods.items()}


class ReplayBackend:
    """Delivers a recorded run, one control period per step.

    Args:
        run: run directory written by ``deltasim run``; seed s is replayed
            from ``run/seed-<s>``.
        control_period_ms: T; must be the recording's (checked by the config).
        sim_time_ms: simulated time to replay; at most the recording's.
    """

    def __init__(self, run: Path, control_period_ms: int, sim_time_ms: int) -> None:
        self.run = run
        self.period_ms = control_period_ms
        self.last_k = sim_time_ms // control_period_ms - 1  # as in ns-3: see `deltasim validate`
        self._periods: dict[int, dict[str, list[KpmRow]]] = {}
        self._kpm_dir: Path | None = None
        self._k = 0
        self._actions = 0

    def start(self, seed: int, workdir: Path) -> Observation:
        """``workdir`` is not used: nothing runs, so nothing is written."""
        seed_dir = self.run / f"seed-{seed:04d}"
        if not seed_dir.is_dir():
            raise ReplayError(f"the recording {self.run} has no seed {seed} ({seed_dir})")
        try:
            self._kpm_dir = find_kpm_dir(seed_dir)
        except (OSError, ValueError) as exc:
            raise ReplayError(f"seed {seed} of the recording: {exc}") from None
        self._periods = by_period(KpmReader(self._kpm_dir).read_new(), self.period_ms)
        recorded_k = max(self._periods, default=0)
        if recorded_k < self.last_k:
            raise ReplayError(
                f"the recording of seed {seed} ends at t = {recorded_k * self.period_ms} ms, "
                f"but this experiment needs t = {self.last_k * self.period_ms} ms "
                "(did that ns-3 run fail? see its episode.json)"
            )
        self._k, self._actions = 1, 0
        return self._observation()

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        self._actions += len(actions)  # logged by the runner; they change nothing here
        self._k += 1
        done = self._k > self.last_k
        return StepResult(self._observation(), done=done)

    def _observation(self) -> Observation:
        kpm = self._periods.get(self._k, {}) if self._k <= self.last_k else {}
        return Observation(t_ms=self._k * self.period_ms, kpm=kpm)

    def close(self) -> BackendInfo:
        return BackendInfo(
            kind="replay",
            closed_loop=False,
            workdir=self._kpm_dir,
            extra={"replay_of": str(self.run), "actions_not_applied": self._actions},
        )
