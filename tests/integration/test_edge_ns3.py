# SPDX-License-Identifier: GPL-2.0-or-later
"""The ns-3 side of the edge (F2, step 4), driven through Ns3Backend.

Functional checks only: tasks go up and come back, ns-3 pauses where it must,
the files say what happened, and the edge leaves scenario A alone until its
TCP connections open. Run inside the container: pytest -m ns3 tests/integration
"""

from __future__ import annotations

import csv
import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from deltasim.backends.ns3 import Ns3Backend
from deltasim.backends.ns3.backend import Ns3ProcessError
from deltasim.backends.ns3.edge_protocol import (
    PAUSES_FILE,
    REQUESTS_FILE,
    TRANSFERS_FILE,
    EdgeHost,
    EdgeSetup,
    Pause,
    PauseHandler,
    Request,
    ResultEnd,
    Return,
    Send,
    UploadEnd,
    Wake,
)
from deltasim.config import load_experiment

pytestmark = pytest.mark.ns3

MS = 1_000_000  # ns
CONFIG = Path(__file__).resolve().parents[2] / "configs" / "experiments" / "f0-noop.yaml"
SIM_TIME_S = 2
EXEC_NS = 20 * MS  # stand-in for the execution time SimPy computes from PR 3 on
EDGE = EdgeSetup((EdgeHost("mec", 10**10, 1 * MS), EdgeHost("cloud", 10**10, 20 * MS)))
KPM_FILES = (
    "cu-up-cell-1.txt",
    "cu-up-cell-2.txt",
    "cu-cp-cell-1.txt",
    "cu-cp-cell-2.txt",
    "du-cell-2.txt",
    "outcome.csv",
)

# Tasks 1 and 3 share UE 1's connection to the MEC: 3 waits behind 1.
# Task 5 cannot finish its upload before the episode ends.
TASKS = (
    Send(1, imsi=1, host="mec", d_in=150_528, d_out=4_000, t_ns=600 * MS),
    Send(2, imsi=2, host="cloud", d_in=150_528, d_out=4_000, t_ns=600 * MS),
    Send(3, imsi=1, host="mec", d_in=0, d_out=0, t_ns=600 * MS),
    Send(4, imsi=3, host="cloud", d_in=1, d_out=1, t_ns=800 * MS),
    Send(5, imsi=4, host="mec", d_in=5_000_000, d_out=10, t_ns=1_950 * MS),
)
WAKE_OFF_GRID = 1_000_500_000
WAKE_ON_GRID = 1_105 * MS


@dataclass
class FixedExecution:
    """A pause handler for tests: sends the given tasks at the first pause and
    returns every task EXEC_NS after its upload ends."""

    tasks: Sequence[Send] = ()
    wakes: Sequence[int] = ()
    pauses: list[Pause] = field(default_factory=list)

    def __call__(self, pause: Pause) -> list[Request]:
        self.pauses.append(pause)
        out: list[Request] = []
        if pause.seq == 1:
            out += [*self.tasks, *(Wake(t) for t in self.wakes)]
        out += [
            Return(e.task_id, e.t_ns + EXEC_NS) for e in pause.events if isinstance(e, UploadEnd)
        ]
        return out


@dataclass
class Episode:
    workdir: Path
    steps: int
    pauses: list[Pause]  # every pause the handler saw


def run_episode(
    ns3_path: Path,
    out: Path,
    edge: EdgeSetup | None,
    handler: PauseHandler | None = None,
    seed: int = 1,
) -> Episode:
    resolved = load_experiment(
        CONFIG, [f"seeds=[{seed}]", f"scenario.params.sim_time_s={SIM_TIME_S}"]
    )
    backend = Ns3Backend(
        ns3_path,
        resolved.program,
        resolved.ns3_args,
        resolved.control_period_ms,
        edge=edge,
        pause_handler=handler,
    )
    backend.start(seed, out)
    steps, done = 0, False
    while not done:
        steps += 1
        done = backend.step([]).done
    info = backend.close()
    assert info.workdir is not None
    pauses = handler.pauses if isinstance(handler, FixedExecution) else []
    return Episode(info.workdir, steps, pauses)


def digests(folder: Path, names: Sequence[str]) -> dict[str, str]:
    return {n: hashlib.sha256((folder / n).read_bytes()).hexdigest() for n in names}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def tree() -> Path:
    path = Path(os.environ.get("DELTASIM_NS3_PATH", ""))
    if not (path / "ns3").is_file():
        pytest.skip("DELTASIM_NS3_PATH does not point to a built ns-O-RAN tree")
    return path


@pytest.fixture(scope="module")
def with_tasks(tree: Path, tmp_path_factory: pytest.TempPathFactory) -> Episode:
    handler = FixedExecution(TASKS, wakes=(WAKE_OFF_GRID, WAKE_ON_GRID))
    return run_episode(tree, tmp_path_factory.mktemp("tasks"), EDGE, handler)


# -- the edge leaves scenario A alone ------------------------------------------------


def test_hosts_alone_change_no_kpm(tree: Path, tmp_path: Path) -> None:
    """Hosts with explicit random streams leave every KPM as it was. Here the
    UEs' connections would open after the end, so there is no edge traffic."""
    off = run_episode(tree, tmp_path / "off", None)
    late = EdgeSetup(EDGE.hosts, connect_at_ms=SIM_TIME_S * 1000 + 1000)
    on = run_episode(tree, tmp_path / "on", late)
    assert digests(on.workdir, KPM_FILES) == digests(off.workdir, KPM_FILES)
    assert on.steps == off.steps
    assert read_csv(on.workdir / TRANSFERS_FILE) == []


