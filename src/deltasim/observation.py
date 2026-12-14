# SPDX-License-Identifier: GPL-2.0-or-later
"""The typed observation: what agents read instead of raw KPM rows.

ns-O-RAN writes its KPM files for an E2 termination, not for agents: 3GPP
counter names (one of them spelled two ways), every value as text, units of
its own (kbit/s, 0.1 ms), zero-padded IMSIs, placeholders such as ``-inf`` for
values it does not compute, and one file per cell and report type. This module
turns them, once, into the :class:`~deltasim.types.UeReport` and
:class:`~deltasim.types.CellReport` of every observation, with plain units and
``None`` for "not reported".

The catalog (:data:`UE_FIELDS`, :data:`CELL_FIELDS`) is the only place where a
field is tied to its file and column. It also writes the tables of
docs/reference/observation.md (:func:`catalog_markdown`), and the degradations
and the log of F1 will read units from it. Facts about ns-O-RAN quoted below
refer to the commit pinned in ns3/upstream.lock.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import Any

from deltasim.types import (
    CellReport,
    KpmRow,
    LteMetrics,
    NrMetrics,
    Observation,
    PdcpMetrics,
    Rat,
    UeReport,
)

LTE_CELL = 1
"""Cell id of the LTE eNB. Scenarios install the eNB before the gNBs, and ns-3
numbers cells in that order, so the eNB is cell 1 and every other cell is NR."""

FILE_PATTERN = re.compile(r"^(du|cu-up|cu-cp)-cell-(\d+)\.txt$")
IMSI = "ueImsiComplete"
TIMESTAMP = "timestamp"

Parser = Callable[[str], float | int | None]


class ObservationError(ValueError):
    """The KPM files do not hold what the observation needs."""


def normalize(column: str) -> str:
    """One spelling per column: no space before ``(``.

    ns-O-RAN names the NR packet count ``DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)``
    in the eNB's file and ``DRB.PdcpPduNbrDl.Qos.UEID (txPdcpPduNrRlc)`` in the gNB's.
    """
    return re.sub(r"\s+\(", "(", column.strip())


def number(raw: str) -> float | None:
    """A finite number, or None for '', 'nan', 'inf' and '-inf'."""
    if raw.strip() == "":
        return None
    value = float(raw)
    return value if math.isfinite(value) else None


def count(raw: str) -> int | None:
    value = number(raw)
    return None if value is None else round(value)


def divided_by(divisor: float, *, zero_is_none: bool = False) -> Parser:
    """A number in other units; with ``zero_is_none``, 0 means "nothing measured"."""

    def parse(raw: str) -> float | None:
        value = number(raw)
        if value is None or (zero_is_none and value == 0):
            return None
        return value / divisor

    return parse


@dataclass(frozen=True)
class FieldSpec:
    """One field of the observation and where it comes from.

    Attributes:
        name: ``group.attribute`` for UE fields (``nr.sinr_db``), the
            attribute for cell fields (``active_ues``).
        unit: unit after conversion; empty for ratios.
        kind: report type of the source file (``du``, ``cu-up``, ``cu-cp``);
            None for a field derived from others.
        rat: cell whose file holds it; None for any cell.
        column: source column, as :func:`normalize` writes it.
        parse: text to value, units converted.
        description: what it means, for the reference page.
    """

    name: str
    unit: str
    kind: str | None
    rat: Rat | None
    column: str | None
    parse: Parser | None
    description: str

    @property
    def source(self) -> str:
        if self.column is None:
            return "derived"
        cell = {"lte": "1", "nr": "<NR>", None: "<id>"}[self.rat]
        return f"`{self.kind}-cell-{cell}.txt`, `{self.column}`"


UE_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "nr.sinr_db", "dB", "cu-cp", "nr", "L3 serving SINR", number,
        "SINR of the UE on its NR cell, from the gNB's layer-3 (RRC) measurement: "
        "10·log10 of the linear value (mmwave-enb-net-device.cc:972). Not clipped; "
        "the 3GPP-encoded column next to it saturates above 40 dB.",
    ),
    FieldSpec(
        "nr.buffer_bytes", "bytes", "du", "nr", "DRB.BufferSize.Qos.UEID", count,
        "Bytes waiting in the UE's NR RLC transmit buffers at the gNB when the report "
        "is written.",
    ),
    FieldSpec(
        "lte.sinr_db", "dB", "cu-cp", "lte", "sameCellSinr", number,
        "SINR of the UE on the LTE cell. The eNB of this ns-O-RAN build never receives "
        "a measurement and writes 10·log10(0) = -inf (lte-enb-net-device.cc:1403), so "
        "it is always None in scenario A.",
    ),
    FieldSpec(
        "pdcp.tx_packets", "packets", "cu-up", "lte", "Tot.PdcpSduNbrDl.UEID(txDlPackets)",
        count,
        "Downlink PDCP SDUs the eNB sent to the UE in the period, over both RATs.",
    ),
    FieldSpec(
        "pdcp.tx_mbps", "Mb/s", "cu-up", "lte", "DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)",
        divided_by(1000),
        "Bit rate of those SDUs over the period: what the eNB sent, not what arrived "
        "(ns-O-RAN writes kbit/s).",
    ),
    FieldSpec(
        "pdcp.lte_packets", "packets", "cu-up", "lte", "txPdcpPduLteRlc", count,
        "PDCP PDUs handed to the LTE RLC in the period.",
    ),
    FieldSpec(
        "pdcp.nr_packets", "packets", "cu-up", "lte",
        "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)", count,
        "PDCP PDUs sent over NR in the period. ns-O-RAN computes it as "
        "tx_packets - lte_packets (lte-enb-net-device.cc:1205).",
    ),
    FieldSpec(
        "pdcp.lte_share", "", None, None, None, None,
        "lte_packets / (lte_packets + nr_packets): the split actually used in the "
        "period. None when no packet was sent.",
    ),
    FieldSpec(
        "pdcp.delay_ms", "ms", "cu-up", "lte", "DRB.PdcpSduDelayDl.UEID(pdcpLatency)",
        divided_by(10, zero_is_none=True),
        "Mean delay from the eNB's PDCP to the UE's, over the PDUs received in the "
        "period (ns-O-RAN writes units of 0.1 ms, lte-enb-net-device.cc:1213). None when "
        "none was received.",
    ),
)  # fmt: skip

CELL_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "active_ues", "UEs", "cu-cp", None, "numActiveUes", count,
        "UEs connected to the cell when the report is written.",
    ),
)  # fmt: skip


@dataclass
class _Latest:
    """Rows of one UE's newest report, by (kind, rat): (file, cell, row)."""

    t_ms: int
    rows: dict[tuple[str, Rat], tuple[str, int, dict[str, str]]] = field(default_factory=dict)


