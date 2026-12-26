# SPDX-License-Identifier: GPL-2.0-or-later
"""A configs/ tree with the test LLM profiles, for experiments with decision_ms: profile."""

from __future__ import annotations

import shutil
from pathlib import Path

from tests.conftest import CONFIGS, FIXTURES, REPO

MODEL_FILE = "models/Qwen3-1.7B-Q4_K_M.gguf"
LLM = (
    "llm={models: [{name: qwen3-1.7b, file: " + MODEL_FILE + ", url: 'http://llm-agent:8080'}],"
    " cache: data/cache/llm/x.jsonl}"
)
ON_MEC = "qwen3-1-7b-xeon-test"  # theoretical, on xeon-e5645 (the MEC host of the tests)
ON_UE = "qwen3-1-7b-rpi4-test"  # measured, on raspberry-pi-4-fp32 (the UEs of f2-*)


def llm_configs(root: Path) -> Path:
    """root/configs: the repository's, with the test LLM profiles; root/data/registry.toml."""
    configs = root / "configs"
    shutil.copytree(CONFIGS, configs)
    for path in (FIXTURES / "llm-profiles").glob("*.yaml"):
        shutil.copy(path, configs / "profiles")
    (root / "data").mkdir()
    shutil.copy(REPO / "data" / "registry.toml", root / "data")
    return configs
