# Observation (what agents read)

Every control step, `decide(obs)` receives an `Observation`
(`deltasim.types`). Source of truth: `src/deltasim/observation.py`; the
tables below are generated from it.

| Attribute | What it holds |
| --- | --- |
| `obs.t_ms` | Simulated time of the step, k × T. |
| `obs.ues` | The newest report of every UE seen so far, by IMSI (`UeReport`): typed fields, and every column in `ue.raw`. |
| `obs.cells` | The newest report of every cell, by cell id (`CellReport`); 1 is the LTE eNB. |
| `obs.kpm` | The raw KPM rows that arrived since the previous step, by file name, all values as text. Empty when the experiment has degradations. |
| `obs.age_ms` | How long after `t_ms` the observation reaches the agents (d_obs, in ms): 0 unless `obs-delay` delays it. A UE report is `obs.t_ms - ue.t_ms + obs.age_ms` old. See the [time model](../explanation/time-model.md). |
| `obs.edge` | With the edge on (F2): the state of the edge's nodes and the tasks finished since the previous step (`EdgeView`, [below](#the-edge-obsedge)); `None` with the edge off. |

When the experiment has [degradations](degradations.md), agents receive a
degraded copy of the observation: values may be noisy or coarse, a UE's
report may be an older one (`ue.t_ms` < `obs.t_ms`) or missing, and only the
typed fields are filled (`obs.kpm` and `ue.raw` are empty). The true
observation stays with the environment; `observations.csv` records both,
step by step ([output reference](outputs.md)).

```python
from deltasim.types import SetLteSplit


def decide(self, obs):
    actions = []
    for ue in obs.ues.values():
        if ue.nr.sinr_db is not None and ue.nr.sinr_db < 15:  # weak NR link
            actions.append(SetLteSplit(ue.imsi, 0.9))
    return actions
```

## How a report is built

- **One instant per report.** A `UeReport` is built only from rows with the
  same timestamp, `ue.t_ms`, across the KPM files of both cells. A file with
  no row for that instant leaves its fields `None`; they are never filled
  from an older report.
- **The newest report stays.** A UE that is not reported at some step keeps
  its previous report, and `obs.t_ms - ue.t_ms` tells how old it is. In
  lockstep every UE is reported at every step, so the two are equal.
- **`None` means not reported or nothing measured**, never 0: for example
  `pdcp.delay_ms` when no packet was received in the period.
- **Units are converted** to Mb/s, ms, dB, bytes and packets. Counts cover one
  reporting period T: ns-O-RAN resets them after each report.
- **Cells.** The eNB is installed first, so it is cell 1; every other cell is
  NR. A UE reported by two gNBs at the same instant is an error: scenario A
  has one gNB.
- **Errors are explicit.** If a column the catalog reads is missing (for
  example after an ns-O-RAN update renames it), or holds something that is not
  a number, the episode stops with an `ObservationError` that names the file,
  the column and the field.

## Fields

<!-- catalog:start -->
### Per UE: `obs.ues[imsi]`

| Field | Unit | Source | Meaning |
| --- | --- | --- | --- |
| `nr.sinr_db` | dB | `cu-cp-cell-<NR>.txt`, `L3 serving SINR` | SINR of the UE on its NR cell, from the gNB's layer-3 (RRC) measurement: 10·log10 of the linear value (mmwave-enb-net-device.cc:972). Not clipped; the 3GPP-encoded column next to it saturates above 40 dB. |
| `nr.buffer_bytes` | bytes | `du-cell-<NR>.txt`, `DRB.BufferSize.Qos.UEID` | Bytes waiting in the UE's NR RLC transmit buffers at the gNB when the report is written. |
| `lte.sinr_db` | dB | `cu-cp-cell-1.txt`, `sameCellSinr` | SINR of the UE on the LTE cell. The eNB of this ns-O-RAN build never receives a measurement and writes 10·log10(0) = -inf (lte-enb-net-device.cc:1403), so it is always None in scenario A. |
| `pdcp.tx_packets` | packets | `cu-up-cell-1.txt`, `Tot.PdcpSduNbrDl.UEID(txDlPackets)` | Downlink PDCP SDUs the eNB sent to the UE in the period, over both RATs. |
| `pdcp.tx_mbps` | Mb/s | `cu-up-cell-1.txt`, `DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)` | Bit rate of those SDUs over the period: what the eNB sent, not what arrived (ns-O-RAN writes kbit/s). |
| `pdcp.lte_packets` | packets | `cu-up-cell-1.txt`, `txPdcpPduLteRlc` | PDCP PDUs handed to the LTE RLC in the period. |
| `pdcp.nr_packets` | packets | `cu-up-cell-1.txt`, `DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)` | PDCP PDUs sent over NR in the period. ns-O-RAN computes it as tx_packets - lte_packets (lte-enb-net-device.cc:1205). |
| `pdcp.lte_share` | - | derived | lte_packets / (lte_packets + nr_packets): the split actually used in the period. None when no packet was sent. |
| `pdcp.delay_ms` | ms | `cu-up-cell-1.txt`, `DRB.PdcpSduDelayDl.UEID(pdcpLatency)` | Mean delay from the eNB's PDCP to the UE's, over the PDUs received in the period (ns-O-RAN writes units of 0.1 ms, lte-enb-net-device.cc:1213). None when none was received. |

