# Run DeltaSim without Docker

<!-- docs-test: skip: building ns-3 natively takes about an hour; the image builds it with the same scripts -->

Two cases: you already have ns-O-RAN built (A), or you start from nothing (B).
Both end with `deltasim doctor`, which checks the machine and the ns-3 tree and
prints the command that fixes whatever is missing.

## Prerequisites

- Ubuntu 22.04 on x86-64, with GCC 11 (the default compiler there). This
  ns-3 version (3.38) may not compile with newer compilers.
- `git`, and [uv](https://docs.astral.sh/uv/):

  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  uv installs Python 3.11 for DeltaSim only; the system Python 3.10 is not
  touched.

## Get DeltaSim

```bash
git clone https://github.com/eliezerroman/deltasim.git
cd deltasim
uv sync --all-extras     # Python 3.11 and every dependency, as pinned in uv.lock
uv run pytest            # unit tests, a few seconds, no ns-3 needed
```

## A. You already have ns-O-RAN

Point DeltaSim at your tree and ask what is missing:

```bash
export DELTASIM_NS3_PATH=~/ns-3-mmwave-oran    # the folder with the ./ns3 script
uv run deltasim doctor
```

On a tree that has never seen DeltaSim, the only failures should be that the
scenario is not in `scratch/` and the `deltasim` module is not in `contrib/`,
and the only warning that DeltaSim's patch to ns-O-RAN is not applied. Apply
the patch, link the scenario and the module (symbolic links, nothing is
copied) and build. `ns3/scripts/build-ns3.sh` keeps your tree's options and
only re-runs CMake so that it finds the new module:

```bash
ns3/scripts/apply-patches.sh "$DELTASIM_NS3_PATH"
ns3/scripts/link-into-ns3.sh "$DELTASIM_NS3_PATH"
ns3/scripts/build-ns3.sh "$DELTASIM_NS3_PATH"
uv run deltasim doctor          # ends with "Ready to run experiments"
uv run pytest -m ns3 -s         # integration tests and gate G0, about 10 minutes
uv run deltasim run configs/experiments/f0-noop.yaml
```

Good to know:

- Only the module and the scenario compile, unless your tree has targets
  that were never built: `build-ns3.sh` builds everything your tree enables,
  examples and tests included.
- Because the scenario and the module are links, `git pull` in `deltasim`
  also updates them in ns-3. `deltasim doctor` tells you when they need a
  rebuild.
- DeltaSim patches ns-O-RAN so that it runs faster and computes the same
  results: [`ns3/patches/README.md`](../../ns3/patches/README.md) says what
  each patch changes, why, and how to remove it. `apply-patches.sh` skips a
  patch that is already applied, so run it again after a `git pull` that adds
  one (`doctor` warns until you do), then rebuild. It stops without changing
  anything if your tree's files differ from the pinned commit. Every run
  records the patches and whether each was applied in `manifest.json`
  (`ns3_tree`).
- If `doctor` warns that your ns-3 or `oran-interface` commit differs from
  `ns3/upstream.lock`, experiments still run, but numbers may differ from
  published ones. The warning prints the `git checkout` that matches them;
  after it, rebuild ns-3. Every run records the commits it really used in
  `manifest.json` (`ns3_tree`).
- DeltaSim does not use the near-RT RIC: KPMs are written to files
  (`enableE2FileLogging`), so the RIC's IP addresses play no role. The
  `oran-interface` module still has to be built with e2sim, which `doctor`
  checks.
- Any build profile works. `release` and `optimized` run episodes faster
  than `default`. `optimized` adds `-march=native`, so its binaries only run
  on CPUs like the one that built them: fine on your own machine, not for an
  image or a cluster. `ns3/scripts/build-ns3.sh` uses `release`.

## B. From nothing

This fetches the pinned commits (about 200 MB), applies DeltaSim's patches
to ns-O-RAN ([`ns3/patches`](../../ns3/patches/README.md)), installs e2sim and
builds ns-O-RAN without examples and tests:

```bash
sudo apt-get install -y build-essential g++-11 cmake ninja-build ccache git \
    libsctp-dev autoconf automake libtool bison flex libboost-all-dev python3
ns3/scripts/fetch-ns3.sh ~/deltasim-deps
(cd ~/deltasim-deps/e2sim/e2sim && mkdir -p build && cd build \
    && cmake .. -DDEV_PKG=1 -DLOG_LEVEL=3 && make package \
    && sudo dpkg -i e2sim-dev_*.deb && sudo ldconfig)
ns3/scripts/link-into-ns3.sh ~/deltasim-deps/ns-3
CC=gcc-11 CXX=g++-11 ns3/scripts/build-ns3.sh ~/deltasim-deps/ns-3   # 20-40 min
export DELTASIM_NS3_PATH=~/deltasim-deps/ns-3
uv run deltasim doctor
uv run pytest -m ns3 -s
```

The same steps run inside `docker/ns3.Dockerfile`. If one fails on your
machine, please open an issue with the output of `uv run deltasim doctor`.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `Cannot find deltasim-scenario-a script` | The scenario is not linked or not built: run `uv run deltasim doctor` and the fix it prints. |
| `no ns-3 tree at ''` | `DELTASIM_NS3_PATH` is not set in this terminal; export it or pass `--ns3-path`. |
| An episode stops with an error and the next one hangs | A crashed run can leave its semaphores in `/dev/shm` (files `sem.sem_metrics_*` and `sem.sem_control_*`). With no run active, delete them. |
