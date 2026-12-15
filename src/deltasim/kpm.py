# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading and fingerprinting the KPM files written by ns-O-RAN.

With ``EnableE2FileLogging=true`` every base station writes CSV files in the
simulation's working directory: ``du-cell-<id>.txt`` (NR DU),
``cu-up-cell-<id>.txt`` and ``cu-cp-cell-<id>.txt``. Cell 1 is the LTE eNB.
The first column is ``timestamp`` in milliseconds: start offset + simulated
time. DeltaSim scenarios pin the offset to 0 (``--fixedStartTime=true``).
"""

from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from deltasim.types import KpmRow

KPM_PATTERNS = ("du-cell-*.txt", "cu-up-cell-*.txt", "cu-cp-cell-*.txt")


def kpm_files(directory: Path) -> list[Path]:
    """All KPM files in ``directory``, in a stable order."""
    files: set[Path] = set()
    for pattern in KPM_PATTERNS:
        files.update(directory.glob(pattern))
    return sorted(files)


def find_kpm_dir(path: Path) -> Path:
    """The directory with the KPM files: ``path`` itself, or the only one below it.

    So a seed directory works too: its KPM files are in ``ns3/<id>/``.
    """
    if kpm_files(path):
        return path
    found = sorted({f.parent for pattern in KPM_PATTERNS for f in path.rglob(pattern)})
    if len(found) == 1:
        return found[0]
    if not found:
        raise FileNotFoundError(f"no KPM files (du-cell-*.txt, ...) in or below {path}")
    shown = ", ".join(str(d) for d in found[:5]) + (", ..." if len(found) > 5 else "")
    raise ValueError(f"KPM files in {len(found)} directories below {path}; name one: {shown}")


class KpmReader:
    """Returns only the rows appended since the previous call.

    ns-O-RAN appends to the KPM files while the simulation runs, so the reader
    keeps a byte offset per file and never parses a line without its newline.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._offsets: dict[str, int] = {}
        self._headers: dict[str, list[str]] = {}

    def read_new(self) -> dict[str, list[KpmRow]]:
        new_rows: dict[str, list[KpmRow]] = {}
        for path in kpm_files(self.directory):
            rows = self._read_file(path)
            if rows:
                new_rows[path.name] = rows
        return new_rows

    def _read_file(self, path: Path) -> list[KpmRow]:
        offset = self._offsets.get(path.name, 0)
        with path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read()
        end = chunk.rfind(b"\n") + 1  # only complete lines
        if end == 0:
            return []
        self._offsets[path.name] = offset + end
        lines = chunk[:end].decode().splitlines()
        if path.name not in self._headers:
            self._headers[path.name] = next(csv.reader([lines[0]]))
            lines = lines[1:]
        header = self._headers[path.name]
        return [dict(zip(header, values, strict=False)) for values in csv.reader(lines)]


def kpm_digest(directory: Path, *, normalize_time: bool = False) -> dict[str, str]:
    """SHA-256 of every KPM file, keyed by file name.

    Args:
        directory: an ns-3 working directory.
        normalize_time: subtract the smallest timestamp of the run from the
            first column before hashing. Needed only for runs made without a
            fixed start time, whose timestamps carry the wall clock.
    """
    files = kpm_files(directory)
    t0 = _min_timestamp(files) if normalize_time else 0
    digests: dict[str, str] = {}
    for path in files:
        data = path.read_bytes()
        if normalize_time:
            data = _shift_timestamps(data, t0)
        digests[path.name] = hashlib.sha256(data).hexdigest()
    return digests


def _min_timestamp(files: list[Path]) -> int:
    stamps = [int(row[0]) for path in files for row in list(csv.reader(path.open()))[1:] if row]
    return min(stamps, default=0)


def _shift_timestamps(data: bytes, t0: int) -> bytes:
    rows = list(csv.reader(io.StringIO(data.decode())))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(rows[0])
    for row in rows[1:]:
        if row:
            writer.writerow([str(int(row[0]) - t0), *row[1:]])
    return out.getvalue().encode()
