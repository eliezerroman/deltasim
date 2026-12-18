# SPDX-License-Identifier: GPL-2.0-or-later
"""The Python end of the edge protocol, without ns-3."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.backends.ns3.edge_protocol import (
    PAUSE_FILE,
    REQUESTS_FILE,
    EdgeHost,
    EdgeLink,
    EdgeProtocolError,
    EdgeSetup,
    Pause,
    Request,
    ResultEnd,
    Return,
    Send,
    UploadEnd,
    Wake,
    format_request,
    parse_pause,
)

MS = 1_000_000
SETUP = EdgeSetup(
    (EdgeHost("mec", 10_000_000_000, 1 * MS), EdgeHost("cloud", 10_000_000_000, 20 * MS))
)


def write_pause(folder: Path, *lines: str) -> None:
    (folder / PAUSE_FILE).write_text("".join(line + "\n" for line in lines))


def link_at_first_pause(folder: Path, t_ns: int = 105 * MS) -> EdgeLink:
    link = EdgeLink(SETUP)
    write_pause(folder, f"pause,1,{t_ns},grid")
    assert link.read_pause(folder) == Pause(1, t_ns, "grid")
    return link


def send(task_id: int = 1, t_ns: int = 600 * MS, host: str = "mec") -> Send:
    return Send(task_id, imsi=1, host=host, d_in=1000, d_out=10, t_ns=t_ns)


# -- setup ------------------------------------------------------------------------


def test_setup_builds_the_program_arguments() -> None:
    assert SETUP.ns3_args() == {
        "edgeHosts": "mec:10000000000bps:1000000ns,cloud:10000000000bps:20000000ns",
        "edgeConnectAtMs": 500,
        "edgeTcpMinRtoMs": 200,
    }
    assert SETUP.host_names == ("mec", "cloud")


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: EdgeHost("MEC", 1, 0), "lower-case"),
        (lambda: EdgeHost("a:b", 1, 0), "lower-case"),
        (lambda: EdgeHost("mec", 0, 0), "rate_bps"),
        (lambda: EdgeHost("mec", 1, -1), "delay_ns"),
        (lambda: EdgeHost("mec", 1.5, 0), "rate_bps"),
        (lambda: EdgeSetup(()), "at least one host"),
        (lambda: EdgeSetup((EdgeHost("a", 1, 0), EdgeHost("a", 2, 0))), "distinct"),
        (lambda: EdgeSetup((EdgeHost("a", 1, 0),), connect_at_ms=-1), "connect_at_ms"),
        (lambda: EdgeSetup((EdgeHost("a", 1, 0),), tcp_min_rto_ms=0), "tcp_min_rto_ms"),
    ],
)
def test_setup_refuses_bad_values(make: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make()  # type: ignore[operator]


# -- files ------------------------------------------------------------------------


def test_pause_file_is_parsed() -> None:
    pause = parse_pause(
        "pause,4,705000000,event\nupload_end,7,mec,705000000\nresult_end,3,705000000\n"
    )
    assert pause == Pause(
        4, 705 * MS, "event", (UploadEnd(7, "mec", 705 * MS), ResultEnd(3, 705 * MS))
    )


@pytest.mark.parametrize(
    "text",
    ["", "pause,1,0,later\n", "pause,x,0,grid\n", "pause,1,0,grid\nupload_end,1,0\n", "hello\n"],
)
def test_bad_pause_files_are_refused(text: str) -> None:
    with pytest.raises(EdgeProtocolError):
        parse_pause(text)


def test_requests_are_formatted() -> None:
    assert format_request(send()) == "send,1,1,mec,1000,10,600000000"
    assert format_request(Return(1, 700 * MS)) == "return,1,700000000"
    assert format_request(Wake(800 * MS)) == "wake,800000000"


# -- one episode ------------------------------------------------------------------


def test_a_task_goes_up_and_comes_back(tmp_path: Path) -> None:
    link = link_at_first_pause(tmp_path)
    assert link.write(tmp_path, [send(1), Wake(650 * MS)]) == 2

    write_pause(tmp_path, f"pause,2,{640 * MS},event", f"upload_end,1,mec,{640 * MS}")
    pause = link.read_pause(tmp_path)
    assert pause is not None and pause.events == (UploadEnd(1, "mec", 640 * MS),)
    link.write(tmp_path, [Return(1, 660 * MS)])

    write_pause(tmp_path, f"pause,3,{690 * MS},event", f"result_end,1,{690 * MS}")
    assert link.read_pause(tmp_path) is not None
    lines = (tmp_path / REQUESTS_FILE).read_text().splitlines()
    assert lines == ["send,1,1,mec,1000,10,600000000", "wake,650000000", "return,1,660000000"]


def test_no_new_pause_reads_as_none(tmp_path: Path) -> None:
    link = EdgeLink(SETUP)
    assert link.read_pause(tmp_path) is None  # no file yet: the edge is off
    link = link_at_first_pause(tmp_path)
    assert link.read_pause(tmp_path) is None  # same seq: ns-3 has ended


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        (["pause,3,200000000,grid"], "missed"),
        (["pause,2,100000000,grid"], "back in time"),
        (["pause,2,200000000,event", "upload_end,9,mec,200000000"], "unexpected"),
        (["pause,2,200000000,event", "result_end,9,200000000"], "unexpected"),
        (["pause,2,200000000,event", "upload_end,9,mec,100000000"], "carries"),
    ],
)
def test_pauses_that_disagree_with_python_stop_the_episode(
    tmp_path: Path, lines: list[str], message: str
) -> None:
    link = link_at_first_pause(tmp_path)
    write_pause(tmp_path, *lines)
    with pytest.raises(EdgeProtocolError, match=message):
        link.read_pause(tmp_path)


def test_two_pauses_may_share_an_instant(tmp_path: Path) -> None:
    """ns-3 pauses again at an instant when it handles an event there after
    the pause (the ControlBridge's comment says when)."""
    link = link_at_first_pause(tmp_path, t_ns=600 * MS)
    link.write(tmp_path, [send(1), send(2)])
    t = 640 * MS
    write_pause(tmp_path, f"pause,2,{t},event", f"upload_end,1,mec,{t}")
    assert link.read_pause(tmp_path) == Pause(2, t, "event", (UploadEnd(1, "mec", t),))
    write_pause(tmp_path, f"pause,3,{t},event", f"upload_end,2,mec,{t}")
    assert link.read_pause(tmp_path) == Pause(3, t, "event", (UploadEnd(2, "mec", t),))


def test_the_first_pause_must_be_on_the_grid(tmp_path: Path) -> None:
    write_pause(tmp_path, "pause,1,1000,event")
    with pytest.raises(EdgeProtocolError, match="first pause"):
        EdgeLink(SETUP).read_pause(tmp_path)


def test_the_upload_must_reach_the_host_it_was_sent_to(tmp_path: Path) -> None:
    link = link_at_first_pause(tmp_path)
    link.write(tmp_path, [send(1, host="mec")])
    write_pause(tmp_path, f"pause,2,{640 * MS},event", f"upload_end,1,cloud,{640 * MS}")
    with pytest.raises(EdgeProtocolError, match="unexpected"):
        link.read_pause(tmp_path)


@pytest.mark.parametrize(
    ("requests", "message"),
    [
        ([send(1, t_ns=100 * MS)], "now"),
        ([send(1, t_ns=400 * MS)], "connect_at"),
        ([send(1, host="moon")], "unknown host"),
        ([send(1), send(1)], "already sent"),
        ([Send(1, 0, "mec", 1, 1, 600 * MS)], "imsi"),
        ([Send(1, 1, "mec", 2**32, 1, 600 * MS)], "d_in"),
        ([Send(1, 1, "mec", 1, -1, 600 * MS)], "d_out"),
        ([Send(-1, 1, "mec", 1, 1, 600 * MS)], "task_id"),
        ([Return(1, 700 * MS)], "not reached"),
        ([Wake(105 * MS)], "> 105000000"),
    ],
)
def test_bad_requests_are_refused_and_nothing_is_written(
    tmp_path: Path, requests: list[Request], message: str
) -> None:
    link = link_at_first_pause(tmp_path)
    with pytest.raises(ValueError, match=message):
        link.write(tmp_path, requests)
    assert not (tmp_path / REQUESTS_FILE).exists()


def test_a_refused_batch_records_nothing(tmp_path: Path) -> None:
    link = link_at_first_pause(tmp_path)
    with pytest.raises(ValueError):
        link.write(tmp_path, [send(1), send(2, host="moon")])
    assert link.write(tmp_path, [send(1)]) == 1  # task 1 was not recorded as sent


def test_requests_need_a_pause(tmp_path: Path) -> None:
    with pytest.raises(EdgeProtocolError, match="paused"):
        EdgeLink(SETUP).write(tmp_path, [Wake(1)])


def test_a_result_is_asked_for_once(tmp_path: Path) -> None:
    link = link_at_first_pause(tmp_path)
    link.write(tmp_path, [send(1)])
    write_pause(tmp_path, f"pause,2,{640 * MS},event", f"upload_end,1,mec,{640 * MS}")
    link.read_pause(tmp_path)
    link.write(tmp_path, [Return(1, 640 * MS)])
    with pytest.raises(ValueError, match="returned"):
        link.write(tmp_path, [Return(1, 650 * MS)])
