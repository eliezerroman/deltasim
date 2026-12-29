# SPDX-License-Identifier: GPL-2.0-or-later
"""The response cache: one JSON line per answer, keyed by the request.

The key is the SHA-256 of the canonical JSON of the key version, the model
file's SHA-256 and the request body exactly as it is sent (model name,
messages, sampling, seed, token limit, response format and any extra field).
Nothing of the run enters it: no path, time or episode. The same request to
the same model file always finds the same answer, in any run.

The file is append only. Every line is written whole, under an exclusive
``flock``, and synced before the lock is released. The first answer stored for
a key is the one that counts: a run that recorded an answer while another
was asking the server for the same key uses the stored one. A line that is
not JSON stops the reading with its number; the file is a published artifact,
and nothing guesses what was lost.

``record`` reads and appends ``.jsonl``; ``replay`` reads ``.jsonl`` or
``.jsonl.gz`` and never writes.
"""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, Literal

from deltasim.llm.errors import CacheFileError


def fetch_command(path: Path) -> str:
    """The download of a published cache: its key in data/registry.toml is its path from cache/."""
    parts = path.parts
    if "cache" not in parts:
        return "deltasim data fetch <its key in data/registry.toml>"
    start = len(parts) - 1 - parts[::-1].index("cache")
    return "deltasim data fetch " + "/".join(parts[start:])


def missing(path: Path) -> str:
    """How to get a cache that does not exist: record a .jsonl, download a published .jsonl.gz."""
    if path.suffix != ".gz":
        return "record it first with --llm-cache record, which asks the LLM servers"
    return f"a .jsonl.gz is a published cache: download it with {fetch_command(path)}"


CacheMode = Literal["record", "replay"]
CACHE_MODES: tuple[CacheMode, ...] = ("record", "replay")
KEY_VERSION = 1
"""Changing what the key covers, or how it is written, needs a new version and
new caches: the published ones would no longer find their answers."""

__all__ = ["CACHE_MODES", "KEY_VERSION", "CacheMode", "LlmCache", "canonical", "request_key"]


def canonical(obj: Any) -> str:
    """JSON with sorted keys, no spaces and UTF-8 text (no \\u escapes)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_key(model_sha256: str, request: Mapping[str, Any]) -> str:
    """The key of ``request`` sent to the model whose file has ``model_sha256``."""
    payload = {"v": KEY_VERSION, "model_sha256": model_sha256, "request": request}
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


class LlmCache:
    """The answers of one cache file, for one run.

    Args:
        path: the ``.jsonl`` file (``.jsonl.gz`` too, for ``replay``).
        mode: ``record`` creates the file if needed and appends to it;
            ``replay`` needs the file and never writes.
    """

    def __init__(self, path: Path, mode: CacheMode) -> None:
        if mode not in CACHE_MODES:
            raise ValueError(f"cache mode {mode!r}: use record or replay")
        self.path = Path(path)
        self.mode = mode
        self._entries: dict[str, dict[str, Any]] = {}
        self._offset = 0  # bytes of the file already read
        self._lines = 0
        self.compressed = self.path.suffix == ".gz"
        if mode == "replay":
            if not self.path.is_file():
                raise CacheFileError(
                    f"the LLM cache {self.path} does not exist; {missing(self.path)}"
                )
            if self.compressed:
                with gzip.open(self.path, "rb") as fh:
                    self._parse(fh.read())
            else:
                with self.path.open("rb") as fh:
                    self._read_new(fh)
        else:
            if self.compressed:
                raise CacheFileError(
                    f"{self.path}: --llm-cache record appends to a .jsonl file; a .jsonl.gz is "
                    "only replayed. Decompress it (gunzip -k) and point llm.cache to the .jsonl"
                )
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._locked() as fh:
                self._read_new(fh)

    def __len__(self) -> int:
        return len(self._entries)

    def lookup(self, key: str) -> dict[str, Any] | None:
        """The stored entry of ``key``, or None.

        In ``record``, a key not seen yet is looked up again in what other
        runs appended to the file since it was last read.
        """
        entry = self._entries.get(key)
        if entry is None and self.mode == "record":
            self.refresh()
            entry = self._entries.get(key)
        return entry

    def refresh(self) -> None:
        """In ``record``, read what other runs appended to the file since the last read."""
        if self.mode == "record":
            with self._locked() as fh:
                self._read_new(fh)

    def store(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Append ``entry`` unless its key is already in the file; return the stored one."""
        if self.mode != "record":
            raise RuntimeError("only --llm-cache record writes to the cache")
        key = entry["key"]
        with self._locked() as fh:
            self._read_new(fh)
            if key in self._entries:  # another run recorded it first: that one counts
                return self._entries[key]
            line = (canonical(entry) + "\n").encode()
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
            self._offset += len(line)
            self._lines += 1
            self._entries[key] = entry
        return entry

    @contextmanager
    def _locked(self) -> Iterator[IO[bytes]]:
        with self.path.open("a+b") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield fh
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def _read_new(self, fh: IO[bytes]) -> None:
        fh.seek(self._offset)
        data = fh.read()
        if data:
            self._offset += self._parse(data)

    def _parse(self, data: bytes) -> int:
        """Read the complete lines of ``data``; return the bytes they took."""
        end = data.rfind(b"\n") + 1
        if end < len(data):
            cut = self._lines + data[:end].count(b"\n") + 1
            raise CacheFileError(
                f"{self.path}: line {cut} is cut "
                "(no newline at the end of the file); a run that wrote it was interrupted. "
                "Delete that last line, and the answer is asked again when recording"
            )
        for raw in data[:end].splitlines():
            self._lines += 1
            try:
                entry = json.loads(raw)
                key = entry["key"]
                if not isinstance(key, str) or not isinstance(entry.get("response"), dict):
                    raise TypeError
            except (ValueError, KeyError, TypeError):
                raise CacheFileError(
                    f"{self.path}: line {self._lines} is not an entry of an LLM cache (a JSON "
                    "object with a key and a response)"
                ) from None
            self._entries.setdefault(key, entry)
        return end
