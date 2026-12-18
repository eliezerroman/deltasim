# SPDX-License-Identifier: GPL-2.0-or-later
"""Python's end of the edge protocol with the ns-3 ``ControlBridge`` (F2).

With the edge on, ns-3 pauses at three kinds of instants (ADR-0002,
decision 1): every decision instant of the T grid, the end of every task
transfer, and every instant Python asked for. At each pause it writes
``edge_pause.csv`` and runs the usual semaphore handshake; while it waits,
Python appends its requests to ``edge_requests.csv``. ns-3 reads that file
when it is released, then empties it. The format of both files is in
``docs/reference/edge-protocol.md``.

This module does not import nsoran, so it is tested without ns-3. The
``LockstepEnv`` (``nsoran_adapter.py``) runs the loop over the pauses.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PAUSE_FILE = "edge_pause.csv"
"""Written by ns-3 at every pause, overwritten at the next one."""
REQUESTS_FILE = "edge_requests.csv"
"""Appended to by Python during a pause; read and emptied by ns-3."""
TRANSFERS_FILE = "edge_transfers.csv"
"""One row per task transfer, written by ns-3's ``EdgeRecorder``."""
PAUSES_FILE = "pauses.csv"
"""One row per pause with the wall time ns-3 spent in it (diagnostics only)."""

TASK_HEADER_BYTES = 16
"""Bytes of the header in front of every task: id (8), D_in (4), D_out (4)."""
RESULT_HEADER_BYTES = 12
"""Bytes of the header in front of every result: id (8), D_out (4)."""

DEFAULT_CONNECT_AT_MS = 500
"""When the UEs open their TCP connections to the hosts (the F2 spike's value)."""
DEFAULT_TCP_MIN_RTO_MS = 200
"""TCP's minimum retransmission timeout on the edge's sockets: Linux's
``TCP_RTO_MIN`` (HZ/5 in ``include/net/tcp.h``), not ns-3's 1 s (RFC 6298).
See docs/reference/edge-protocol.md."""

U32_MAX = 2**32 - 1
U64_MAX = 2**64 - 1
_HOST_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

PauseReason = Literal["grid", "event", "wake"]
_REASONS: tuple[PauseReason, ...] = ("grid", "event", "wake")


class EdgeProtocolError(RuntimeError):
    """The two ends of the edge protocol disagree: a bug, never bad input."""


# -- hosts -----------------------------------------------------------------------


@dataclass(frozen=True)
class EdgeHost:
    """A host behind the PGW (ADR-0002, decision 5).

    Attributes:
        name: lower-case name used in the files, e.g. ``mec`` or ``cloud``.
        rate_bps: rate of the point-to-point link between the PGW and the host.
        delay_ns: one-way delay of that link.
    """

    name: str
    rate_bps: int
    delay_ns: int

    def __post_init__(self) -> None:
        if not _HOST_NAME.match(self.name):
            raise ValueError(
                f"host name {self.name!r}: use 1 to 32 lower-case letters, digits, '_' or '-', "
                "starting with a letter"
            )
        if not _is_int(self.rate_bps) or self.rate_bps < 1:
            raise ValueError(f"host {self.name}: rate_bps must be an integer >= 1")
        if not _is_int(self.delay_ns) or self.delay_ns < 0:
            raise ValueError(f"host {self.name}: delay_ns must be an integer >= 0")


@dataclass(frozen=True)
class EdgeSetup:
    """What the ns-3 program needs to build the edge of one episode.

    Attributes:
        hosts: the hosts, at least one, with distinct names.
        connect_at_ms: when every UE opens its TCP connection to every host.
            No task may leave before it.
        tcp_min_rto_ms: minimum retransmission timeout of the edge's TCP sockets.
    """

    hosts: tuple[EdgeHost, ...]
    connect_at_ms: int = DEFAULT_CONNECT_AT_MS
    tcp_min_rto_ms: int = DEFAULT_TCP_MIN_RTO_MS

    def __post_init__(self) -> None:
        if not self.hosts:
            raise ValueError("the edge needs at least one host")
        names = [h.name for h in self.hosts]
        if len(set(names)) != len(names):
            raise ValueError(f"host names must be distinct: {names}")
        if not _is_int(self.connect_at_ms) or self.connect_at_ms < 0:
            raise ValueError("connect_at_ms must be an integer >= 0")
        if not _is_int(self.tcp_min_rto_ms) or self.tcp_min_rto_ms < 1:
            raise ValueError("tcp_min_rto_ms must be an integer >= 1")

    @property
    def host_names(self) -> tuple[str, ...]:
        return tuple(h.name for h in self.hosts)

    def ns3_args(self) -> dict[str, object]:
        """Arguments of the scenario program that turn the edge on."""
        hosts = ",".join(f"{h.name}:{h.rate_bps}bps:{h.delay_ns}ns" for h in self.hosts)
        return {
            "edgeHosts": hosts,
            "edgeConnectAtMs": self.connect_at_ms,
            "edgeTcpMinRtoMs": self.tcp_min_rto_ms,
        }