### Per cell: `obs.cells[cell_id]`

| Field | Unit | Source | Meaning |
| --- | --- | --- | --- |
| `active_ues` | UEs | `cu-cp-cell-<id>.txt`, `numActiveUes` | UEs connected to the cell when the report is written. |
<!-- catalog:end -->

## Every column: `ue.raw`

The typed fields are the columns DeltaSim has checked. Every column of the
rows a report was built from is also in `ue.raw`, as a number, by source:

| Key | File |
| --- | --- |
| `"cu-cp.lte"` | `cu-cp-cell-1.txt` |
| `"cu-cp.nr"` | `cu-cp-cell-<NR>.txt` |
| `"cu-up.lte"` | `cu-up-cell-1.txt` |
| `"cu-up.nr"` | `cu-up-cell-<NR>.txt` |
| `"du.nr"` | `du-cell-<NR>.txt` |

```python
ue = obs.ues[3]
lte_kbit = ue.raw["cu-up.lte"]["txPdcpPduBytesLteRlc"]  # kbit, not bytes
```

- **No promise.** Values are in ns-O-RAN's own units, which the column name
  does not always tell: `txPdcpPduBytesLteRlc` is in kbit, not bytes
  (`lte-enb-net-device.cc:1183`). Check the unit, and whether the counter is
  reset each period, in the ns-O-RAN source before relying on a raw value.
- **Names** are spelled as in the file, without a space before `(`.
- **`None`** means the file wrote an empty value, `nan`, `inf`, `-inf` or
  text; a raw value never stops an episode. A missing key means that file
  had no row for this UE at `ue.t_ms`.
- The [KPM columns](kpm-columns.md) page lists all 125 columns of scenario A,
  the values each takes, and whether a field reads it. For a new scenario,
  `deltasim kpm-columns <seed directory>` prints the same list for its run.

A raw value that an agent of the dissertation needs should become a field
(below), so that its unit and meaning are checked once and documented.

## The edge: `obs.edge`

