# F2 spike: what the edge model needs from ns-3 (F2)

**Question.** Before the ns-3 side of the edge model is written
([ADR-0002](../../docs/adr/0002-edge-and-offloading.md)), can ns-O-RAN and
DeltaSim's lockstep do what that model needs? Seven questions:

1. Do tasks sent over TCP by the UEs, through EN-DC, reach a host behind the
   PGW, and do their results come back?
2. Can ns-3 pause when an upload ends, and send the result at the instant the
   Python side gives (ADR-0002, decision 1)?
3. Do two hosts serve tasks at the same time?
4. Which radio carries the uplink in scenario A?
5. What does a pause cost?
6. One persistent TCP connection per (UE, host), or one per task (decision 6)?
7. With the edge off, are the KPMs those of scenario A? And do hosts with no
   tasks change them?

This is a **throwaway spike and a functional check, not an experiment**: one
load, three seeds, 6 s of simulated time, and test values for every task
parameter. The code stays here for the record. PR 2 of F2 writes the real
ns-3 side from what it shows.

## What it is

[`ns3/f2-spike.cc`](ns3/f2-spike.cc) is scenario A unchanged. It keeps every
line of `ns3/scenarios/deltasim-scenario-a.cc` at commit 0cc3443, the last
change to that file. Everything new sits behind parameters that are off by
default:

- **Two hosts behind the PGW**: `mec`, 1 ms one way, and `cloud`, 20 ms one
  way. Each has its own 10 Gb/s point-to-point link.
- **A task server on each host and a task client on each UE.**
  - Tasks arrive at each UE as a Poisson process (1 per second by default).
    They alternate between the two hosts.
  - Each task is a 16-byte header (id, D_in, D_out) plus D_in bytes over TCP.
    The host answers with a 12-byte header plus D_out bytes.
  - D_in is 150528 bytes, one 224×224×3 image, MobileNetV2's input. D_out is
    4000 bytes, 1000 float32 scores.
  - Execution takes 20 ms on the MEC and 5 ms in the cloud. These are test
    values, not profiles.
  - The TCP segment is 1400 bytes; ns-3's default is 536.
- **Three ways to decide when a result leaves the host:**
  - `internal`: the host sends it at upload end + t_exec, with no pause.
  - `event`: ns-3 pauses when the last byte of the upload arrives, and Python
    answers with the instant to send.
  - `wake`: Python asks to be woken at that instant, and at that pause says
    "send".
- **A lockstep with Python**, with the same semaphores and files as the
  `ControlBridge`: a pause every T = 100 ms (the grid), plus pauses for
  events and for requested wakes. Events at the same instant share one pause.
- **Counters:**
  - the times of each task (`spike_tasks.csv`);
  - uplink transport-block bytes per UE and radio, read at each UE's PHY
    (`spike_ul.csv`);
  - the RRC switches between LTE and NR (`spike_switch.csv`);
  - each pause (`spike_pauses.csv`);
  - after the run, how many automatic RNG streams were taken.

[`spike.py`](spike.py) is the Python side, a stand-in for SimPy. It answers
each pause with the same rule that `internal` mode applies: upload end plus
t_exec of that host. So every mode must give the same tasks and the same
KPMs, and any difference is an error of the pauses.

