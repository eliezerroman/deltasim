# syntax=docker/dockerfile:1.7
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Base image: Ubuntu 22.04 (GCC 11) + e2sim + ns-O-RAN + oran-interface, built
# once at the commits in ns3/upstream.lock, with DeltaSim's patches to ns-O-RAN
# (ns3/patches; release profile, no examples, no tests). Slow (~20-40 min) but
# rebuilt only when a file copied below changes.
# Published as ghcr.io/eliezerroman/deltasim-ns3:<tag> by .github/workflows/ns3-image.yml.
#
#   docker build -f docker/ns3.Dockerfile -t deltasim-ns3:local .
FROM ubuntu:22.04
LABEL org.opencontainers.image.source="https://github.com/eliezerroman/deltasim" \
      org.opencontainers.image.description="ns-O-RAN (ns-3 3.38) with oran-interface and e2sim, built for DeltaSim"

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential g++-11 cmake ninja-build ccache git ca-certificates \
        python3 libsctp-dev autoconf automake libtool bison flex libboost-all-dev \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'
# safe.directory: runs as a non-root user still read the ns-3 commit for the manifest.

ENV CCACHE_DIR=/root/.ccache
COPY ns3/upstream.lock /opt/deltasim-ns3/ns3/upstream.lock
COPY ns3/scripts/fetch-ns3.sh ns3/scripts/apply-patches.sh /opt/deltasim-ns3/ns3/scripts/
COPY ns3/patches/*.patch /opt/deltasim-ns3/ns3/patches/
RUN /opt/deltasim-ns3/ns3/scripts/fetch-ns3.sh /opt/src && mv /opt/src/ns-3 /opt/ns-3

# e2sim: oran-interface links against it even in offline (file-logging) mode.
RUN cd /opt/src/e2sim/e2sim && mkdir -p build && cd build \
    && cmake .. -DDEV_PKG=1 -DLOG_LEVEL=3 && make package \
    && dpkg -i e2sim-dev_*.deb && ldconfig && rm -rf /opt/src

COPY ns3/scripts/build-ns3.sh /usr/local/bin/build-ns3.sh
RUN --mount=type=cache,target=/root/.ccache \
    CC=gcc-11 CXX=g++-11 build-ns3.sh /opt/ns-3
# The image must run on any x86-64 CPU: refuse a build tuned to this machine.
RUN grep -q '^NS3_NATIVE_OPTIMIZATIONS:BOOL=OFF' /opt/ns-3/cmake-cache/CMakeCache.txt

ENV DELTASIM_NS3_PATH=/opt/ns-3