With an `edge:` section in the experiment ([configure the edge](../how-to/configure-the-edge.md)),
every observation carries a snapshot of the edge model (`EdgeView`,
`deltasim.types`), taken at the pause of ns-3 that delivered the step,
k × T + 5 ms. An agent that decides per task gets, with each task, the
newest observation with `edge` replaced by a snapshot at the task's arrival
([agents](agents.md#deciding-per-task)).

| Attribute | What it holds |
| --- | --- |
| `edge.t_ms` | Instant of the snapshot, in simulated ms: k × T + 5 ms, or the task's arrival. |
| `edge.nodes` | Every node, by name (`NodeView`): `ue-<imsi>` for each UE that has tasks, and each host of `edge.hosts`. |
| `edge.ue(imsi)`, `edge.hosts` | A UE's node; the hosts, by name. |
| `edge.finished` | The tasks finished since the previous step, up to `edge.t_ms`, in the order they finished (`TaskResult`). |

A node (`NodeView`):

| Field | Unit | Meaning |
| --- | --- | --- |
| `name`, `kind` | | `ue-<imsi>` or the host's name; `ue` or `host`. |
| `slots` | | Tasks it runs at once (c). |
| `busy_slots`, `queued` | | Slots running a task; tasks waiting for a slot. |
| `backlog_ms` | ms | How long a task arriving now would wait for a slot; 0 when one is free. Exact: a FIFO node knows when every task it holds ends. |
| `exec_ms` | ms | Execution time of each task class of the experiment on this node, by name, from its profile. |
| `soc` | 0 to 1 | State of charge of its battery; `None` without one. |
| `available` | | `False` once its battery is at its minimum: it refuses tasks. |

A finished task (`TaskResult`) is one whose result reached its UE, that
ended on its UE, or that was refused. It has `task_id`, `imsi`,
`task_class`, `target`, `status` (`ok` or `refused`), `t_ms` (when it
finished), `latency_ms`, the parts of the latency as in `tasks.csv`
(`decision_ms`, `upload_ms`, `queue_ms`, `exec_ms`, `download_ms`; `None` for a
part that did not happen) and `deadline_met` (`None` without a deadline). Its
energy is not in the snapshot: it is computed after the episode
([outputs](outputs.md#taskscsv--one-row-per-task)).

```python
def decide(self, obs):
    if obs.edge is not None:
        mec = obs.edge.nodes["mec"]
        late = [r for r in obs.edge.finished if r.deadline_met is False]
        ...
```

What the snapshot says is true when it is taken: the degradations of the
experiment add their delay to it (`obs.age_ms`, `obs-delay`), but noise,
quantization and loss apply to `obs.ues` only. Degrading the edge's fields is
a designed extension point, not implemented.

## Not typed, and why

DeltaSim reads the KPM files as ns-O-RAN writes them and changes nothing in
ns-O-RAN. These columns were checked in its source (commit pinned in
`ns3/upstream.lock`) and in scenario A runs, and left out of the typed fields
on purpose; they stay in `ue.raw`. Generated from `NOT_TYPED` in
`src/deltasim/observation.py`.

<!-- not-typed:start -->
| Columns | File | Why |
| --- | --- | --- |
| `dlPrbUsage`, `ulPrbUsage`, `TB.*`, `RRU.PrbUsedDl*`, `QosFlow.PdcpPduVolumeDL_Filter*`, `CARR.PDSCHMCSDist.*`, `L1M.RS-SINR.*` | `du-cell-<NR>.txt` | Always 0 in scenario A, so their units and meaning cannot be checked against data. They may count in other scenarios. |
| `DRB.UEThpDl.UEID` | `du-cell-<NR>.txt` | Not a per-period value: mean RLC PDU size divided by mean RLC delay, from statistics that are never reset, so it drifts slowly from the start of the episode whatever the network does (mmwave-enb-net-device.cc:811-821). |
| `DRB.UEThpDlPdcpBased.UEID` | `du-cell-<NR>.txt` | Read from a PDCP counter that the eNB resets at the same instant, so its value depends on which device reports first. |
| every column | `cu-up-cell-<NR>.txt` | Empty, and its rows have more values than its header has columns. In EN-DC the PDCP of the split bearer is at the eNB, whose file has these columns. |
| `DRB.PdcpSduDelayDl(cellAverageLatency)`, `m_pDCPBytesDL(cellDlTxVolume)` | `cu-up-cell-1.txt` | Cell-wide aggregates of per-UE columns: the mean of pdcpLatency and the sum of txBytes over the UEs (lte-enb-net-device.cc:1161, 1254). |
| `L3 neigh *` | `cu-cp-cell-<NR>.txt` | Measurements of neighbour NR cells. Scenario A has one gNB, so they are always empty or 0. |
| `L3 serving SINR 3gpp`, `sameCellSinr 3gpp encoded` | `cu-cp-cell-<id>.txt` | SINR encoded as a 3GPP report value, which saturates above 40 dB; the SINR in dB is next to it. |
<!-- not-typed:end -->

The other columns that are not typed are "raw only": no agent needed them
yet.

## Adding a field

1. Find the column on the [KPM columns](kpm-columns.md) page, or with
   `deltasim kpm-columns`, and check that it carries data in your runs.
2. Add the attribute, default `None`, to its type in `src/deltasim/types.py`
   (`NrMetrics`, `LteMetrics`, `PdcpMetrics` or `CellReport`).
3. Add one `FieldSpec` to the catalog in `src/deltasim/observation.py`:
   name, unit, report type, cell, column, conversion and meaning. Check the
   unit and when the counter is reset in the ns-O-RAN source, and cite the line.
   If the column was in `NOT_TYPED`, remove it from there.
4. Add a test with a real row, and update the generated tables: the output of
   `uv run python -c "from deltasim.observation import catalog_markdown; print(catalog_markdown())"`
   (and `not_typed_markdown`) between the markers above, and the "In DeltaSim"
   column of [KPM columns](kpm-columns.md).

`tests/unit/test_observation.py` and `tests/unit/test_kpm_columns.py` fail if
the catalog and the types disagree, or if these pages are out of date.