# -- events and requests ---------------------------------------------------------


@dataclass(frozen=True)
class UploadEnd:
    """The last byte of a task reached its host."""

    task_id: int
    host: str
    t_ns: int


@dataclass(frozen=True)
class ResultEnd:
    """The last byte of a task's result reached its UE."""

    task_id: int
    t_ns: int


Event = UploadEnd | ResultEnd


@dataclass(frozen=True)
class Pause:
    """One pause of ns-3, with the events of its instant."""

    seq: int
    t_ns: int
    reason: PauseReason
    events: tuple[Event, ...] = ()


@dataclass(frozen=True)
class Send:
    """Send a task from a UE to a host at ``t_ns``: a header, then ``d_in`` bytes."""

    task_id: int
    imsi: int
    host: str
    d_in: int
    d_out: int
    t_ns: int


@dataclass(frozen=True)
class Return:
    """Send the result of a task (``d_out`` bytes) back to its UE at ``t_ns``."""

    task_id: int
    t_ns: int


@dataclass(frozen=True)
class Wake:
    """Pause ns-3 at ``t_ns``, even if nothing happens in the network then."""

    t_ns: int


Request = Send | Return | Wake
PauseHandler = Callable[[Pause], Sequence[Request]]
"""Called at every pause; returns what ns-3 must do. Runs while ns-3 waits."""


def format_request(r: Request) -> str:
    """One line of ``edge_requests.csv``, without the newline."""
    if isinstance(r, Send):
        return f"send,{r.task_id},{r.imsi},{r.host},{r.d_in},{r.d_out},{r.t_ns}"
    if isinstance(r, Return):
        return f"return,{r.task_id},{r.t_ns}"
    return f"wake,{r.t_ns}"


def parse_pause(text: str) -> Pause:
    """Parse the content of ``edge_pause.csv``."""
    lines = [line for line in text.splitlines() if line]
    if not lines:
        raise EdgeProtocolError(f"{PAUSE_FILE} is empty")
    head = lines[0].split(",")
    if len(head) != 4 or head[0] != "pause" or head[3] not in _REASONS:
        raise EdgeProtocolError(f"{PAUSE_FILE}: bad first line {lines[0]!r}")
    seq, t_ns = _ints(lines[0], head[1:3])
    reason = _REASONS[_REASONS.index(head[3])]
    events: list[Event] = []
    for line in lines[1:]:
        f = line.split(",")
        if f[0] == "upload_end" and len(f) == 4:
            task_id, t = _ints(line, [f[1], f[3]])
            events.append(UploadEnd(task_id, f[2], t))
        elif f[0] == "result_end" and len(f) == 3:
            task_id, t = _ints(line, f[1:3])
            events.append(ResultEnd(task_id, t))
        else:
            raise EdgeProtocolError(f"{PAUSE_FILE}: unknown event {line!r}")
    return Pause(seq, t_ns, reason, tuple(events))


# -- one episode -----------------------------------------------------------------


