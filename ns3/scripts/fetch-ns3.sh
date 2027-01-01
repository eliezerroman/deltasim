#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Clone ns-O-RAN, oran-interface and e2sim at the commits in ns3/upstream.lock,
# then apply DeltaSim's patches to ns-O-RAN (ns3/patches, see its README.md).
# Usage: ns3/scripts/fetch-ns3.sh <destination-dir>
# Creates <dest>/ns-3 (with contrib/oran-interface) and <dest>/e2sim.
set -euo pipefail

dest=${1:?usage: fetch-ns3.sh <destination-dir>}
lock="$(dirname "$0")/../upstream.lock"

field() {  # field <section> <key>   (plain awk: Ubuntu 22.04's Python has no tomllib)
  awk -v sec="[\"$1\"]" -v key="$2" '
    $0 == sec { inside = 1; next }
    /^\[/    { inside = 0 }
    inside && $1 == key { gsub(/"/, "", $3); print $3; exit }
  ' "$lock"
}

checkout() {  # checkout <section> <dir>
  local url commit
  url=$(field "$1" url); commit=$(field "$1" commit)
  if [ ! -d "$2/.git" ]; then
    git init -q "$2"
    git -C "$2" remote add origin "$url"
  fi
  git -C "$2" fetch -q --depth 1 origin "$commit"
  git -C "$2" -c advice.detachedHead=false checkout -q FETCH_HEAD
  echo "$1 @ ${commit:0:12} -> $2"
}

mkdir -p "$dest"
checkout ns-o-ran-ns3-mmwave "$dest/ns-3"
checkout sim-ns3-o-ran-e2 "$dest/ns-3/contrib/oran-interface"
checkout ns-o-ran-e2-sim "$dest/e2sim"
"$(dirname "$0")/apply-patches.sh" "$dest/ns-3"
