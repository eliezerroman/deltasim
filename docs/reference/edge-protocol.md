# Edge protocol (ns-3 side)

How Python and ns-3 run the edge of F2 together: the hosts ns-3 builds, the
TCP transfers of tasks and results, the pauses at edge events, the two files
of each pause and the files ns-3 writes. The design is in
[ADR-0002](../adr/0002-edge-and-offloading.md); the models that run on the
Python side (tasks, profiles, nodes, energy) are in
[Edge models](edge-models.md).

**Status (F2, step 4).** ns-3 and the protocol are done; coupling them to the
SimPy edge model is step 5. Until then the edge is driven from Python code:
`Ns3Backend(..., edge=EdgeSetup(...), pause_handler=...)`, as the integration
tests do (`tests/integration/test_edge_ns3.py`). Hosts are not in the YAML
files yet.

## What ns-3 builds

| Piece | What it is |
| --- | --- |
| Host | A node behind the PGW with its own point-to-point link: the declared rate and one-way delay, MTU 2500 as scenario A's remote host. Host h (from 1) gets network `20.h.0.0/16` and a static route back to the UEs' `7.0.0.0/8`. |
| `TaskServer` | One per host, on TCP port 9000. It reads tasks, reports each upload end and sends a result when Python asks. |
| `TaskOffloadApp` | One per UE. At `ConnectAt` it opens one TCP connection to every host and keeps it for the whole episode (ADR-0002, decision 6). Tasks to one host share that connection, first in, first out. |
| `EdgeRecorder` | Writes `edge_transfers.csv`. |

The hosts only move bytes. How long a task runs on a host is Python's
business: the result leaves at the instant of Python's `return` request.

### TCP

The edge's sockets are the only TCP in scenario A. They use ns-3's defaults
(Cubic, SACK, an initial window of 10 segments, a delayed ACK every 2
segments) except for three settings:

