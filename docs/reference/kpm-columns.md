# KPM columns

<!-- docs-test: skip: its one command is a template with placeholders -->

Every column of the KPM files ns-O-RAN writes in scenario A, the values it
takes, and what DeltaSim reads from it. Every column is in
[`ue.raw`](observation.md#every-column-ueraw) under the key shown with its
file; the [observation](observation.md) page explains the typed fields.

- **Values**: what the run below wrote. `always 0` or `empty` means the
  column never carried data in scenario A.
- **In DeltaSim**:
  - a field name: the typed field (or identifier) that reads the column;
  - `not typed`: left out on purpose, for the reason given here and in full
    in [Not typed, and why](observation.md#not-typed-and-why);
  - `raw only`: carries data, but no agent needed it yet. It can become a
    field ([Adding a field](observation.md#adding-a-field)).

Generated with `deltasim kpm-columns` from a run of
`configs/experiments/f0-noop.yaml` with seed 1 and 10 s (KPM hash
`b1c7e667…`, see [Performance](../explanation/performance.md)). To see the
same list for another scenario, run it on one of its seed directories:

```bash
deltasim kpm-columns runs/<experiment>/<run>/seed-0001
```

`tests/unit/test_kpm_columns.py` fails if the files' columns or the
"In DeltaSim" column here no longer match the code.

<!-- columns:start -->
125 columns in 5 files: 20 read by DeltaSim (identifiers and typed fields), 85 not typed on purpose, 20 raw only.

### `cu-cp-cell-1.txt`: `ue.raw["cu-cp.lte"]`

594 rows, t = 100 to 9900 ms.

| Column | Values | In DeltaSim |
| --- | --- | --- |
| `timestamp` | 100 to 9900 | `ue.t_ms` |
| `ueImsiComplete` | 1 to 6 | `ue.imsi` |
| `numActiveUes` | always 6 | `obs.cells[id].active_ues` |
| `RRC.ConnMean` | 5 to 6 | raw only |
| `DRB.EstabSucc.5QI.UEID(numDrb)` | always 1 | raw only |
| `DRB.RelActNbr.5QI.UEID(0)` | always 0 | raw only |
| `eNB id` | always 1 | raw only |
| `sameCellSinr` | always -inf | `ue.lte.sinr_db` |
| `sameCellSinr 3gpp encoded` | always 0 | not typed: 3GPP code of an SINR |

### `cu-cp-cell-2.txt`: `ue.raw["cu-cp.nr"]`

594 rows, t = 100 to 9900 ms.

| Column | Values | In DeltaSim |
| --- | --- | --- |
| `timestamp` | 100 to 9900 | `ue.t_ms` |
| `ueImsiComplete` | 1 to 6 | `ue.imsi` |
| `numActiveUes` | always 6 | `obs.cells[id].active_ues` |
| `RRC.ConnMean` | 3 to 6 | raw only |
| `DRB.EstabSucc.5QI.UEID(numDrb)` | always 0 | raw only |
| `DRB.RelActNbr.5QI.UEID(0)` | always 0 | raw only |
| `L3 serving Id(m_cellId)` | always 2 | raw only |
| `UE(imsi)` | 1 to 6 | raw only |
| `L3 serving SINR` | 4.72218 to 82.026 | `ue.nr.sinr_db` |
| `L3 serving SINR 3gpp` | 56 to 127 | not typed: 3GPP code of an SINR |
| `L3 neigh Id 1(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 1` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 1(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 2(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 2` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 2(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 3(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 3(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 4(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 4` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 4(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 5(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 5` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 5(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 6(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 6` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 6(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 7(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 7` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 7(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh Id 8(cellId)` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 8` | empty | not typed: neighbour cell; scenario A has one gNB |
| `L3 neigh SINR 3gpp 8(convertedSinr)` | empty | not typed: neighbour cell; scenario A has one gNB |

### `cu-up-cell-1.txt`: `ue.raw["cu-up.lte"]`

594 rows, t = 100 to 9900 ms.

| Column | Values | In DeltaSim |
| --- | --- | --- |
| `timestamp` | 100 to 9900 | `ue.t_ms` |
| `ueImsiComplete` | 1 to 6 | `ue.imsi` |
| `DRB.PdcpSduDelayDl(cellAverageLatency)` | 0 to 65.1882 | not typed: cell-wide aggregate of per-UE columns |
| `m_pDCPBytesUL(0)` | always 0 | raw only |
| `m_pDCPBytesDL(cellDlTxVolume)` | 0 to 6288 | not typed: cell-wide aggregate of per-UE columns |
| `DRB.PdcpSduVolumeDl_Filter.UEID(txBytes)` | 0 to 1048 | raw only |
| `Tot.PdcpSduNbrDl.UEID(txDlPackets)` | 0 to 100 | `ue.pdcp.tx_packets` |
| `DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)` | 0 to 10480 | `ue.pdcp.tx_mbps` |
| `DRB.PdcpSduDelayDl.UEID(pdcpLatency)` | 0 to 125.832 | `ue.pdcp.delay_ms` |
| `txPdcpPduLteRlc` | 0 to 64 | `ue.pdcp.lte_packets` |
| `txPdcpPduBytesLteRlc` | 0 to 671 | raw only |
| `QosFlow.PdcpPduVolumeDL_Filter.UEID(txPdcpPduBytesNrRlc)` | 0 to 660 | raw only |
| `DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)` | 0 to 63 | `ue.pdcp.nr_packets` |

### `cu-up-cell-2.txt`: `ue.raw["cu-up.nr"]`

594 rows, t = 100 to 9900 ms. 594 rows have more values than the header has columns; the extra values are ignored.

| Column | Values | In DeltaSim |
| --- | --- | --- |
| `timestamp` | 100 to 9900 | `ue.t_ms` |
| `ueImsiComplete` | 1 to 6 | `ue.imsi` |
| `DRB.PdcpSduDelayDl(cellAverageLatency)` | empty | not typed: empty in EN-DC |
| `m_pDCPBytesUL(0)` | empty | not typed: empty in EN-DC |
| `m_pDCPBytesDL(cellDlTxVolume)` | empty | not typed: empty in EN-DC |
| `DRB.PdcpSduVolumeDl_Filter.UEID(txBytes)` | empty | not typed: empty in EN-DC |
| `Tot.PdcpSduNbrDl.UEID(txDlPackets)` | empty | not typed: empty in EN-DC |
| `DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)` | empty | not typed: empty in EN-DC |
| `DRB.PdcpSduDelayDl.UEID(pdcpLatency)` | empty | not typed: empty in EN-DC |
| `txPdcpPduLteRlc` | empty | not typed: empty in EN-DC |
| `txPdcpPduBytesLteRlc` | empty | not typed: empty in EN-DC |
| `QosFlow.PdcpPduVolumeDL_Filter.UEID(txPdcpPduBytesNrRlc)` | empty | not typed: empty in EN-DC |
| `DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)` | empty | not typed: empty in EN-DC |

### `du-cell-2.txt`: `ue.raw["du.nr"]`

594 rows, t = 100 to 9900 ms.

| Column | Values | In DeltaSim |
| --- | --- | --- |
| `timestamp` | 100 to 9900 | `ue.t_ms` |
| `ueImsiComplete` | 1 to 6 | `ue.imsi` |
| `plmId` | always 111 | raw only |
| `nrCellId` | always 2 | raw only |
| `dlAvailablePrbs` | always 139 | raw only |
| `ulAvailablePrbs` | always 139 | raw only |
| `qci` | always 1 | raw only |
| `dlPrbUsage` | always 0 | not typed: always 0 in scenario A |
| `ulPrbUsage` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDl.1` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.Qpsk` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.16Qam` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.64Qam` | always 0 | not typed: always 0 in scenario A |
| `RRU.PrbUsedDl` | always 0 | not typed: always 0 in scenario A |
| `TB.ErrTotalNbrDl.1` | always 0 | not typed: always 0 in scenario A |
| `QosFlow.PdcpPduVolumeDL_Filter` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin1` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin2` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin3` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin4` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin5` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin6` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin34` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin46` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin58` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin70` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin82` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin94` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin127` | always 0 | not typed: always 0 in scenario A |
| `DRB.BufferSize.Qos` | 0 to 18535 | raw only |
| `DRB.MeanActiveUeDl` | always 6 | raw only |
| `TB.TotNbrDl.1.UEID` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.UEID` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.Qpsk.UEID` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.16Qam.UEID` | always 0 | not typed: always 0 in scenario A |
| `TB.TotNbrDlInitial.64Qam.UEID` | always 0 | not typed: always 0 in scenario A |
| `TB.ErrTotalNbrDl.1.UEID` | always 0 | not typed: always 0 in scenario A |
| `QosFlow.PdcpPduVolumeDL_Filter.UEID` | always 0 | not typed: always 0 in scenario A |
| `RRU.PrbUsedDl.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin1.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin2.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin3.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin4.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin5.UEID` | always 0 | not typed: always 0 in scenario A |
| `CARR.PDSCHMCSDist.Bin6.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin34.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin46.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin58.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin70.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin82.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin94.UEID` | always 0 | not typed: always 0 in scenario A |
| `L1M.RS-SINR.Bin127.UEID` | always 0 | not typed: always 0 in scenario A |
| `DRB.BufferSize.Qos.UEID` | 0 to 9645 | `ue.nr.buffer_bytes` |
| `DRB.UEThpDl.UEID` | 0 to 6883.59 | not typed: cumulative, not per period |
| `DRB.UEThpDlPdcpBased.UEID` | 0 to 11310 | not typed: depends on report order |
<!-- columns:end -->
