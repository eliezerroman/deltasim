# SPDX-License-Identifier: GPL-2.0-or-later
"""Agents: plugins that turn observations into actions."""

from deltasim.agents.base import Agent, TaskAgent, registry
from deltasim.agents.fixed_placement import FixedPlacement
from deltasim.agents.fixed_split import FixedSplit
from deltasim.agents.greedy_latency import GreedyLatency
from deltasim.agents.llm import AsksLlm, LlmAgent, LlmTaskAgent
from deltasim.agents.llm_device import LlmDevice
from deltasim.agents.llm_rapp import LlmRapp
from deltasim.agents.noop import NoOpAgent
from deltasim.agents.sinr_threshold import SinrThreshold

__all__ = [
    "Agent",
    "AsksLlm",
    "FixedPlacement",
    "FixedSplit",
    "GreedyLatency",
    "LlmAgent",
    "LlmDevice",
    "LlmRapp",
    "LlmTaskAgent",
    "NoOpAgent",
    "SinrThreshold",
    "TaskAgent",
    "registry",
]
