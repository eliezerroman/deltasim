# SPDX-License-Identifier: GPL-2.0-or-later
"""Energy of the UE's radio: transfer, promotion and tail (``huang2012close``).

While the radio transfers, its power is P = α_u·R_u + α_d·R_d + β, with the
rates R in Mbit/s. The α terms are linear in the rate, so over a transfer they
add up to α·(bits / 10⁶), whatever its duration. β is paid while any transfer
is active: β_up when only uploads are, β_down when only downloads are, and
max(β_up, β_down) when both are.

Before a burst that starts from idle the radio pays a promotion,
P_pro·T_pro; after a burst it stays in the tail, P_tail·min(T_tail, gap),
where the gap runs to the next transfer. A transfer that starts while the tail
runs pays no promotion. The UE has one timer per radio (LTE, NR): a transfer
on one radio does not touch the other's tail.

ns-O-RAN keeps the UE connected and never releases its RRC connection
(ADR-0002), so promotion and tail delay nothing in ns-3. They are energy
bookkeeping, computed here from the start, end and size of each transfer.

Each transfer is charged its α energy, an equal share of β with the transfers
active at the same time, the promotion if it opened a burst from idle, and the
tail if it was the last to end in its burst.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from deltasim.edge.profiles import RadioProfile

Direction = Literal["up", "down"]


@dataclass(frozen=True)
class Transfer:
    """One upload or download of a UE on one radio."""

    ue: int
    radio: str  # a key of the radio profiles, e.g. "lte" or "nr"
    direction: Direction
    start_ns: int
    end_ns: int
    n_bytes: int


@dataclass
class RadioEnergy:
    transfer_j: float = 0.0
    promotion_j: float = 0.0
    tail_j: float = 0.0

    @property
    def total_j(self) -> float:
        return self.transfer_j + self.promotion_j + self.tail_j

    def add(self, other: RadioEnergy) -> None:
        self.transfer_j += other.transfer_j
        self.promotion_j += other.promotion_j
        self.tail_j += other.tail_j


@dataclass
class RadioReport:
    per_transfer: list[RadioEnergy]  # in the order of the input
    per_timer: dict[tuple[int, str], RadioEnergy] = field(default_factory=dict)


def radio_energy(
    transfers: Sequence[Transfer],
    profiles: Mapping[str, RadioProfile],
    until_ns: int | None = None,
) -> RadioReport:
    """Energy of every transfer and of every (UE, radio) timer.

    With ``until_ns``, a tail still running at that instant is counted up to
    it, as a state at that instant needs; every transfer must have ended by
    then. Without it, every tail runs to its end.
    """
    groups: dict[tuple[int, str], list[int]] = defaultdict(list)
    for i, tr in enumerate(transfers):
        _check(tr, profiles, until_ns)
        groups[(tr.ue, tr.radio)].append(i)
    report = RadioReport(per_transfer=[RadioEnergy() for _ in transfers])
    for key, indices in groups.items():
        _timer(transfers, indices, profiles[key[1]], until_ns, report.per_transfer)
        total = RadioEnergy()
        for i in indices:
            total.add(report.per_transfer[i])
        report.per_timer[key] = total
    return report


def _check(tr: Transfer, profiles: Mapping[str, RadioProfile], until_ns: int | None) -> None:
    if tr.radio not in profiles:
        raise ValueError(f"no radio profile for radio '{tr.radio}'")
    if tr.direction not in ("up", "down"):
        raise ValueError(f"direction must be 'up' or 'down', not '{tr.direction}'")
    if tr.end_ns < tr.start_ns or tr.n_bytes < 0:
        raise ValueError(f"transfer {tr}: end before start, or negative size")
    if until_ns is not None and tr.end_ns > until_ns:
        raise ValueError(f"transfer {tr} ends after until_ns={until_ns}")


def _timer(
    transfers: Sequence[Transfer],
    indices: list[int],
    p: RadioProfile,
    until_ns: int | None,
    out: list[RadioEnergy],
) -> None:
    alpha = {"up": p.alpha_up_mw_per_mbps.value, "down": p.alpha_down_mw_per_mbps.value}
    beta = {"up": p.beta_up_mw.value, "down": p.beta_down_mw.value}

    # α: mW per Mbit/s times Mbit gives mJ.
    for i in indices:
        tr = transfers[i]
        out[i].transfer_j += alpha[tr.direction] * tr.n_bytes * 8 / 1e6 / 1e3

    # β: sweep the instants where a transfer starts or ends.
    starts: dict[int, list[int]] = defaultdict(list)
    ends: dict[int, list[int]] = defaultdict(list)
    for i in indices:
        if transfers[i].end_ns > transfers[i].start_ns:  # an instantaneous one pays no β
            starts[transfers[i].start_ns].append(i)
            ends[transfers[i].end_ns].append(i)
    instants = sorted(set(starts) | set(ends))
    active: set[int] = set()
    for t, t_next in pairwise(instants):
        active.difference_update(ends.get(t, ()))
        active.update(starts.get(t, ()))
        if not active:
            continue
        directions = {transfers[i].direction for i in active}
        power_mw = max(beta[d] for d in directions)
        share_j = power_mw * (t_next - t) * 1e-12 / len(active)  # mW·ns -> J
        for i in active:
            out[i].transfer_j += share_j

    # Promotion and tail: per burst of transfers with no gap between them.
    promotion_j = p.promotion_power_mw.value * p.promotion_ms.value * 1e-6  # mW·ms -> J
    tail_ns = round(p.tail_ms.value * 1_000_000)
    order = sorted(indices, key=lambda i: (transfers[i].start_ns, transfers[i].end_ns, i))
    bursts: list[list[int]] = []
    burst_end = None
    for i in order:
        if burst_end is None or transfers[i].start_ns > burst_end:
            bursts.append([i])
            burst_end = transfers[i].end_ns
        else:
            bursts[-1].append(i)
            burst_end = max(burst_end, transfers[i].end_ns)
    previous_end = None
    for k, burst in enumerate(bursts):
        first = burst[0]
        last = max(burst, key=lambda i: (transfers[i].end_ns, i))
        start, end = transfers[first].start_ns, transfers[last].end_ns
        if previous_end is None or start - previous_end >= tail_ns:
            out[first].promotion_j += promotion_j
        if k + 1 < len(bursts):
            gap = transfers[bursts[k + 1][0]].start_ns - end
        elif until_ns is not None:
            gap = until_ns - end
        else:
            gap = tail_ns
        out[last].tail_j += p.tail_power_mw.value * min(tail_ns, gap) * 1e-12
        previous_end = end
