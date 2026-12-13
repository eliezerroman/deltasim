# syntax=docker/dockerfile:1.7
# SPDX-License-Identifier: GPL-2.0-or-later
#
# DeltaSim image: the published ns-3 base + DeltaSim's scenarios and module
# (incremental ns-3 build, ~1 min) + the Python package (uv, locked).
#
#   docker build -f docker/Dockerfile -t deltasim:local --build-arg GIT_COMMIT=$(git rev-parse HEAD) .
#   docker build -f docker/Dockerfile --build-arg NS3_IMAGE=deltasim-ns3:local .
ARG NS3_IMAGE=ghcr.io/eliezerroman/deltasim-ns3:latest
FROM ${NS3_IMAGE}
LABEL org.opencontainers.image.source="https://github.com/eliezerroman/deltasim" \
      org.opencontainers.image.description="DeltaSim: agents on a simulated O-RAN edge, with ns-O-RAN built in" \
      org.opencontainers.image.licenses="GPL-2.0-or-later"

COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH

WORKDIR /opt/deltasim

# 1) Python dependencies only: this layer changes only when uv.lock changes.
COPY pyproject.toml uv.lock .python-version README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install && uv sync --frozen --all-extras --no-install-project --no-dev

# 2) ns-3 code of DeltaSim: incremental build of the scenarios and the module.
COPY ns3/ ./ns3/
RUN --mount=type=cache,target=/root/.ccache \
    ns3/scripts/link-into-ns3.sh /opt/ns-3 && CC=gcc-11 CXX=g++-11 ns3/scripts/build-ns3.sh /opt/ns-3

# 3) The Python package itself.
COPY src/ ./src/
COPY configs/ ./configs/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --all-extras --no-dev

ARG IMAGE_REF=deltasim:local
ARG GIT_COMMIT=unknown
ENV DELTASIM_IMAGE=${IMAGE_REF} \
    DELTASIM_GIT_COMMIT=${GIT_COMMIT}
WORKDIR /work
CMD ["deltasim", "--help"]
