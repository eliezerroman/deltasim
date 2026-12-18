# SPDX-License-Identifier: GPL-2.0-or-later
"""Radio energy: transfer, promotion and tail, with one timer per (UE, radio)."""

from __future__ import annotations

import pytest

from deltasim.edge.loader import load_radio_profile
from deltasim.edge.radio import Transfer, radio_energy
from tests.conftest import CONFIGS
from tests.unit.edge_helpers import radio

MS = 1_000_000
S = 1_000_000_000
PROFILE = radio()  # α 100/10 mW per Mbit/s, β 1000/800 mW, promotion 1.2 W·200 ms, tail 1 W·10 s
PROFILES = {"lte": PROFILE, "nr": radio(beta_up=2000, tail_ms=5000)}


def up(start_ms: float, end_ms: float, n_bytes: int = 125_000, radio: str = "lte") -> Transfer:
    return Transfer(1, radio, "up", round(start_ms * MS), round(end_ms * MS), n_bytes)


def down(start_ms: float, end_ms: float, n_bytes: int = 125_000, radio: str = "lte") -> Transfer:
    return Transfer(1, radio, "down", round(start_ms * MS), round(end_ms * MS), n_bytes)


def test_an_isolated_transfer() -> None:
    """1 Mbit in 100 ms: α·1 Mbit + β·0.1 s, then a full promotion and tail."""
    (e,) = radio_energy([up(1000, 1100)], PROFILES).per_transfer
    assert e.transfer_j == pytest.approx(100e-3 * 1 + 1.0 * 0.1)
    assert e.promotion_j == pytest.approx(1.2 * 0.2)
    assert e.tail_j == pytest.approx(1.0 * 10)


def test_two_transfers_share_the_tail() -> None:
    """The second starts 3 s into the first's tail: no promotion, a cut tail."""
    first, second = radio_energy([up(0, 100), up(3100, 3200)], PROFILES).per_transfer
    assert first.promotion_j == pytest.approx(0.24)
    assert first.tail_j == pytest.approx(1.0 * 3.0)
    assert second.promotion_j == 0
    assert second.tail_j == pytest.approx(10.0)


def test_a_transfer_after_the_tail_pays_a_new_promotion() -> None:
    report = radio_energy([up(0, 100), up(10_100, 10_200)], PROFILES)
    first, second = report.per_transfer
    assert first.tail_j == pytest.approx(10.0)
    assert second.promotion_j == pytest.approx(0.24)  # the gap equals the tail: idle again
    assert report.per_timer[(1, "lte")].promotion_j == pytest.approx(0.48)


def test_simultaneous_upload_and_download() -> None:
    """While both are active the radio pays max(β_up, β_down) once, shared between them."""
    a, b = radio_energy([up(0, 100), down(50, 150)], PROFILES).per_transfer
    # 0-50 ms: upload alone, 1000 mW; 50-100 ms: both, 1000 mW shared; 100-150 ms: 800 mW.
    assert a.transfer_j == pytest.approx(0.1 + 1.0 * 0.05 + 1.0 * 0.05 / 2)
    assert b.transfer_j == pytest.approx(0.01 + 1.0 * 0.05 / 2 + 0.8 * 0.05)
    assert a.promotion_j == pytest.approx(0.24) and b.promotion_j == 0
    assert a.tail_j == 0 and b.tail_j == pytest.approx(10.0)  # b ends the burst


def test_one_timer_per_radio() -> None:
    """A transfer on NR leaves LTE's tail alone, and each radio promotes on its own."""
    report = radio_energy([up(0, 100), up(1000, 1100, radio="nr"), up(2000, 2100)], PROFILES)
    lte1, nr, lte2 = report.per_transfer
    assert lte1.tail_j == pytest.approx(1.9)  # cut by the next LTE transfer, not the NR one
    assert lte2.promotion_j == 0
    assert nr.promotion_j == pytest.approx(0.24)
    assert nr.transfer_j == pytest.approx(0.1 + 2.0 * 0.1)  # NR's own β
    assert nr.tail_j == pytest.approx(1.0 * 5.0)
    assert set(report.per_timer) == {(1, "lte"), (1, "nr")}


def test_ues_do_not_share_a_timer() -> None:
    other = Transfer(2, "lte", "up", 50 * MS, 60 * MS, 1000)
    report = radio_energy([up(0, 100), other], PROFILES)
    assert report.per_transfer[1].promotion_j == pytest.approx(0.24)
    assert report.per_transfer[0].tail_j == pytest.approx(10.0)


def test_until_cuts_a_running_tail() -> None:
    (e,) = radio_energy([up(0, 100)], PROFILES, until_ns=2100 * MS).per_transfer
    assert e.tail_j == pytest.approx(2.0)
    with pytest.raises(ValueError, match="ends after until_ns"):
        radio_energy([up(0, 100)], PROFILES, until_ns=50 * MS)


def test_totals_add_up() -> None:
    transfers = [up(0, 100), down(50, 400), up(500, 600), down(20_000, 20_010, radio="nr")]
    report = radio_energy(transfers, PROFILES)
    total = sum(e.total_j for e in report.per_transfer)
    assert sum(e.total_j for e in report.per_timer.values()) == pytest.approx(total)


def test_bad_transfers_are_refused() -> None:
    with pytest.raises(ValueError, match="no radio profile for radio 'wifi'"):
        radio_energy([up(0, 1, radio="wifi")], PROFILES)
    with pytest.raises(ValueError, match="end before start"):
        radio_energy([up(5, 1)], PROFILES)


def test_lte_profile_of_huang() -> None:
    """A small isolated LTE transfer costs mostly promotion and tail (huang2012close)."""
    lte = load_radio_profile(CONFIGS / "profiles" / "lte-huang2012.yaml")
    (e,) = radio_energy([up(0, 0, n_bytes=100)], {"lte": lte}).per_transfer
    assert e.promotion_j == pytest.approx(1.2107 * 0.2601)
    assert e.tail_j == pytest.approx(1.060 * 11.576)
    assert e.transfer_j == pytest.approx(438.39e-3 * 800 / 1e6)  # no β: zero duration
