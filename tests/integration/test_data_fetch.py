# SPDX-License-Identifier: GPL-2.0-or-later
"""deltasim data fetch, against a local HTTP server: resume, check, refuse."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from deltasim.cli import main
from deltasim.data import DataError, RegistryEntry, fetch, human_size, load_registry
from tests.conftest import REPO

CONTENT = bytes(range(256)) * 4096  # 1 MiB
SHA = hashlib.sha256(CONTENT).hexdigest()


@contextmanager
def file_server(ranges: bool = True) -> Iterator[dict[str, Any]]:
    """Serves CONTENT at /f; honours Range only with ``ranges``."""
    seen: dict[str, Any] = {"ranges": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            if self.path != "/f":
                self.send_error(404)
                return
            start = 0
            header = self.headers.get("Range")
            seen["ranges"].append(header)
            if ranges and header:
                start = int(header.removeprefix("bytes=").rstrip("-"))
                if start >= len(CONTENT):
                    self.send_response(416)
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{len(CONTENT) - 1}/*")
            else:
                self.send_response(200)
            body = CONTENT[start:]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    seen["url"] = f"http://127.0.0.1:{server.server_address[1]}/f"
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def entry(url: str, sha: str = SHA, size: int | None = len(CONTENT)) -> RegistryEntry:
    return RegistryEntry(url=url, sha256=sha, size=size, license="CC0-1.0")


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.delenv(name, raising=False)


def test_a_download_is_checked_and_moved_into_place(tmp_path: Path) -> None:
    said: list[str] = []
    with file_server() as server:
        path = fetch(tmp_path, "models/a.bin", entry(server["url"]), said.append)
        assert path.read_bytes() == CONTENT
        assert not path.with_name("a.bin.part").exists()
        assert said[0].startswith("get     models/a.bin (1.05 MB) from http://127.0.0.1")
        assert said[-1] == "ok      models/a.bin (SHA-256 checked)"
        fetch(tmp_path, "models/a.bin", entry(server["url"]), said.append)
    assert said[-1] == "ok      models/a.bin (already here, SHA-256 checked)"


def test_an_interrupted_download_resumes(tmp_path: Path) -> None:
    part = tmp_path / "a.bin.part"
    part.write_bytes(CONTENT[:300_000])
    with file_server() as server:
        fetch(tmp_path, "a.bin", entry(server["url"]), lambda s: None)
    assert server["ranges"] == ["bytes=300000-"]
    assert (tmp_path / "a.bin").read_bytes() == CONTENT


def test_a_server_that_ignores_the_range_starts_over(tmp_path: Path) -> None:
    (tmp_path / "a.bin.part").write_bytes(b"x" * 1000)  # not even the right bytes
    with file_server(ranges=False) as server:
        fetch(tmp_path, "a.bin", entry(server["url"]), lambda s: None)
    assert (tmp_path / "a.bin").read_bytes() == CONTENT


def test_a_complete_part_file_is_accepted(tmp_path: Path) -> None:
    (tmp_path / "a.bin.part").write_bytes(CONTENT)
    with file_server() as server:  # answers 416: nothing after the end
        fetch(tmp_path, "a.bin", entry(server["url"]), lambda s: None)
    assert (tmp_path / "a.bin").read_bytes() == CONTENT


def test_a_wrong_download_is_deleted(tmp_path: Path) -> None:
    with file_server() as server, pytest.raises(DataError, match="wrong size or SHA-256"):
        fetch(tmp_path, "a.bin", entry(server["url"], sha="0" * 64), lambda s: None)
    assert list(tmp_path.iterdir()) == []


def test_a_different_file_already_there_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.bin").write_bytes(b"other")
    with pytest.raises(DataError, match="is not the file of the registry"):
        fetch(tmp_path, "a.bin", entry("http://127.0.0.1:9/f"), lambda s: None)


def test_http_errors_and_unreachable_hosts(tmp_path: Path) -> None:
    with file_server() as server, pytest.raises(DataError, match="HTTP 404"):
        fetch(tmp_path, "a.bin", entry(server["url"] + "x"), lambda s: None)
    with pytest.raises(DataError, match=r"cannot reach http://127\.0\.0\.1:9/f"):
        fetch(tmp_path, "a.bin", entry("http://127.0.0.1:9/f"), lambda s: None)


def registry(tmp_path: Path, url: str) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    (data / "registry.toml").write_text(
        f'["models/a.bin"]\nurl = "{url}"\nsha256 = "{SHA}"\nsize = {len(CONTENT)}\n'
        'license = "CC0-1.0"\ndescription = "a test file"\n'
    )
    return data


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with file_server() as server:
        data = registry(tmp_path, server["url"])
        assert main(["data", "fetch", "--data-dir", str(data)]) == 2
        assert "models/a.bin  (1.05 MB, not here): a test file" in capsys.readouterr().err
        assert main(["data", "fetch", "models/b.bin", "--data-dir", str(data)]) == 2
        assert "not in " in capsys.readouterr().err
        assert main(["data", "fetch", "models/a.bin", "--data-dir", str(data)]) == 0
        assert "SHA-256 checked" in capsys.readouterr().out
    assert (data / "models" / "a.bin").read_bytes() == CONTENT


def test_the_command_fetches_what_an_experiment_uses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.integration.test_llm_record_replay import write_configs

    exp = write_configs(tmp_path, "http://127.0.0.1:9")
    data = tmp_path / "data"
    with file_server() as server:
        (data / "registry.toml").write_text(
            f'["models/fake.gguf"]\nurl = "{server["url"]}"\nsha256 = "{SHA}"\n'
            'license = "CC0-1.0"\n'
        )
        assert main(["data", "fetch", "--experiment", str(exp), "--data-dir", str(data)]) == 0
    assert (data / "models" / "fake.gguf").read_bytes() == CONTENT
    f0 = Path(__file__).resolve().parents[2] / "configs" / "experiments" / "f0-noop.yaml"
    assert main(["data", "fetch", "--experiment", str(f0), "--data-dir", str(data)]) == 2
    assert "has no llm section, so it needs no model" in capsys.readouterr().err


def test_a_published_cache_the_experiment_names_is_fetched_too(tmp_path: Path) -> None:
    from tests.integration.test_llm_record_replay import write_configs

    exp = write_configs(tmp_path, "http://127.0.0.1:9")
    data = tmp_path / "data"
    cache = data / "cache" / "llm" / "x.jsonl.gz"
    exp.write_text(exp.read_text().replace(str(tmp_path / "cache" / "llm.jsonl"), str(cache)))
    with file_server() as server:
        (data / "registry.toml").write_text(
            f'["models/fake.gguf"]\nurl = "{server["url"]}"\nsha256 = "{SHA}"\n'
            f'license = "CC0-1.0"\n["cache/llm/x.jsonl.gz"]\nurl = "{server["url"]}"\n'
            f'sha256 = "{SHA}"\nlicense = "CC-BY-4.0"\n'
        )
        assert main(["data", "fetch", "--experiment", str(exp), "--data-dir", str(data)]) == 0
    assert cache.read_bytes() == CONTENT


def test_sizes_are_said_in_the_unit_that_fits() -> None:
    assert [human_size(n) for n in (512, 14_496, 1_048_576, 5_027_783_488)] == [
        "512 B",
        "14.50 kB",
        "1.05 MB",
        "5.03 GB",
    ]


def test_the_files_kept_in_git_are_those_of_the_registry() -> None:
    """An entry served from this repository's own history is in the clone, unchanged."""
    kept = {
        key: entry
        for key, entry in load_registry(REPO / "data").items()
        if entry.url.startswith("https://raw.githubusercontent.com/eliezerroman/deltasim/")
    }
    assert "cache/tutorial/f3-b-rapp-mec-30s.jsonl" in kept
    for key, entry in kept.items():
        path = REPO / "data" / key
        assert path.stat().st_size == entry.size, key
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry.sha256, key
        assert f"/data/{key}" in entry.url  # the same path, at a fixed commit
