# SPDX-License-Identifier: GPL-2.0-or-later
"""Backends advance the network one control period at a time.

``ns3``    the real ns-O-RAN simulation in lockstep (F0).
``replay`` the KPMs of an earlier ns-3 run, open loop (F1, backends/replay.py).
"""

from deltasim.backends.base import Backend, BackendInfo

__all__ = ["Backend", "BackendInfo"]
