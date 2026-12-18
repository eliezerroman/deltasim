# SPDX-License-Identifier: GPL-2.0-or-later
"""Ns3Backend turns a crashed ns-3 process into an error and passes the edge on
to ns-3 (no ns-3 needed)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from deltasim.backends.ns3.backend import Ns3Backend, Ns3ProcessError, stderr_tail
from deltasim.backends.ns3.edge_protocol import EdgeHost, EdgeSetup


def backend_with_process(tmp_path: Path, returncode: int | None) -> Ns3Backend:
    backend = Ns3Backend(tmp_path, "deltasim-scenario-a", {}, 100)
    process = SimpleNamespace(poll=lambda: returncode)
    backend._env = SimpleNamespace(sim_process=process, sim_path=str(tmp_path))  # type: ignore[assignment]
    return backend


def test_running_or_finished_process_is_fine(tmp_path: Path) -> None:
    backend_with_process(tmp_path, None)._check_process()
    backend_with_process(tmp_path, 0)._check_process()


def test_crash_raises_with_the_tail_of_stderr(tmp_path: Path) -> None:
    lines = [f"line {i}" for i in range(30)]
    (tmp_path / "stderr").write_text("\n".join(lines) + "\n")
    with pytest.raises(Ns3ProcessError) as info:
        backend_with_process(tmp_path, 134)._check_process()
    message = str(info.value)
    assert message.startswith("ns-3 exited with code 134")
    assert "line 29" in message and "line 9\n" not in message


def test_stderr_tail_without_output(tmp_path: Path) -> None:
    assert stderr_tail(tmp_path) == "(no stderr file)"
    (tmp_path / "stderr").write_text("")
    assert stderr_tail(tmp_path) == "(stderr is empty)"


def test_edge_adds_its_program_arguments(tmp_path: Path) -> None:
    edge = EdgeSetup((EdgeHost("mec", 10**9, 2_000_000),), connect_at_ms=700)
    backend = Ns3Backend(tmp_path, "deltasim-scenario-a", {"simTime": 2}, 100, edge=edge)
    assert backend.ns3_args == {
        "simTime": 2,
        "edgeHosts": "mec:1000000000bps:2000000ns",
        "edgeConnectAtMs": 700,
        "edgeTcpMinRtoMs": 200,
    }
    assert Ns3Backend(tmp_path, "deltasim-scenario-a", {"simTime": 2}, 100).ns3_args == {
        "simTime": 2
    }


def test_pause_handler_needs_the_edge(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="edge"):
        Ns3Backend(tmp_path, "deltasim-scenario-a", {}, 100, pause_handler=lambda pause: ())
