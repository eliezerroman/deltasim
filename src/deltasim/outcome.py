# SPDX-License-Identifier: GPL-2.0-or-later
"""The outcome of an episode: what each UE received, measured at the UE.

ns-3's OutcomeRecorder (ns3/contrib/deltasim) writes two raw files in the run
folder; this module turns them into the per-seed ``outcome.csv`` and into the
episode metrics of ``summary.csv``. The metrics are what agents are compared
by; the KPM files are what agents observe.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from deltasim.outputs.schema import OUTCOME

RAW_PERIODS = "outcome.csv"
RAW_TOTALS = "outcome_totals.csv"


@dataclass(frozen=True)
class EpisodeOutcome:
    """Episode-level downlink metrics over all UEs.

    Attributes:
        throughput_mbps: bits received by all UEs over the episode, divided by
            its length (number of periods x T), in Mb/s.
        delay_ms: one-way application delay, averaged over every packet received.
        delivery: packets received / packets sent, all UEs.
    """

    throughput_mbps: float
    delay_ms: float | None
    delivery: float | None


def has_outcome(workdir: Path) -> bool:
    return (workdir / RAW_PERIODS).is_file() and (workdir / RAW_TOTALS).is_file()


def write_outcome(workdir: Path, period_ms: int, out_file: Path) -> EpisodeOutcome:
    """Convert the recorder's files in ``workdir`` into ``out_file``; return the metrics."""
    bits = 0
    delay_weighted = 0.0
    received = 0
    periods = set()
    with (workdir / RAW_PERIODS).open(newline="") as src, out_file.open("w", newline="") as dst:
        writer = csv.writer(dst)
        writer.writerow(OUTCOME.header)
        for row in csv.DictReader(src):
            packets = int(row["rx_packets"])
            rx_bits = int(row["rx_bytes"]) * 8
            periods.add(int(row["t_ms"]))
            bits += rx_bits
            received += packets
            if packets:
                delay_weighted += float(row["delay_mean_ms"]) * packets
            writer.writerow(
                [
                    row["t_ms"],
                    row["imsi"],
                    packets,
                    f"{rx_bits / (period_ms * 1e3):.6f}",  # bits per ms / 1e3 = Mb/s
                    row["delay_mean_ms"],
                    row["delay_max_ms"],
                ]
            )
    with (workdir / RAW_TOTALS).open(newline="") as fh:
        sent = sum(int(r["tx_packets"]) for r in csv.DictReader(fh))
    duration_ms = len(periods) * period_ms
    return EpisodeOutcome(
        throughput_mbps=bits / (duration_ms * 1e3) if duration_ms else 0.0,
        delay_ms=delay_weighted / received if received else None,
        delivery=received / sent if sent else None,
    )
