# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "configs"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def f0_config() -> Path:
    return CONFIGS / "experiments" / "f0-noop.yaml"


@pytest.fixture
def ns3_path() -> Path:
    """A built ns-O-RAN tree; tests marked `ns3` are skipped without one."""
    path = Path(os.environ.get("DELTASIM_NS3_PATH", ""))
    if not (path / "ns3").is_file():
        pytest.skip("DELTASIM_NS3_PATH does not point to a built ns-O-RAN tree")
    return path
