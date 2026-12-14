# ns-3 module `deltasim`

Everything DeltaSim adds to ns-3 lives here, as a standard ns-3 contrib
module linked into `<ns-3>/contrib/deltasim` by `ns3/scripts/link-into-ns3.sh`.
The rule is **no patches to ns-O-RAN**: only public APIs; see
[ADR-0001](../../../docs/adr/0001-structural-decisions.md).

| Class | Phase | Role |
| --- | --- | --- |
| `ControlBridge` | F1 | Runs the lockstep handshake with Python, reads `deltasim_actions.csv` at every decision instant, schedules each action at `t_dec + delay_ns` and applies it with the public `LteEnbNetDevice::SetUeQoS`. Writes `applied.csv`. |
| `OutcomeRecorder` | F1 | Measures what each UE receives (throughput, one-way delay) at the UE, per control period, independently of the KPMs the agents observe. Writes `outcome.csv` and `outcome_totals.csv`. |
| `TaskOffloadApp` | F2 | Sends a task as TCP packets on the UE uplink to the MEC or cloud host and logs when it fully arrives (designed, not implemented). |

## ControlBridge

Decision instants are `t_dec = k·T + 5 ms` (k ≥ 1), the same as ns-O-RAN's
own control path, which leaves time for the KPM reports of period k to reach
their files. At each one the bridge:

1. posts `/sem_metrics_<run folder>` and waits on `/sem_control_<run folder>`
   (both created by nsoran); ns-3 is paused while the agents decide;
2. reads `deltasim_actions.csv`, one action per line, and empties it:

   ```text
   t_obs_ms,action_id,imsi,lte_fraction,delay_ns
   300,1,1,1.0,500000000
   ```

3. schedules each action at `t_apply = t_dec + delay_ns`;
4. at `t_apply`, sets the share of the UE's downlink packets sent over LTE
   (`McEnbPdcp::perPckToLTE`, 0.5 by default) and appends a line to
   `applied.csv`:

   ```text
   action_id,imsi,lte_fraction,t_obs_ms,t_dec_ns,t_apply_ns,t_applied_ns,status
   1,1,1,300,305000000,805000000,805000000,applied
   ```

   `status` is `applied`, `unknown_ue` (no such IMSI attached at `t_apply`),
   or `episode_ended` (due after the end of the simulation; `t_applied_ns`
   empty).

The eNB's own control path (`LteEnbNetDevice::ControlFileName`,
`UseSemaphores`) must stay off; `Install` stops with a message otherwise.
Without lockstep (`UseSemaphores=false`) steps 2 to 4 still run, so an
actions file written beforehand drives ns-3 alone.

Why not ns-O-RAN's control file: it is read once per period and applied at
that moment, ignoring its timestamp column, so every delay would be rounded up
to the next multiple of T.

## OutcomeRecorder

The KPM files are what agents see; the outcome is what they are judged by, so
it is measured apart. ns-O-RAN's own PDCP statistics (`DlE2PdcpStats.txt`)
are not used for this: the eNB and gNB reset them when they build their
reports, so their periods follow the reporting schedule.

The recorder listens to each UE's `PacketSink` and reads the sequence number
and send time that `UdpClient` writes in every packet (`SeqTsHeader`). When
the simulation ends it writes:

```text
outcome.csv          one row per UE per period T
t_ms,imsi,rx_packets,rx_bytes,delay_mean_ms,delay_max_ms
200,3,100,128000,15.185316,19.999999

outcome_totals.csv   one row per UE
imsi,tx_packets,tx_bytes,rx_packets,rx_bytes
3,9800,12544000,9715,12435200
```

A row stamped `t_ms` covers packets received in `(t_ms − T, t_ms]`. Delay is
one way, from the server's application to the UE's, so it includes the core
network. The recorder schedules no events and draws no random numbers: a run
with it gives the same KPM files as a run without it.

## Building

A module added to a tree that was already configured needs CMake to run again;
`ns3/scripts/build-ns3.sh` does it, keeping the tree's options. Adding the
module changes no other module's build commands, so only the module and the
scenario compile; a later change to the module recompiles only the module
(a few seconds).