**No file of ns-O-RAN was changed.** Two settings are given as attributes on
the command line; [Problems found](#problems-found) says why:
`ns3::MmWavePhyMacCommon::NumHarqProcess=40`, and building the hosts with
explicit RNG streams (`edgeStreams=fixed`).

| Variant | Group | What it runs | It checks |
| --- | --- | --- | --- |
| `scenario-a` | kpm | the `deltasim-scenario-a` program itself | the reference KPMs |
| `edge-off` | kpm | the spike program, edge off | Q7: the same KPMs as scenario A |
| `hosts-idle` | kpm | hosts on, no tasks, the two settings | Q7: the same KPMs as scenario A |
| `hosts-idle-auto` | kpm | the same, with the hosts' RNG streams on auto | why the stream setting is needed |
| `tasks-internal` | timing | 1 task/s per UE, no pauses | reference for the timing group |
| `tasks-grid` | timing | the same, with a pause every 100 ms | Q2: the same tasks and KPMs |
| `tasks-event` | timing | + a pause at every upload end; Python gives the instant | Q2 |
| `tasks-wake` | timing | + Python asks for a pause at that instant, then says send | Q2 |
| `idle-ref`, `idle-tick` | timing | hosts on, no tasks; without pauses, then with one every 100 us | Q5: the cost of a pause |
| `both-event` | hosts | every arrival sends one task to each host at once, `event` mode | Q3 |
| `persistent-r1`, `pertask-r1`, `persistent-r3`, `pertask-r3` | conn | one connection per (UE, host) or per task, at 1 and 3 tasks/s per UE | Q6 |
| `lte-uplink` | path | ns-O-RAN's `McUePdcp::LteUplink=true` (all uplink over LTE) | that the uplink counters see LTE |
| `harq-20` | harq | 20 HARQ processes, ns-O-RAN's default | reproduces the first problem |

Seeds 1 to 3: 51 runs in all.
- The groups other than timing take about 9 minutes, with 4 runs at a time on
  4 cores.
- The timing group runs one at a time, so that its wall times can be
  compared, and takes about 22 minutes.
- `repeat` then runs three of the timing variants three more times on seed 1,
  alternating, to see how much the same run varies (10 minutes).

## Running it

The spike needs an ns-O-RAN tree with DeltaSim linked into it
(`ns3/scripts/link-into-ns3.sh`), in `$DELTASIM_NS3_PATH`, and the Python
extras (`uv sync --all-extras`, for `posix_ipc`). Link the program as a
scratch program, configure again (CMake finds scratch programs at configure
time) and build it:

```bash
ln -sfn "$PWD/studies/f2-spike/ns3/f2-spike.cc" "$DELTASIM_NS3_PATH/scratch/f2-spike.cc"
```

```bash
(cd "$DELTASIM_NS3_PATH" && cmake -S . -B cmake-cache > /dev/null && ./ns3 build f2-spike)
```

Then run the variants and write the report:

```bash
uv run python studies/f2-spike/spike.py run --jobs 4 --only kpm hosts conn path harq
```

```bash
uv run python studies/f2-spike/spike.py run --jobs 1 --only timing
```

```bash
uv run python studies/f2-spike/spike.py repeat
```

```bash
uv run python studies/f2-spike/spike.py report
```

`run` skips runs that already ended with exit code 0. The symlink is not
part of ns-O-RAN: do not commit it in that tree. The Docker image is not
covered. Its ns-3 tree is built into the image and the container user cannot
write to it; PR 2 moves this code into the DeltaSim module, which the image
builds.

The results below come from:
- DeltaSim at commit 93edd14, plus this study;
- the ns-O-RAN commit in `ns3/upstream.lock` (8c42089), built with the
  `default` (debug) profile, examples and tests on;
- a 4-vCPU Linux VM.

The release image runs ns-3 faster, so its wall times will differ.

## How to read the report

[results/report.md](results/report.md) has six sections:

1. **KPMs.** The hash of each run's KPM files (the same files G0 compares),
   and which runs of the same seed share it. Also how many automatic RNG
   streams the run took.
2. **Tasks.**
   - How many tasks arrived and how many came back.
   - Whether each result left at its due instant, and whether that instant is
     upload end + t_exec.
   - A hash of the task times, without the mode column, so that the modes can
     be compared.
   - For `both-event`, whether the two tasks of an arrival ran at once.
3. **Latency** per host, counted from the arrival at the UE:
   - until the first byte goes into TCP;
   - until the upload ends;
   - until the result reaches the UE.
4. **Uplink path.** Uplink transport-block bytes per radio, and RRC switches.
5. **Pauses.** Counts by reason, the time ns-3 waits for Python at each pause
   (inside ns-3, from posting the semaphore until the answer), and Python's
   own time.
6. **Cost per pause from wall time.** The extra wall time of a run with
   pauses over the same run without, divided by its pauses. How much the
   same run varies is in [results/repeats.csv](results/repeats.csv).

## Results

Run on 2026-12-17: 51 runs. Only `harq-20` seed 2 failed, and it was meant
to (see the first problem below). The full report is in
[results/report.md](results/report.md).

1. **Tasks go up and come back over TCP through EN-DC (Q1).**
   - At 1 task/s per UE, 23 of 25 tasks came back on seed 1, 11 of 18 on
     seed 2 and 15 of 20 on seed 3. A 150 kB upload to the MEC takes 231 ms
     (median).
   - The others were still uploading when the run ended, or their result
     was still on its way down.
   - Over all the runs, 46 results left a host and did not reach the UE by
     6 s. The earliest of them left at 3.2 s.
   - The result goes down the same bearer as scenario A's UDP traffic. In
     the cases checked, that UE's downlink was congested for a second or
     more: it received about half of its UDP packets, with delays of up to
     280 ms. TCP segments are lost with the UDP ones, and TCP then waits for
     its retransmission timer, 1 s at least in ns-3 (`MinRto`).
   - No result arrived out of order. A result that is not back holds back
     the later ones on the same connection, as TCP does.
2. **The result leaves at the instant Python gives, to the nanosecond (Q2).**
   - In every run, every result left at its due instant, and that instant
     was upload end + t_exec.
   - `tasks-internal`, `tasks-grid`, `tasks-event` and `tasks-wake` give the
     same task times and the same KPMs on each seed. Pausing ns-3, at the
     grid, at events or at requested wakes, changes nothing in the
     simulation.
   - `idle-tick`, with about 59 000 pauses, gives the same KPMs as
     `idle-ref` and as scenario A.
3. **Two hosts serve tasks at once (Q3).** In `both-event`, every arrival
   sends one task to each host.
   - Both results came back for 14 of 25 arrivals on seed 1, 5 of 18 on
     seed 2 and 6 of 20 on seed 3. The rest were still uploading at the end:
     two tasks per arrival double the load on the uplink.
   - The two uploads of an arrival overlapped in time in 9, 4 and 5
     arrivals.
   - Every result left at its due instant (40, 20 and 21 of them).
4. **The uplink goes over NR, and over LTE only while the RRC has the UE on
   LTE (Q4).**
   - With the default settings, 90.2% to 100% of the uplink bytes went over
     NR. The LTE bytes appear only in runs where the RRC switched a UE to
     LTE: in scenario A the RRC moves the whole split bearer, and the uplink
     follows it (`McUePdcp`).
   - With `LteUplink=true`, all of it went over LTE. This shows that the
     counters see both radios.
   - Scenario A without tasks has no uplink at all.
   - The uplink bytes are 1.4 to 2.3 times the task bytes. They are
     transport blocks: TCP/IP and radio headers, HARQ retransmissions,
     padding.
   - The LTE bytes were checked against the switch log, in 100 ms bins: all
     31 bins with LTE bytes fall while that UE was on LTE.
5. **A pause costs about 1 ms of wall time here (Q5).**
   - `idle-tick` makes 59 008 pauses in 6 s of simulated time. Over
     `idle-ref`, they add 58.5 to 63.6 s of wall time: 0.99 to 1.08 ms per
     pause on the three seeds.
   - About a third of that is ns-3 waiting for Python: 0.34 to 0.39 ms per
     pause. Of that wait, Python's own work takes about 0.2 ms.
   - The rest is ns-3's side of a pause: writing the events file, reading the
     requests, scheduling. It was not measured on its own.
   - The task runs make 59 to 107 pauses each, about 0.1 s of wall time. That
     is below the noise of this VM: four runs of the same variant on seed 1
     differ by up to 6.5 s ([results/repeats.csv](results/repeats.csv)).
     So their wall times do not show the pauses.
   - At this cost, three pauses per task for 1000 tasks would add about 3 s.
6. **One persistent connection per (UE, host) stays (Q6).**
   - A connection per task first waits for the TCP handshake. The median wait
     before the first byte is 14 ms to the MEC and 54 ms to the cloud (at
     least 8 and 47 ms), against 0 with a persistent connection.
   - A persistent connection can make a task wait behind the previous upload
     to the same host.
     - At 1 task/s this shows only in the mean: 13 ms to the cloud, with a
       median of 0.
     - At 3 tasks/s uploads queue: to the cloud, a mean of 139 ms and a
       median of 47 ms.
   - With one load and three seeds, the end-to-end latencies do not separate
     the two modes. They depend more on the RRC switches of each seed.
   - Decision 6 stands. The per-task mode needs no handshake of its own.
7. **With the edge off, the KPMs are scenario A's; with idle hosts, too, but
   only with explicit RNG streams (Q7).**
   - `edge-off` and `hosts-idle` give scenario A's KPMs on all three seeds.
   - `hosts-idle-auto` does not: its hosts take 18 automatic RNG streams
     (206 against 188), and that changes the scenario's random draws (the
     second problem below).
   - The TCP sockets made during the run take none: every run with tasks
     ends at 188.

