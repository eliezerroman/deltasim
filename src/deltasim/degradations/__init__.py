# SPDX-License-Identifier: GPL-2.0-or-later
"""Degradations: plugins that change what passes between the network and the agents.

Built in (docs/reference/degradations.md): ``obs-noise``, ``obs-quantization``,
``obs-loss``, ``obs-delay`` and ``action-delay``. Writing your own:
docs/how-to/add-a-degradation.md.
"""

from deltasim.degradations import delay, loss, noise, quantization  # noqa: F401  (registers them)
from deltasim.degradations.base import (
    ActionDegradation,
    ActionOrigin,
    Degradation,
    DegradationError,
    FieldDegradation,
    ObservationDegradation,
    Stage,
    check_number,
    registry,
)
from deltasim.degradations.chain import ActionChain, ObservationChain, chain_order

__all__ = [
    "ActionChain",
    "ActionDegradation",
    "ActionOrigin",
    "Degradation",
    "DegradationError",
    "FieldDegradation",
    "ObservationChain",
    "ObservationDegradation",
    "Stage",
    "chain_order",
    "check_number",
    "registry",
]
