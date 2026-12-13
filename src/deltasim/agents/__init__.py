# SPDX-License-Identifier: GPL-2.0-or-later
"""Agents: plugins that turn observations into actions."""

from deltasim.agents.base import Agent, registry
from deltasim.agents.noop import NoOpAgent

__all__ = ["Agent", "NoOpAgent", "registry"]