| Setting | Value | Why |
| --- | --- | --- |
| Segment size | 1400 B | As in the F2 spike; ns-3's default is 536 B. |
| Minimum retransmission timeout (`MinRto`) | 200 ms | Linux's `TCP_RTO_MIN`, `HZ/5` (`include/net/tcp.h`), what servers and Android phones run. ns-3's default is 1 s, the minimum that RFC 6298 recommends ([doi:10.17487/rfc6298](https://doi.org/10.17487/rfc6298)). A result lost in a congested downlink waits for this timeout, so the choice shows in task latency. |
| Retransmission timeouts before giving up (`DataRetries`) | 15 | Linux's `tcp_retries2` default (`TCP_RETR2`, `include/net/tcp.h`), a hypothetical 924.6 s with Linux's timers; RFC 1122 asks for at least 100 s (both in Linux's `Documentation/networking/ip-sysctl.rst`). ns-3's default is 6. ns-3 doubles the RTO at each timeout, but sets it back to its computed value whenever the socket sends an empty segment (`SendEmptyPacket` in `tcp-socket-base.cc`), as a server does to acknowledge a UE's uploads. So the timeouts of a stalled download can come far faster than Linux's: in gate G3, during a radio outage of scenario B, the MEC's 6 came 0.4 to 3.5 s apart and ran out 9.2 s after the last new ACK, and its connection to the UE gave up. 15 gives more room, not a fixed time. |

Connections accepted by a server copy all three from its listening socket.
A connection that gives up all the same stops the run with a message that
names the UE and the instant, so that no task vanishes. `DataRetries` is the
attribute `ns3::deltasim::EdgeOffload::TcpDataRetries`; no program argument
or YAML field sets it.

### Program arguments

`EdgeSetup.ns3_args()` sets them; `Ns3Backend` adds them to the scenario's
arguments.

| Argument | Default | Meaning |
| --- | --- | --- |
| `--edgeHosts` | empty (edge off) | Hosts separated by commas, each `name:rate:delay` in ns-3's units, e.g. `mec:10000000000bps:1000000ns,cloud:10000000000bps:20000000ns`. A name is a lowercase letter, then up to 31 lowercase letters, digits, `_` or `-`. At most 255 hosts. Needs `--actionsFileName` (the `ControlBridge`). |
| `--edgeConnectAtMs` | 500 | When every UE opens its connections. No task may leave earlier. |
| `--edgeTcpMinRtoMs` | 200 | `MinRto` above. |

### Bytes on the wire

A task is a 16-byte header followed by `D_in` bytes; a result is a 12-byte
header followed by `D_out` bytes. Headers are big-endian; bodies are zeros.

```text
task header    task_id u64 | d_in u32 | d_out u32
result header  task_id u64 | d_out u32
```

A task's upload ends when its last byte reaches the server; a result ends when
its last byte reaches the UE's application.

## Pauses

With the edge on, ns-3 pauses at three kinds of instant, each with the same
handshake as the decision instants of F1 (`/sem_metrics_<run>`, then
`/sem_control_<run>`):

| Reason | When | What Python does |
| --- | --- | --- |
| `grid` | `t = k·T + 5 ms`, k ≥ 1 | The agents step and actions are read, as without the edge. |
| `event` | A task's upload ended or a result reached its UE | Answers the events with requests; the agents do not step. |
| `wake` | An instant Python asked for with `wake` | Sends requests due then (in step 5: a task that arrives at a UE). |

The events ns-3 handles at one instant before its pause share that pause, and
events or wakes at a grid instant go in the grid pause when ns-3 handles them
before the decision point. ns-3 runs the events of one instant in the order
they were scheduled, so an event it handles after a pause at that instant gets
another pause at the same instant (rare). A `wake` adds no pause at an instant
that already has one.

On the Python side, `LockstepEnv` calls the pause handler at every pause, the
grid included, and returns to the agents only at the grid: they see as many
steps with the edge as without it.

### The two files of a pause

Both live in the run folder. Before each pause ns-3 writes `edge_pause.csv`:

```text
pause,<seq>,<t_ns>,<grid|event|wake>
upload_end,<task_id>,<host>,<t_ns>      one line per event
result_end,<task_id>,<t_ns>
```

During the pause Python appends its requests to `edge_requests.csv`; ns-3
reads them and empties the file once it is released:

```text
send,<task_id>,<imsi>,<host>,<d_in>,<d_out>,<t_ns>   UE imsi sends a task at t_ns
return,<task_id>,<t_ns>                              the host sends the result at t_ns
wake,<t_ns>                                          pause again at t_ns
```

Times are integer nanoseconds of simulated time. Python (`EdgeLink` in
`deltasim.backends.ns3.edge_protocol`) checks every pause and every request
before writing; a batch with one bad request writes nothing. The rules:

| Request | Rule |
| --- | --- |
| `send` | `task_id` new and in 0…2⁶⁴−1; `imsi` ≥ 1; the host exists; `d_in` and `d_out` in 0…2³²−1; `t_ns` ≥ now and ≥ `ConnectAt`. |
| `return` | The task's upload has ended and it has not been returned; `t_ns` ≥ now. |
| `wake` | `t_ns` > now. |

A pause that disagrees with what Python sent (a skipped `seq`, time going
back, an event for a task never sent or not uploaded, an event at another
instant than its pause) raises `EdgeProtocolError`. ns-3 checks requests
again and stops on a bad one with a message, which `Ns3Backend` raises as
`Ns3ProcessError` with the tail of ns-3's stderr. A lost TCP connection also
stops ns-3: the edge has no recovery.

## Files ns-3 writes

In the run folder, next to the KPM files. They are not copied to the seed's
outputs yet; `tasks.csv` and `edge_state.csv` come with step 5.

### `pauses.csv`

One row per pause, grid included.

| Column | Meaning |
| --- | --- |
| `seq` | 1, 2, … in order. |
| `t_ns` | Simulated instant. |
| `reason` | `grid`, `event` or `wake`. |
| `events` | Events in the pause file. |
| `requests` | Requests read after the pause. |
| `blocked_us` | Wall time ns-3 spent waiting for Python, in µs. |

### `edge_transfers.csv`

One row per transfer: the upload of a task (`up`) and the download of its
result (`down`).

| Column | Meaning |
| --- | --- |
| `task_id`, `imsi`, `host` | The task, its UE and its host. |
| `direction` | `up` or `down`. |
| `bytes` | Header and body: `16 + d_in` up, `12 + d_out` down. |
| `t_start_ns` | When the bytes were written to the socket: the `send` or `return` instant. |
| `t_end_ns` | When the last byte reached the other side; empty if unfinished. |
| `nr_tb_bytes`, `lte_tb_bytes` | Transport-block bytes the UE's PHY sent (up) or received (down) on each radio between start and end. They show how the transfer was split between the radios, and also count the UE's other traffic in that interval (scenario A's UDP flow on the downlink, TCP ACKs on the uplink), other transfers of the same UE and HARQ retransmissions. |
| `status` | `ok`, or `unfinished` for a transfer still running when the episode ended. |

The radio counters come from four traces at the UE: `MmWaveUePhy`
`ReportUplinkTbSize` and `ReportDownlinkTbSize` for NR, `LteUePhy`
`UlPhyTransmission` and the downlink `LteSpectrumPhy` `DlPhyReception` for
LTE. ns-O-RAN's two uplink E2 RLC files receive the same traces and cannot
tell the radios apart (F2 spike).

## The edge and scenario A's numbers

- **NR HARQ processes.** Scenario A sets 40 HARQ processes instead of 20,
  edge on or off: with 20, task uploads run ns-O-RAN's NR scheduler out of
  uplink HARQ processes and stop it at an assertion (F2 spike). Without the
  edge (seeds 1 and 2, 2 s), 40 gave byte for byte the KPM files and
  `outcome.csv` of 20.
- **Hosts alone change nothing.** The hosts are built with explicit random
  streams, so with hosts but no connection opened during the run (`ConnectAt`
  after the end), every KPM file and `outcome.csv` is byte for byte that of a
  run without the edge (`test_hosts_alone_change_no_kpm`).
- **Connections do change the numbers.** At `ConnectAt` each UE opens one
  connection per host; the handshake packets are real traffic on its radio.
  From then on the scheduling, and with it the KPM files and `outcome.csv`,
  differ from a run without the edge. In a 2 s run with two hosts and no
  task, each UE's received packets differed by at most 5 of 1800. This is the
  edge's own traffic, like the tasks that follow; compare runs with and
  without the edge across seeds, not row by row.
- **Determinism.** The same seed and the same requests give the same files
  (`test_same_seed_same_tasks_same_files`).
