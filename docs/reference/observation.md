# Observation (what agents read)

Every control step, `decide(obs)` receives an `Observation`
(`deltasim.types`). Source of truth: `src/deltasim/observation.py`; the
tables below are generated from it.

| Attribute | What it holds |
| --- | --- |
| `obs.t_ms` | Simulated time of the step, k × T. |
| `obs.ues` | The newest report of every UE seen so far, by IMSI (`UeReport`). |
| `obs.cells` | The newest report of every cell, by cell id (`CellReport`); 1 is the LTE eNB. |
| `obs.kpm` | The raw KPM rows that arrived since the previous step, by file name, all values as text. |
| `obs.age_ms` | Age of the information (d_obs); 0 until the degradations of F1. |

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

## Left out, and why

DeltaSim reads the KPM files as ns-O-RAN writes them and changes nothing in
ns-O-RAN. These columns were checked in its source (commit pinned in
`ns3/upstream.lock`) and in scenario A runs, and left out of `obs.ues`;
they stay in `obs.kpm`:

| Columns | Why |
| --- | --- |
| NR MAC counters of the DU: `TB.*`, `RRU.PrbUsedDl*`, `dlPrbUsage`, `CARR.PDSCHMCSDist.*`, `L1M.RS-SINR.*` | Always 0 in scenario A. |
| `DRB.UEThpDl.UEID` (DU) | Not a per-period value: mean RLC PDU size divided by mean RLC delay, from statistics that are never reset, so it drifts slowly from the start of the episode whatever the network does (`mmwave-enb-net-device.cc:811-821`). |
| `DRB.UEThpDlPdcpBased.UEID` (DU) | Read from a PDCP counter that the eNB resets at the same instant, so its value depends on which device reports first. |
| `cu-up-cell-<NR>.txt` | Empty. In EN-DC the PDCP of the split bearer is at the eNB, whose file (`cu-up-cell-1.txt`) has these fields. |
| `cellAverageLatency`, `cellDlTxVolume`, the 3GPP-encoded SINRs | Cell-wide copies of per-UE values, and SINR codes that saturate at 40 dB. |

## Adding a field

1. Add the attribute, default `None`, to its type in `src/deltasim/types.py`
   (`NrMetrics`, `LteMetrics`, `PdcpMetrics` or `CellReport`).
2. Add one `FieldSpec` to the catalog in `src/deltasim/observation.py`:
   name, unit, report type, cell, column, conversion and meaning. Check the
   unit and when the counter is reset in the ns-O-RAN source, and cite the line.
3. Add a test with a real row, and replace the tables above with the output of
   `uv run python -c "from deltasim.observation import catalog_markdown; print(catalog_markdown())"`.

`tests/unit/test_observation.py` fails if the catalog and the types disagree,
or if this page is out of date.
