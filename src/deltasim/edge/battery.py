# SPDX-License-Identifier: GPL-2.0-or-later
"""Linear battery: SoC(t) = SoC(0) − E_used(t) / E_cap (``jongerden2009which``).

The ideal model: no rate or recovery effects (the kinetic model, KiBaM, is
noted for after 1.0). A device is unavailable for new tasks once
SoC ≤ SoC_min; tasks it already accepted run to the end.
"""

from __future__ import annotations

from dataclasses import dataclass

from deltasim.edge.profiles import BatterySpec

J_PER_WH = 3600.0


@dataclass(frozen=True)
class Battery:
    capacity_j: float
    initial_soc: float
    min_soc: float

    @classmethod
    def from_spec(cls, spec: BatterySpec) -> Battery:
        return cls(
            capacity_j=spec.capacity_wh.value * J_PER_WH,
            initial_soc=spec.initial_soc.value,
            min_soc=spec.min_soc.value,
        )

    def soc(self, used_j: float) -> float:
        """State of charge after using ``used_j`` joules, never below 0."""
        return max(0.0, self.initial_soc - used_j / self.capacity_j)

    def available(self, used_j: float) -> bool:
        """True while SoC > SoC_min."""
        return self.soc(used_j) > self.min_soc
