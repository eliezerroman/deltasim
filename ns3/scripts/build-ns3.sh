#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Configure and build ns-O-RAN for DeltaSim (optimized profile, no examples,
# no tests). The first build takes about 20-40 min on 4 cores; later builds
# only recompile what changed, and ccache makes rebuilds after a clean fast.
# Usage: ns3/scripts/build-ns3.sh <ns-3-dir> [jobs]
set -euo pipefail

ns3=${1:?usage: build-ns3.sh <ns-3-dir> [jobs]}
jobs=${2:-$(nproc)}
cd "$ns3"
if [ ! -f cmake-cache/CMakeCache.txt ]; then
  # Keep the default output dir (build/): nsoran is used with optimized=False,
  # which looks for libraries in build/lib (see nsoran_adapter.py).
  ./ns3 configure --build-profile=optimized --disable-examples --disable-tests \
    --disable-werror ${NS3_CONFIGURE_EXTRA:-}
fi
./ns3 build -j "$jobs"