## Problems found

1. **ns-O-RAN's NR scheduler runs out of uplink HARQ processes.**
   - **What happens.** With 20 HARQ processes (the default), the run stops at
     an assertion in `MmWaveFlexTtiMacScheduler::DoSchedTriggerReq`
     (`dci.m_harqProcess < m_phyMacConfig->GetNumHarqProcess()`,
     `mmwave-flex-tti-mac-scheduler.cc`, line 1619). On seed 2 this happens at
     0.505 s, just after the UEs open their TCP connections. In a first round,
     with the hosts' streams on auto, seed 3 also stopped, at 4.496 s.
   - **Why.** The scheduler's debug log for seed 2 shows the cause.
     - From 0.500 s on, the scheduler gives UE 4 an uplink grant in every
       0.25 ms slot: 6 bytes at MCS 0, too small for what the UE has to send.
     - Since nothing is sent, no HARQ feedback comes back. A process is freed
       only by the HARQ timeout, 20 slots (`HarqDlTimeout`).
     - So the scheduler takes one process per slot, and with 20 of them it
       runs out on the 21st slot. It does not check that a process is free
       (`UpdateUlHarqProcessId` then returns 20).
   - **Release builds.** Without asserts, as in the release image, the next
     lines index `.at(20)` out of range. This was read in the source, not
     run.
   - **Fix, by attribute:** `ns3::MmWavePhyMacCommon::NumHarqProcess=40`,
     more processes than slots in one timeout.
     - It leaves scenario A's KPMs unchanged on all three seeds
       (`hosts-idle`).
     - It leaves unchanged the runs that did not run out: `harq-20` seeds 1
       and 3 give the same tasks and KPMs as `persistent-r1`.
