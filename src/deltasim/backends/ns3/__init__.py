# SPDX-License-Identifier: GPL-2.0-or-later
"""The ns-O-RAN backend. Needs ``pip install deltasim[ns3]`` and a built ns-3."""

from deltasim.backends.ns3.backend import Ns3Backend

__all__ = ["Ns3Backend"]
