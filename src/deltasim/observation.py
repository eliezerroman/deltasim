# SPDX-License-Identifier: GPL-2.0-or-later
"""The typed observation: what agents read instead of raw KPM rows.

ns-O-RAN writes its KPM files for an E2 termination, not for agents: 3GPP
counter names (one of them spelled two ways), every value as text, units of
its own (kbit/s, 0.1 ms), zero-padded IMSIs, placeholders such as ``-inf`` for
values it does not compute, and one file per cell and report type. This module
turns them, once, into the :class:`~deltasim.types.UeReport` and
:class:`~deltasim.types.CellReport` of every observation, with plain units and
``None`` for "not reported". Every column also stays available, as a number
but unchecked, in ``UeReport.raw``.

The catalog (:data:`UE_FIELDS`, :data:`CELL_FIELDS`) is the only place where a
field is tied to its file and column, and :data:`NOT_TYPED` says which columns
were left out of it on purpose, and why. Both write tables of
docs/reference/observation.md (:func:`catalog_markdown`,
:func:`not_typed_markdown`), and the degradations and the observation log
(observations.csv) read units and bounds from the catalog. Facts about
ns-O-RAN quoted below refer to the commit pinned in ns3/upstream.lock.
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


def raw_number(raw: str) -> float | None:
    """A value of ``UeReport.raw``: like :func:`number`, and None for text too."""
    try:
        return number(raw)
    except ValueError:
        return None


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


def source_key(kind: str, rat: Rat) -> str:
    """Key of ``UeReport.raw`` for a file: ``"cu-up.lte"`` for ``cu-up-cell-1.txt``."""
    return f"{kind}.{rat}"


def file_pattern(kind: str, rat: Rat | None) -> str:
    """How the reference pages name a file: ``du-cell-<NR>.txt``."""
    cell = {"lte": str(LTE_CELL), "nr": "<NR>", None: "<id>"}[rat]
    return f"{kind}-cell-{cell}.txt"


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
        minimum: the smallest value the field can take (0 for counts, sizes,
            rates and delays); None if unbounded. Degradations that change a
            value keep it at or above this.
    """

    name: str
    unit: str
    kind: str | None
    rat: Rat | None
    column: str | None
    parse: Parser | None
    description: str
    minimum: float | None = None

    @property
    def integer(self) -> bool:
        """Whether the field holds whole numbers (counts)."""
        return self.parse is count

    @property
    def source(self) -> str:
        if self.column is None or self.kind is None:
            return "derived"
        return f"`{file_pattern(self.kind, self.rat)}`, `{self.column}`"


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
        "is written.", minimum=0,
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
        "Downlink PDCP SDUs the eNB sent to the UE in the period, over both RATs.", minimum=0,
    ),
    FieldSpec(
        "pdcp.tx_mbps", "Mb/s", "cu-up", "lte", "DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)",
        divided_by(1000),
        "Bit rate of those SDUs over the period: what the eNB sent, not what arrived "
        "(ns-O-RAN writes kbit/s).", minimum=0,
    ),
    FieldSpec(
        "pdcp.lte_packets", "packets", "cu-up", "lte", "txPdcpPduLteRlc", count,
        "PDCP PDUs handed to the LTE RLC in the period.", minimum=0,
    ),
    FieldSpec(
        "pdcp.nr_packets", "packets", "cu-up", "lte",
        "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)", count,
        "PDCP PDUs sent over NR in the period. ns-O-RAN computes it as "
        "tx_packets - lte_packets (lte-enb-net-device.cc:1205).", minimum=0,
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
        "none was received.", minimum=0,
    ),
)  # fmt: skip

CELL_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        "active_ues", "UEs", "cu-cp", None, "numActiveUes", count,
        "UEs connected to the cell when the report is written.",
    ),
)  # fmt: skip


@dataclass(frozen=True)
class Untyped:
    """Columns left out of the catalog on purpose. They stay in ``UeReport.raw``.

    Attributes:
        columns: how the reference page lists them.
        kind: report type of the file.
        rat: cell whose file holds them; None for any cell.
        pattern: regular expression matching the whole column name, as
            :func:`normalize` writes it.
        short: the reason in a few words, for docs/reference/kpm-columns.md.
        reason: the reason, for docs/reference/observation.md.
    """

    columns: str
    kind: str
    rat: Rat | None
    pattern: str
    short: str
    reason: str

    def matches(self, kind: str, rat: Rat, column: str) -> bool:
        return (
            kind == self.kind
            and self.rat in (None, rat)
            and re.fullmatch(self.pattern, column) is not None
        )


ALWAYS_ZERO = Untyped(
    "`dlPrbUsage`, `ulPrbUsage`, `TB.*`, `RRU.PrbUsedDl*`, "
    "`QosFlow.PdcpPduVolumeDL_Filter*`, `CARR.PDSCHMCSDist.*`, `L1M.RS-SINR.*`",
    "du", "nr",
    r"(dl|ul)PrbUsage|TB\..+|RRU\.PrbUsedDl.*|QosFlow\.PdcpPduVolumeDL_Filter.*"
    r"|CARR\.PDSCHMCSDist\..+|L1M\.RS-SINR\..+",
    "always 0 in scenario A",
    "Always 0 in scenario A, so their units and meaning cannot be checked against "
    "data. They may count in other scenarios.",
)  # fmt: skip

