# SPDX-License-Identifier: GPL-2.0-or-later
"""The typed observation (obs.ues, obs.cells) built from KPM rows.

Fixture obs-a: the first three periods (t = 100, 200, 300 ms) of every KPM file
of a real scenario A run (seed 1, noop agent), copied byte for byte. It keeps
ns-O-RAN's quirks: zero-padded IMSIs, '-inf' for the LTE SINR, an empty
cu-up-cell-2.txt with more values than columns, and one column spelled with a
space in the gNB's file.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim.backends.base import BackendInfo
from deltasim.env import EdgeAgenticEnv
from deltasim.observation import (
    CELL_FIELDS,
    UE_FIELDS,
    ObservationBuilder,
    ObservationError,
    catalog_fields,
    catalog_markdown,
    normalize,
)
from deltasim.types import Action, CellReport, Observation, PdcpMetrics, StepResult
from tests.conftest import FIXTURES, REPO

OBS_A = FIXTURES / "kpm" / "obs-a"


def rows_by_time() -> dict[int, dict[str, list[dict[str, str]]]]:
    """The fixture as a backend delivers it: per step, the new rows of every file."""
    steps: dict[int, dict[str, list[dict[str, str]]]] = defaultdict(lambda: defaultdict(list))
    for path in sorted(OBS_A.glob("*.txt")):
        with path.open() as fh:
            for row in csv.DictReader(fh):
                steps[int(row["timestamp"])][path.name].append(row)
    return steps


def raw(file: str, t: int, imsi: int, column: str) -> str:
    with (OBS_A / file).open() as fh:
        for row in csv.DictReader(fh):
            if int(row["timestamp"]) == t and int(row["ueImsiComplete"]) == imsi:
                return row[column]
    raise LookupError((file, t, imsi, column))


def build(*times: int) -> Observation:
    builder, steps = ObservationBuilder(), rows_by_time()
    obs = Observation(t_ms=0, kpm={})
    for t in times:
        obs = builder.build(Observation(t_ms=t, kpm=steps[t]))
    return obs


def test_every_ue_and_cell_has_a_report() -> None:
    obs = build(100, 200, 300)
    assert sorted(obs.ues) == [1, 2, 3, 4, 5, 6]
    assert all(ue.t_ms == 300 for ue in obs.ues.values())
    assert obs.cells == {
        1: CellReport(cell_id=1, rat="lte", t_ms=300, active_ues=6),
        2: CellReport(cell_id=2, rat="nr", t_ms=300, active_ues=6),
    }


def test_values_have_plain_types_and_units() -> None:
    ue = build(100, 200, 300).ues[3]
    pdcp = "cu-up-cell-1.txt"
    assert ue.nr.sinr_db == float(raw("cu-cp-cell-2.txt", 300, 3, "L3 serving SINR"))
    assert ue.nr.buffer_bytes == int(raw("du-cell-2.txt", 300, 3, "DRB.BufferSize.Qos.UEID"))
    assert ue.lte.sinr_db is None  # '-inf': the eNB has no measurement
    assert ue.pdcp.tx_packets == int(raw(pdcp, 300, 3, "Tot.PdcpSduNbrDl.UEID(txDlPackets)"))
    kbps = float(raw(pdcp, 300, 3, "DRB.PdcpSduBitRateDl.UEID(pdcpThroughput)"))
    assert ue.pdcp.tx_mbps == kbps / 1000
    tenths = float(raw(pdcp, 300, 3, "DRB.PdcpSduDelayDl.UEID(pdcpLatency)"))
    assert ue.pdcp.delay_ms == tenths / 10
    lte, nr = ue.pdcp.lte_packets, ue.pdcp.nr_packets
    assert lte is not None and nr is not None
    assert lte + nr == ue.pdcp.tx_packets
    assert ue.pdcp.lte_share == lte / (lte + nr)
    assert isinstance(ue.imsi, int) and isinstance(ue.pdcp.tx_packets, int)


def test_nothing_measured_is_none_not_zero() -> None:
    # In the first period no packet has been sent yet.
    pdcp = build(100).ues[1].pdcp
    assert pdcp.tx_packets == 0
    assert pdcp.delay_ms is None and pdcp.lte_share is None


def test_lte_share() -> None:
    assert PdcpMetrics(lte_packets=30, nr_packets=70).lte_share == 0.3
    assert PdcpMetrics(lte_packets=0, nr_packets=0).lte_share is None
    assert PdcpMetrics().lte_share is None


def test_a_ue_without_a_new_report_keeps_its_last_one() -> None:
    builder, steps = ObservationBuilder(), rows_by_time()
    builder.build(Observation(t_ms=100, kpm=steps[100]))
    only_ue_1 = {
        name: [r for r in rows if int(r["ueImsiComplete"]) == 1]
        for name, rows in steps[200].items()
    }
    obs = builder.build(Observation(t_ms=200, kpm=only_ue_1))
    assert obs.ues[1].t_ms == 200
    assert obs.ues[2].t_ms == 100


def test_a_report_never_mixes_two_instants() -> None:
    builder, steps = ObservationBuilder(), rows_by_time()
    builder.build(Observation(t_ms=100, kpm=steps[100]))
    # Only the eNB's PDCP file has rows for t = 200 so far.
    obs = builder.build(
        Observation(t_ms=200, kpm={"cu-up-cell-1.txt": steps[200]["cu-up-cell-1.txt"]})
    )
    assert obs.ues[1].t_ms == 200 and obs.ues[1].pdcp.tx_packets is not None
    assert obs.ues[1].nr.sinr_db is None  # not the value of t = 100
    # The other files' rows for t = 200 complete the same report; older rows change nothing.
    rest = {k: v + steps[100][k] for k, v in steps[200].items() if k != "cu-up-cell-1.txt"}
    obs = builder.build(Observation(t_ms=200, kpm=rest))
    assert obs.ues[1].t_ms == 200
    assert obs.ues[1].nr.sinr_db == float(raw("cu-cp-cell-2.txt", 200, 1, "L3 serving SINR"))


def test_column_spellings_are_normalized() -> None:
    assert normalize("DRB.PdcpPduNbrDl.Qos.UEID (txPdcpPduNrRlc)") == (
        "DRB.PdcpPduNbrDl.Qos.UEID(txPdcpPduNrRlc)"
    )
    assert normalize(" L3 serving SINR ") == "L3 serving SINR"


def test_a_missing_column_names_the_file_and_the_field() -> None:
    steps = rows_by_time()
    cu_cp = [
        {k: v for k, v in r.items() if k != "L3 serving SINR"}
        for r in steps[100]["cu-cp-cell-2.txt"]
    ]
    with pytest.raises(
        ObservationError, match=r"cu-cp-cell-2\.txt has no column 'L3 serving SINR'.*nr\.sinr_db"
    ):
        ObservationBuilder().build(Observation(t_ms=100, kpm={"cu-cp-cell-2.txt": cu_cp}))


def test_bad_rows_are_reported_clearly() -> None:
    with pytest.raises(ObservationError, match=r"du-cell-2\.txt: a row without a valid timestamp"):
        ObservationBuilder().build(
            Observation(t_ms=100, kpm={"du-cell-2.txt": [{"timestamp": "100"}]})
        )
    row = {**rows_by_time()[100]["du-cell-2.txt"][0], "DRB.BufferSize.Qos.UEID": "lots"}
    with pytest.raises(ObservationError, match=r"'lots' is not a number"):
        ObservationBuilder().build(Observation(t_ms=100, kpm={"du-cell-2.txt": [row]}))


def test_one_gnb_per_ue() -> None:
    rows = rows_by_time()[100]["du-cell-2.txt"]
    with pytest.raises(ObservationError, match="one gNB per UE"):
        ObservationBuilder().build(
            Observation(t_ms=100, kpm={"du-cell-2.txt": rows, "du-cell-3.txt": rows})
        )


def test_other_files_are_ignored() -> None:
    obs = ObservationBuilder().build(Observation(t_ms=100, kpm={"notes.txt": [{"a": "b"}]}))
    assert obs.ues == {} and obs.cells == {}


def test_the_catalog_describes_exactly_the_types() -> None:
    assert catalog_fields() == {spec.name for spec in UE_FIELDS}
    assert {spec.name for spec in CELL_FIELDS} <= set(CellReport.__dataclass_fields__)


def test_the_reference_page_shows_the_catalog() -> None:
    page = (REPO / "docs" / "reference" / "observation.md").read_text()
    match = re.search(r"<!-- catalog:start -->\n(.*?)<!-- catalog:end -->", page, re.S)
    assert match, "docs/reference/observation.md lost its catalog markers"
    assert match.group(1).strip() == catalog_markdown().strip(), (
        "docs/reference/observation.md is out of date; replace the text between the markers "
        "with the output of: uv run python -c "
        '"from deltasim.observation import catalog_markdown; print(catalog_markdown())"'
    )


class FixtureBackend:
    """Delivers the fixture, one period per step; ``only`` limits it to some UEs."""

    def __init__(self, only: Sequence[int] = ()) -> None:
        self.only, self.steps, self.k = set(only), rows_by_time(), 0

    def start(self, seed: int, workdir: Path) -> Observation:
        self.k = 1
        return self._obs()

    def step(self, actions: Sequence[Action]) -> StepResult:
        self.k += 1
        return StepResult(self._obs(), done=self.k == 3)

    def close(self) -> BackendInfo:
        return BackendInfo(kind="fixture", closed_loop=False)

    def _obs(self) -> Observation:
        t = 100 * self.k
        kpm = {
            name: [r for r in rows if not self.only or int(r["ueImsiComplete"]) in self.only]
            for name, rows in self.steps[t].items()
        }
        return Observation(t_ms=t, kpm=kpm)


def test_the_environment_fills_the_reports(tmp_path: Path) -> None:
    env = EdgeAgenticEnv(FixtureBackend())
    obs = env.reset(seed=1, workdir=tmp_path)
    assert obs.t_ms == 100 and sorted(obs.ues) == [1, 2, 3, 4, 5, 6]
    assert obs.kpm  # the raw rows stay available
    result = env.step([])
    assert result.observation.ues[3].t_ms == 200


def test_reports_do_not_carry_over_to_the_next_episode(tmp_path: Path) -> None:
    env = EdgeAgenticEnv(FixtureBackend())
    env.reset(seed=1, workdir=tmp_path)
    env.backend = FixtureBackend(only=[1])
    assert sorted(env.reset(seed=2, workdir=tmp_path).ues) == [1]