# -- tasks -----------------------------------------------------------------------------


def test_every_task_goes_up_and_comes_back(with_tasks: Episode) -> None:
    events = [e for p in with_tasks.pauses for e in p.events]
    up = {e.task_id: e for e in events if isinstance(e, UploadEnd)}
    back = {e.task_id: e for e in events if isinstance(e, ResultEnd)}
    assert set(up) == set(back) == {1, 2, 3, 4}
    for task in TASKS[:4]:
        assert up[task.task_id].host == task.host
        assert task.t_ns < up[task.task_id].t_ns < back[task.task_id].t_ns
    # Task 3 waits behind task 1 on UE 1's connection to the MEC.
    assert up[3].t_ns >= up[1].t_ns


def test_transfers_file_matches_the_tasks(with_tasks: Episode) -> None:
    rows = {
        (int(r["task_id"]), r["direction"]): r
        for r in read_csv(with_tasks.workdir / TRANSFERS_FILE)
    }
    for task in TASKS[:4]:
        u, d = rows[task.task_id, "up"], rows[task.task_id, "down"]
        assert u["status"] == d["status"] == "ok"
        assert int(u["imsi"]) == int(d["imsi"]) == task.imsi
        assert u["host"] == d["host"] == task.host
        assert int(u["bytes"]) == 16 + task.d_in and int(d["bytes"]) == 12 + task.d_out
        assert int(u["t_start_ns"]) == task.t_ns
        # The result leaves exactly when it was asked to.
        assert int(d["t_start_ns"]) == int(u["t_end_ns"]) + EXEC_NS
        assert int(u["t_end_ns"]) > int(u["t_start_ns"]) and int(d["t_end_ns"]) > int(
            d["t_start_ns"]
        )
        assert int(u["nr_tb_bytes"]) + int(u["lte_tb_bytes"]) > 0, "no radio bytes for an upload"
    unfinished = rows[5, "up"]
    assert unfinished["status"] == "unfinished" and unfinished["t_end_ns"] == ""
    assert (5, "down") not in rows


# -- pauses ----------------------------------------------------------------------------


def test_the_agent_sees_the_grid_only(with_tasks: Episode) -> None:
    grid = [p for p in with_tasks.pauses if p.reason == "grid"]
    assert [p.t_ns for p in grid] == [(100 * k + 5) * MS for k in range(1, 20)]
    assert with_tasks.steps == len(grid)
    assert [p.seq for p in with_tasks.pauses] == list(range(1, len(with_tasks.pauses) + 1))


def test_every_event_reaches_python_once(with_tasks: Episode) -> None:
    event_pauses = [p for p in with_tasks.pauses if p.reason == "event"]
    assert event_pauses and all(p.events for p in event_pauses)
    events = [(type(e).__name__, e.task_id) for p in with_tasks.pauses for e in p.events]
    assert len(events) == len(set(events))
    # Tasks 1 and 3 reach the MEC in one TCP segment, and their results come
    # back in one: the events of one instant share a pause.
    together = [p for p in with_tasks.pauses if {1, 3} <= {e.task_id for e in p.events}]
    assert [len(p.events) for p in together] == [2, 2]


def test_wakes_pause_ns3_at_the_instant_asked(with_tasks: Episode) -> None:
    at = {p.t_ns: p.reason for p in with_tasks.pauses}
    assert at[WAKE_OFF_GRID] == "wake"
    assert at[WAKE_ON_GRID] == "grid"  # a wake on the grid is the grid pause
    assert sum(1 for p in with_tasks.pauses if p.t_ns == WAKE_ON_GRID) == 1


def test_pauses_file_has_one_row_per_pause(with_tasks: Episode) -> None:
    rows = read_csv(with_tasks.workdir / PAUSES_FILE)
    pauses = with_tasks.pauses
    assert [(int(r["seq"]), int(r["t_ns"]), r["reason"]) for r in rows] == [
        (p.seq, p.t_ns, p.reason) for p in pauses
    ]
    assert [int(r["events"]) for r in rows] == [len(p.events) for p in pauses]


def test_same_seed_same_tasks_same_files(with_tasks: Episode, tree: Path, tmp_path: Path) -> None:
    again = run_episode(
        tree, tmp_path, EDGE, FixedExecution(TASKS, wakes=(WAKE_OFF_GRID, WAKE_ON_GRID))
    )
    names = (*KPM_FILES, TRANSFERS_FILE)
    assert digests(again.workdir, names) == digests(with_tasks.workdir, names)


# -- errors ----------------------------------------------------------------------------


def test_a_bad_request_stops_ns3_with_its_reason(tree: Path, tmp_path: Path) -> None:
    """ns-3 checks requests too. Python never writes this one (EdgeLink refuses
    it), so the test writes it to the file itself."""

    def bad(pause: Pause) -> list[Request]:
        if pause.seq == 2:
            (next((tmp_path / "run").iterdir()) / REQUESTS_FILE).write_text(
                f"return,99,{pause.t_ns}\n"
            )
        return []

    with pytest.raises(Ns3ProcessError, match="return of unknown task 99"):
        run_episode(tree, tmp_path / "run", EDGE, bad)