class EdgeLink:
    """Reads the pauses of one episode and checks and writes its requests.

    It keeps what both ends must agree on (which tasks were sent, which have
    reached their host, which results are back) and stops at the first
    disagreement with :class:`EdgeProtocolError`. ns-3 checks the requests
    again and aborts on a bad one; checking here first gives a Python
    traceback that points at the caller.
    """

    def __init__(self, setup: EdgeSetup) -> None:
        self.setup = setup
        self._hosts = set(setup.host_names)
        self._connect_at_ns = setup.connect_at_ms * 1_000_000
        self.pause: Pause | None = None
        self._sent: dict[int, str] = {}  # task id -> host
        self._uploaded: set[int] = set()  # reached the host, result not asked for yet
        self._returning: set[int] = set()  # result asked for, not back yet
        self._done: set[int] = set()

    def read_pause(self, folder: Path) -> Pause | None:
        """The pause ns-3 is waiting in, or ``None`` if it wrote no new one."""
        path = folder / PAUSE_FILE
        if not path.is_file():
            return None
        pause = parse_pause(path.read_text())
        last = self.pause.seq if self.pause is not None else 0
        if pause.seq == last:
            return None
        if pause.seq != last + 1:
            raise EdgeProtocolError(f"pause {pause.seq} follows pause {last}: one was missed")
        if last == 0 and pause.reason != "grid":
            raise EdgeProtocolError(f"the first pause must be on the grid, got {pause.reason!r}")
        if self.pause is not None and pause.t_ns < self.pause.t_ns:
            raise EdgeProtocolError(f"pause {pause.seq} goes back in time")
        for e in pause.events:
            self._observe(pause, e)
        self.pause = pause
        return pause

    def _observe(self, pause: Pause, e: Event) -> None:
        if e.t_ns != pause.t_ns:
            raise EdgeProtocolError(f"pause {pause.seq} at {pause.t_ns} ns carries {e}")
        if isinstance(e, UploadEnd):
            if self._sent.get(e.task_id) != e.host or e.task_id in self._uploaded | self._done:
                raise EdgeProtocolError(f"unexpected {e}")
            self._uploaded.add(e.task_id)
        else:
            if e.task_id not in self._returning:
                raise EdgeProtocolError(f"unexpected {e}")
            self._returning.discard(e.task_id)
            self._done.add(e.task_id)

    def check(self, requests: Iterable[Request]) -> list[Request]:
        """Check requests against the current pause and record them.

        All or none: if one request is invalid, none is recorded.
        """
        if self.pause is None:
            raise EdgeProtocolError("requests can only be written while ns-3 is paused")
        now = self.pause.t_ns
        out = list(requests)
        sent = dict(self._sent)
        uploaded = set(self._uploaded)
        returning = set(self._returning)
        for r in out:
            if isinstance(r, Send):
                self._check_send(r, now, sent)
                sent[r.task_id] = r.host
            elif isinstance(r, Return):
                if not _is_int(r.t_ns) or r.t_ns < now:
                    raise ValueError(f"{r}: t_ns must be an integer >= {now} (now)")
                if r.task_id not in uploaded:
                    raise ValueError(f"{r}: the task has not reached its host, or was returned")
                uploaded.discard(r.task_id)
                returning.add(r.task_id)
            elif isinstance(r, Wake):
                if not _is_int(r.t_ns) or r.t_ns <= now:
                    raise ValueError(f"{r}: t_ns must be an integer > {now} (now)")
            else:
                raise TypeError(f"not an edge request: {r!r}")
        self._sent, self._uploaded, self._returning = sent, uploaded, returning
        return out

    def _check_send(self, r: Send, now: int, sent: dict[int, str]) -> None:
        if not _is_int(r.task_id) or not 0 <= r.task_id <= U64_MAX:
            raise ValueError(f"{r}: task_id must be an integer in [0, 2^64)")
        if r.task_id in sent:
            raise ValueError(f"{r}: task {r.task_id} was already sent")
        if not _is_int(r.imsi) or r.imsi < 1:
            raise ValueError(f"{r}: imsi must be an integer >= 1")
        if r.host not in self._hosts:
            raise ValueError(f"{r}: unknown host; the hosts are {sorted(self._hosts)}")
        for name in ("d_in", "d_out"):
            value = getattr(r, name)
            if not _is_int(value) or not 0 <= value <= U32_MAX:
                raise ValueError(f"{r}: {name} must be an integer in [0, 2^32)")
        if not _is_int(r.t_ns) or r.t_ns < max(now, self._connect_at_ns):
            raise ValueError(
                f"{r}: t_ns must be an integer >= now ({now}) and >= connect_at "
                f"({self._connect_at_ns})"
            )

    def write(self, folder: Path, requests: Iterable[Request]) -> int:
        """Check the requests and append them to ``edge_requests.csv``."""
        checked = self.check(requests)
        if checked:
            with (folder / REQUESTS_FILE).open("a") as fh:
                fh.writelines(format_request(r) + "\n" for r in checked)
        return len(checked)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _ints(line: str, fields: Sequence[str]) -> list[int]:
    try:
        return [int(f) for f in fields]
    except ValueError:
        raise EdgeProtocolError(f"{PAUSE_FILE}: not an integer in {line!r}") from None
