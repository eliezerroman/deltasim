#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Apply DeltaSim's patches to ns-O-RAN (ns3/patches/*.patch, in name order).
# A patch that is already applied is skipped, so running this twice is safe.
# A patch that neither applies nor is applied stops the script: the files it
# changes differ from the commit in ns3/upstream.lock. What each patch changes
# and why: ns3/patches/README.md. Rebuild ns-3 afterwards (build-ns3.sh).
# Usage: ns3/scripts/apply-patches.sh <ns-3-dir>
set -euo pipefail

ns3=${1:?usage: apply-patches.sh <ns-3-dir>}
patches="$(cd "$(dirname "$0")/../patches" && pwd)"

shopt -s nullglob
for patch in "$patches"/*.patch; do
  name=$(basename "$patch")
  if git -C "$ns3" apply --check --reverse "$patch" 2> /dev/null; then
    echo "$name: already applied"
  elif git -C "$ns3" apply --check "$patch" 2> /dev/null; then
    git -C "$ns3" apply "$patch"
    echo "$name: applied"
  else
    echo "$name: cannot be applied to $ns3, and is not applied either:" >&2
    git -C "$ns3" apply --check "$patch" || true  # git says which file differs
    exit 1
  fi
done
