#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Link DeltaSim's ns-3 code into an ns-O-RAN tree, without copying:
#   ns3/scenarios/*.cc     -> <ns-3>/scratch/
#   ns3/contrib/deltasim/  -> <ns-3>/contrib/deltasim   (from F1, once it has code)
# Usage: ns3/scripts/link-into-ns3.sh <ns-3-dir>
set -euo pipefail

ns3=${1:?usage: link-into-ns3.sh <ns-3-dir>}
here=$(cd "$(dirname "$0")/.." && pwd)

for src in "$here"/scenarios/*.cc; do
  ln -sfn "$src" "$ns3/scratch/$(basename "$src")"
  echo "scratch/$(basename "$src")"
done
if [ -f "$here/contrib/deltasim/CMakeLists.txt" ]; then
  ln -sfn "$here/contrib/deltasim" "$ns3/contrib/deltasim"
  echo "contrib/deltasim"
fi
