# ns-3 module `deltasim` (from F1)

Everything DeltaSim adds to ns-3 lives here, as a standard ns-3 contrib
module linked into `<ns-3>/contrib/deltasim` by `ns3/scripts/link-into-ns3.sh`.
The rule is **no patches to ns-O-RAN**; see
[ADR-0001](../../../docs/adr/0001-structural-decisions.md).

Planned classes (designed, not implemented):

| Class | Phase | Role |
| --- | --- | --- |
| `ControlBridge` | F1 | Owns the semaphore handshake (`/sem_metrics_<dir>`, `/sem_control_<dir>`), reads the typed action file and schedules each action at its `t_apply_ms` with `Simulator::Schedule`. Applies `qos_split` through the public `LteEnbNetDevice::SetUeQoS`. Writes `applied.csv`. |
| `TaskOffloadApp` | F2 | Sends a task as TCP packets on the UE uplink to the MEC or cloud host and logs when it fully arrives. |
| `DeltaSimHelper` | F1 | Installs the bridge on a scenario in one call. |

Create the skeleton with ns-3's own tool when F1 starts:

```bash
cd <ns-3> && ./utils/create-module.py contrib/deltasim
```

then move the generated files here and keep the link.
