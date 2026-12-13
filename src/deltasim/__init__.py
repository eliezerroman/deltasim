# SPDX-License-Identifier: GPL-2.0-or-later
"""DeltaSim: test agents on a simulated O-RAN edge, with the cost of deciding modelled."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("deltasim")
except PackageNotFoundError:  # running from a source tree without installing
    __version__ = "0.0.0"