NOT_TYPED: tuple[Untyped, ...] = (
    ALWAYS_ZERO,
    Untyped(
        "`DRB.UEThpDl.UEID`", "du", "nr", r"DRB\.UEThpDl\.UEID",
        "cumulative, not per period",
        "Not a per-period value: mean RLC PDU size divided by mean RLC delay, from "
        "statistics that are never reset, so it drifts slowly from the start of the "
        "episode whatever the network does (mmwave-enb-net-device.cc:811-821).",
    ),
    Untyped(
        "`DRB.UEThpDlPdcpBased.UEID`", "du", "nr", r"DRB\.UEThpDlPdcpBased\.UEID",
        "depends on report order",
        "Read from a PDCP counter that the eNB resets at the same instant, so its "
        "value depends on which device reports first.",
    ),
    Untyped(
        "every column", "cu-up", "nr", r".*",
        "empty in EN-DC",
        "Empty, and its rows have more values than its header has columns. In EN-DC "
        "the PDCP of the split bearer is at the eNB, whose file has these columns.",
    ),
    Untyped(
        "`DRB.PdcpSduDelayDl(cellAverageLatency)`, `m_pDCPBytesDL(cellDlTxVolume)`",
        "cu-up", "lte",
        r"DRB\.PdcpSduDelayDl\(cellAverageLatency\)|m_pDCPBytesDL\(cellDlTxVolume\)",
        "cell-wide aggregate of per-UE columns",
        "Cell-wide aggregates of per-UE columns: the mean of pdcpLatency and the sum of "
        "txBytes over the UEs (lte-enb-net-device.cc:1161, 1254).",
    ),
    Untyped(
        "`L3 neigh *`", "cu-cp", "nr", r"L3 neigh .*",
        "neighbour cell; scenario A has one gNB",
        "Measurements of neighbour NR cells. Scenario A has one gNB, so they are always "
        "empty or 0.",
    ),
    Untyped(
        "`L3 serving SINR 3gpp`, `sameCellSinr 3gpp encoded`", "cu-cp", None, r".*3gpp.*",
        "3GPP code of an SINR",
        "SINR encoded as a 3GPP report value, which saturates above 40 dB; the SINR in "
        "dB is next to it.",
    ),
)  # fmt: skip


def column_use(kind: str, rat: Rat, column: str) -> str:
    """What DeltaSim reads from a KPM column, for docs/reference/kpm-columns.md.

    The typed field that reads it, ``not typed: <why>`` for a column left out on
    purpose, or ``raw only`` for one no field needs yet.
    """
    if column == TIMESTAMP:
        return "`ue.t_ms`"
    if column == IMSI:
        return "`ue.imsi`"
    for spec in UE_FIELDS:
        if (spec.kind, spec.rat, spec.column) == (kind, rat, column):
            return f"`ue.{spec.name}`"
    for spec in CELL_FIELDS:
        if spec.kind == kind and spec.rat in (None, rat) and spec.column == column:
            return f"`obs.cells[id].{spec.name}`"
    for untyped in NOT_TYPED:
        if untyped.matches(kind, rat, column):
            return f"not typed: {untyped.short}"
    return "raw only"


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
        raw = {
            source_key(kind, rat): {column: raw_number(text) for column, text in row.items()}
            for (kind, rat), (_, _, row) in sorted(latest.rows.items())
        }
        return UeReport(
            imsi=imsi,
            t_ms=latest.t_ms,
            nr=NrMetrics(**groups["nr"]),
            lte=LteMetrics(**groups["lte"]),
            pdcp=PdcpMetrics(**groups["pdcp"]),
            raw=raw,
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


def measured_ue_fields() -> tuple[str, ...]:
    """Names of the UE fields read from a KPM column, in catalog order.

    These are the values a degradation can change; derived fields
    (``pdcp.lte_share``) follow from them.
    """
    return tuple(s.name for s in UE_FIELDS if s.column is not None)


def ue_field(name: str) -> FieldSpec:
    """The catalog entry of a UE field (``"nr.sinr_db"``); KeyError if there is none."""
    for spec in UE_FIELDS:
        if spec.name == name:
            return spec
    raise KeyError(name)


def ue_value(report: UeReport, name: str) -> float | int | None:
    """The value of a UE field by name: ``ue_value(ue, "nr.sinr_db")``."""
    group, attribute = name.split(".")
    return getattr(getattr(report, group), attribute)  # type: ignore[no-any-return]


def with_ue_value(report: UeReport, name: str, value: float | int | None) -> UeReport:
    """A copy of ``report`` with one field changed (reports are immutable)."""
    group, attribute = name.split(".")
    return replace(report, **{group: replace(getattr(report, group), **{attribute: value})})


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


def not_typed_markdown() -> str:
    """The table of columns left out of the catalog, for docs/reference/observation.md."""
    lines = ["| Columns | File | Why |", "| --- | --- | --- |"]
    lines += [f"| {u.columns} | `{file_pattern(u.kind, u.rat)}` | {u.reason} |" for u in NOT_TYPED]
    return "\n".join(lines) + "\n"
