# SPDX-License-Identifier: GPL-2.0-or-later
"""observations.csv: what the agents received at each step, next to the truth.

The environment keeps the true observation and hands the agents a copy that
went through the degradations (EdgeAgenticEnv.deliver). This log writes both,
one row per step and UE, so that every decision in actions.csv can be read
against what the agent knew and what was really there.
"""

from __future__ import annotations

import csv
from pathlib import Path
from types import TracebackType

from deltasim.observation import measured_ue_fields, ue_value
from deltasim.outputs.actions import format_delay
from deltasim.outputs.schema import OBSERVATIONS
from deltasim.types import Observation


def _cell(value: float | int | None) -> object:
    """None as an empty cell; numbers as Python writes them, with full precision."""
    return "" if value is None else value


class ObservationLog:
    """Writes observations.csv, one control step at a time.

    Use it as a context manager, and call :meth:`write` once per step, with
    the true observation and the one the agents received.
    """

    def __init__(self, path: Path) -> None:
        self._fields = measured_ue_fields()
        self._file = path.open("w", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(OBSERVATIONS.header)

    def write(self, k: int, true: Observation, delivered: Observation) -> None:
        age = format_delay(delivered.age_ms)
        for imsi, report in sorted(true.ues.items()):
            seen = delivered.ues.get(imsi)
            row: list[object] = [
                k,
                true.t_ms,
                imsi,
                report.t_ms,
                "" if seen is None else seen.t_ms,
                age,
            ]
            for name in self._fields:
                row.append(_cell(ue_value(report, name)))
                row.append("" if seen is None else _cell(ue_value(seen, name)))
            self._writer.writerow(row)

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> ObservationLog:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