class ObservationBuilder:
    """Turns the raw KPM rows of each step into ``Observation.ues`` and ``.cells``.

    One builder per episode. It keeps the newest report of every UE and cell, so
    a UE that is not reported at some step keeps its previous report (with its
    older ``t_ms``). A UE report is built only from rows with the same
    timestamp; rows older than the newest are ignored.
    """

    def __init__(self, lte_cell: int = LTE_CELL) -> None:
        self.lte_cell = lte_cell
        self._latest: dict[int, _Latest] = {}
        self._ues: dict[int, UeReport] = {}
        self._cells: dict[int, CellReport] = {}

    def build(self, obs: Observation) -> Observation:
        """The same observation with ``ues`` and ``cells`` filled from its rows."""
        self.update(obs.kpm)
        return replace(obs, ues=dict(self._ues), cells=dict(self._cells))

    def update(self, kpm: Mapping[str, Sequence[KpmRow]]) -> None:
        touched: set[int] = set()
        for file_name, rows in kpm.items():
            match = FILE_PATTERN.match(file_name)
            if match is None:
                continue
            kind, cell = match.group(1), int(match.group(2))
            rat: Rat = "lte" if cell == self.lte_cell else "nr"
            for raw in rows:
                row = {normalize(k): v for k, v in raw.items() if k is not None}
                imsi, t_ms = _identify(file_name, row)
                if kind == "cu-cp":
                    self._update_cell(file_name, cell, rat, t_ms, row)
                if self._add(imsi, t_ms, (kind, rat), (file_name, cell, row)):
                    touched.add(imsi)
        for imsi in touched:
            self._ues[imsi] = self._report(imsi, self._latest[imsi])

    def _add(
        self, imsi: int, t_ms: int, key: tuple[str, Rat], value: tuple[str, int, dict[str, str]]
    ) -> bool:
        latest = self._latest.get(imsi)
        if latest is None or t_ms > latest.t_ms:
            self._latest[imsi] = _Latest(t_ms, {key: value})
            return True
        if t_ms < latest.t_ms:
            return False
        if key in latest.rows and latest.rows[key][1] != value[1]:
            raise ObservationError(
                f"UE {imsi} is reported by {latest.rows[key][0]} and {value[0]} at "
                f"t={t_ms} ms; the observation supports one gNB per UE"
            )
        latest.rows[key] = value
        return True

    def _report(self, imsi: int, latest: _Latest) -> UeReport:
        groups: dict[str, dict[str, Any]] = {"nr": {}, "lte": {}, "pdcp": {}}
        for spec in UE_FIELDS:
            if spec.column is None or spec.kind is None or spec.rat is None:
                continue  # derived
            found = latest.rows.get((spec.kind, spec.rat))
            if found is not None:
                group, attribute = spec.name.split(".")
                groups[group][attribute] = _value(spec, *found)
        return UeReport(
            imsi=imsi,
            t_ms=latest.t_ms,
            nr=NrMetrics(**groups["nr"]),
            lte=LteMetrics(**groups["lte"]),
            pdcp=PdcpMetrics(**groups["pdcp"]),
        )

    def _update_cell(
        self, file_name: str, cell: int, rat: Rat, t_ms: int, row: dict[str, str]
    ) -> None:
        current = self._cells.get(cell)
        if current is not None and t_ms <= current.t_ms:
            return
        values = {spec.name: _value(spec, file_name, cell, row) for spec in CELL_FIELDS}
        self._cells[cell] = CellReport(cell_id=cell, rat=rat, t_ms=t_ms, **values)