2. **Hosts change the scenario's random draws.**
   - **Why.** In ns-3, a random variable created with no explicit stream
     takes the next number of a global counter when it is created
     (`RngSeedManager::GetNextStreamIndex`).
   - **What happens.**
     - Building the hosts takes 18 of those numbers at setup. Their internet
       stacks have random variables (ARP, ICMPv6, IPv6 extensions).
     - Some of scenario A's random variables are created after that: when
       its objects start at the beginning of the run, or later. They get
       other streams.
     - So the KPMs change with no task at all (`hosts-idle-auto`).
   - **Fix in the spike** (`edgeStreams=fixed`). The hosts are built with an
     explicit stream as the default
     (`Config::SetDefault("ns3::RandomVariableStream::Stream", ...)`), and
     then get streams of their own (`InternetStackHelper::AssignStreams`).
     The counter ends where scenario A's does, and so do the KPMs.
3. **A crash in the per-task mode, gone after a fix in the spike; its cause
   was not isolated.**
   - **What happened.** In a first round, `pertask-r3` seed 1 crashed
     (SIGSEGV) in ns-3's TCP: in `TcpTxBuffer::Update`, called from
     `TcpSocketBase::ProcessOptionSack` on a UE socket that was closing
     (`ProcessWait`).
   - **Two changes in the spike.** It now keeps each connection in its maps
     by `Ptr<Socket>`, not by raw address, which a new socket could take
     over. And it closes a socket after the current event, not inside its
     receive callback.
   - **Result.** The crash did not come back in any per-task run. It also did
     not happen with SACK off (`ns3::TcpSocketBase::Sack=false`).
4. **ns-O-RAN's uplink E2 RLC files cannot tell the radio.**
   `UlE2RlcStats.txt` and `UlE2RlcStatsLte.txt` get the same traces: the
   same lines, with one file behind the other in its buffer. The spike counts
   uplink transport blocks at each UE's PHY instead.
5. **Adding a scratch program means configuring again.** In this debug tree,
   that rebuilt almost all of ns-3 (12 minutes on 4 cores).

## What this means for PR 2

- **Pauses at events and at requested instants work, and they are cheap at
  F2's loads.** Group the events of one instant into one pause, as the spike
  does.
- **Keep one persistent TCP connection per (UE, host)** (decision 6), with a
  header per task.
- **Set `NumHarqProcess=40`** wherever there is uplink traffic, and write
  down why in the scenario. The spike shows it changes nothing in scenario A.
- **Build every node and object of the edge with explicit RNG streams.** Add
  a test that the KPMs with the edge on and no tasks are those with the edge
  off.
- **Keep sockets by `Ptr`, and close them outside their callbacks.** Run the
  per-task mode over several seeds in the ns-3 tests. If the crash comes
  back, look at SACK first.
- **Choose TCP's minimum retransmission timeout and write it down.** ns-3
  uses 1 s (RFC 6298); Linux uses 200 ms. Results lost in a congested
  downlink wait for it.
- **If the edge model needs the radio of each transfer** (radio energy), read
  it at the UE's PHY, as `spike_ul.csv` does, not from the E2 files.
- **Put the ns-3 code in the DeltaSim module**, not in scratch programs, so
  that the image builds it.
