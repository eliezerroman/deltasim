# SPDX-License-Identifier: GPL-2.0-or-later
"""Large files that are not kept in git: data/registry.toml and ``deltasim data fetch``.

Each entry of the registry is keyed by the file's path under ``data/``::

    ["models/Qwen3-1.7B-Q4_K_M.gguf"]
    url = "https://huggingface.co/<repo>/resolve/<commit>/Qwen3-1.7B-Q4_K_M.gguf"
    sha256 = "<64 hex chars>"
    size = 1282439264
    license = "Apache-2.0"
    description = "Qwen3-1.7B in Q4_K_M: the model of the LLM agents"

The URL names a fixed revision, and the file is checked against its size and
SHA-256 after the download. An experiment's ``llm.models`` name files by
their key (deltasim.config.llm).
"""

from __future__ import annotations

import hashlib
import os
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, StringConstraints, ValidationError

from deltasim.config.base import StrictModel

REGISTRY = "registry.toml"
CHUNK = 1 << 20

__all__ = [
    "REGISTRY",
    "DataError",
    "RegistryEntry",
    "fetch",
    "human_size",
    "load_registry",
    "sha256_file",
]


class DataError(RuntimeError):
    """A problem with the registry or with a download, said in one message."""


class RegistryEntry(StrictModel):
    url: str = Field(description="Where the file is downloaded from, at a fixed revision.")
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    size: Annotated[int, Field(gt=0)] | None = Field(default=None, description="Bytes.")
    license: str
    description: str = ""


def load_registry(data_dir: Path) -> dict[str, RegistryEntry]:
    """The entries of ``data_dir``/registry.toml, keyed by their path under ``data_dir``."""
    path = data_dir / REGISTRY
    if not path.is_file():
        raise DataError(f"{path}: file not found")
    try:
        raw = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise DataError(f"{path}: invalid TOML: {exc}") from None
    entries = {}
    problems = []
    for key, value in raw.items():
        where = f'["{key}"]'
        parts = Path(key).parts
        if Path(key).is_absolute() or ".." in parts or not parts:
            problems.append(f"{where}: the key must be a relative path under data/, e.g. models/x")
            continue
        if not isinstance(value, dict):
            problems.append(f"{where}: must be a table with url, sha256 and license")
            continue
        try:
            entries[key] = RegistryEntry.model_validate(value)
        except ValidationError as exc:
            problems += [
                f"{where}.{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
            ]
    if problems:
        raise DataError(f"{path}:\n" + "\n".join(f"  - {p}" for p in problems))
    return entries


def human_size(n: float) -> str:
    """``n`` bytes in GB, MB or kB (powers of 1000), or in bytes when smaller."""
    for unit, scale in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= scale:
            return f"{n / scale:.2f} {unit}"
    return f"{int(n)} B"


def sha256_file(path: Path, h: Any = None) -> Any:
    """The hash object of ``path``, updated from ``h`` if given (to resume a download)."""
    h = h or hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(CHUNK):
            h.update(block)
    return h


def _user_agent() -> str:
    try:
        return f"deltasim/{metadata.version('deltasim')}"
    except metadata.PackageNotFoundError:
        return "deltasim"


def fetch(
    data_dir: Path,
    key: str,
    entry: RegistryEntry,
    say: Callable[[str], None] = print,
    timeout_s: float = 60,
) -> Path:
    """Download one entry into ``data_dir``/key and check it; return its path.

    A file already there is checked and kept. An interrupted download resumes
    from its ``.part`` file when the server accepts a range. A file with the
    wrong size or SHA-256 is deleted, and the error says so.
    """
    dest = data_dir / key
    if dest.exists():
        if (entry.size is None or dest.stat().st_size == entry.size) and sha256_file(
            dest
        ).hexdigest() == entry.sha256:
            say(f"ok      {key} (already here, SHA-256 checked)")
            return dest
        raise DataError(
            f"{dest} is not the file of the registry (size or SHA-256 differ); delete it "
            "and run the command again"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    h = sha256_file(part) if done else hashlib.sha256()
    headers = {"User-Agent": _user_agent()}
    if done:
        headers["Range"] = f"bytes={done}-"
    try:
        response = urllib.request.urlopen(
            urllib.request.Request(entry.url, headers=headers), timeout=timeout_s
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and done:  # the range starts at the end: the .part is complete
            response = None
        else:
            raise DataError(f"{key}: HTTP {exc.code} from {entry.url}") from None
    except OSError as exc:
        raise DataError(f"{key}: cannot reach {entry.url}: {exc}") from None
    if response is not None:
        with response, part.open("ab" if done else "wb") as out:
            if done and response.status != 206:  # the server ignored the range: start over
                out.truncate(0)
                done, h = 0, hashlib.sha256()
            total = entry.size or int(response.headers.get("Content-Length") or 0) + done
            resumed = f", resuming at {human_size(done)}" if done else ""
            size = f" ({human_size(total)})" if total else ""
            say(f"get     {key}{size} from {entry.url}{resumed}")
            step = max(total // 10, CHUNK) if total else 0
            mark = done // step if step else 0
            while block := response.read(CHUNK):
                out.write(block)
                h.update(block)
                done += len(block)
                if step and done // step > mark:
                    mark = done // step
                    say(f"        {key}: {min(done / total, 1):.0%}")
    if (entry.size is not None and done != entry.size) or h.hexdigest() != entry.sha256:
        part.unlink()
        raise DataError(
            f"{key}: the download has the wrong size or SHA-256 and was deleted; run the "
            "command again, and if it fails again, the file at the URL changed"
        )
    os.replace(part, dest)
    say(f"ok      {key} (SHA-256 checked)")
    return dest