def _identify(file_name: str, row: Mapping[str, str]) -> tuple[int, int]:
    try:
        return int(row[IMSI]), int(row[TIMESTAMP])
    except (KeyError, ValueError):
        raise ObservationError(
            f"{file_name}: a row without a valid {TIMESTAMP} and {IMSI}: {dict(row)}"
        ) from None


def _value(spec: FieldSpec, file_name: str, cell: int, row: Mapping[str, str]) -> Any:
    assert spec.column is not None and spec.parse is not None
    if spec.column not in row:
        raise ObservationError(
            f"{file_name} has no column '{spec.column}', which DeltaSim reads for "
            f"{spec.name}; was ns-O-RAN updated? Columns found: {', '.join(row)}"
        )
    try:
        return spec.parse(row[spec.column])
    except ValueError:
        raise ObservationError(
            f"{file_name}, column '{spec.column}': {row[spec.column]!r} is not a number"
        ) from None


def catalog_fields() -> set[str]:
    """Names of the fields the types define (the catalog must describe exactly these)."""
    names = {"pdcp.lte_share"}  # a property of PdcpMetrics
    for group, cls in (("nr", NrMetrics), ("lte", LteMetrics), ("pdcp", PdcpMetrics)):
        names |= {f"{group}.{f.name}" for f in fields(cls)}
    return names


def catalog_markdown() -> str:
    """The two tables of docs/reference/observation.md."""
    lines = []
    for title, specs in (
        ("Per UE: `obs.ues[imsi]`", UE_FIELDS),
        ("Per cell: `obs.cells[cell_id]`", CELL_FIELDS),
    ):
        lines += [
            f"### {title}",
            "",
            "| Field | Unit | Source | Meaning |",
            "| --- | --- | --- | --- |",
        ]
        lines += [f"| `{s.name}` | {s.unit or '-'} | {s.source} | {s.description} |" for s in specs]
        lines.append("")
    return "\n".join(lines)
