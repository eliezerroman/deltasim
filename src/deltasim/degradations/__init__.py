# SPDX-License-Identifier: GPL-2.0-or-later
"""Degradations: plugins that change what agents observe.

Built in (docs/reference/degradations.md): ``obs-noise``, ``obs-quantization``
and ``obs-loss``. Writing your own: docs/how-to/add-a-degradation.md.
"""

from deltasim.degradations import loss, noise, quantization  # noqa: F401  (registers them)
from deltasim.degradations.base import (
    Degradation,
    DegradationError,
    FieldDegradation,
    ObservationDegradation,
    Stage,
    registry,
)
from deltasim.degradations.chain import ObservationChain, chain_order

__all__ = [
    "Degradation",
    "DegradationError",
    "FieldDegradation",
    "ObservationChain",
    "ObservationDegradation",
    "Stage",
    "chain_order",
    "registry",
]
