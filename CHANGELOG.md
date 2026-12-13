# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0.0, a minor version may
break compatibility; configs and outputs carry their own `schema_version`.

## [Unreleased]

## [0.1.0] - 2026-12-13

DOI: [10.5281/zenodo.25169044](https://doi.org/10.5281/zenodo.25169044).

Phase F0 (foundation): scenario A runs in lockstep with a do-nothing agent,
inside a published container image, and the same seed gives the same KPMs
(gate G0). A 60 s episode takes about 6 minutes in the container on a 6-core
desktop (5.9–6.4 wall seconds per simulated second). The same seed gives the
same KPM hash on two machines with different builds; reference hashes are in
`docs/explanation/performance.md`. Structural decisions and
scenario A are accepted provisionally until reviewed with the advisor.

### Added
- Repository skeleton: package `deltasim`, configs, docs, CI, Docker images.
- Scenario A (`ns3/scenarios/deltasim-scenario-a.cc`): 1 LTE eNB + 1 NR gNB,
  random-walk UEs, KPM timestamps pinned to simulated time.
- Lockstep ns-3 backend on top of nsoran 0.0.2, a do-nothing agent, YAML
  validation with clear errors, run manifests, and the G0 determinism test.
- `deltasim doctor`: checks Python, the ns-3 backend, `/dev/shm` and the ns-3
  tree (commits against `ns3/upstream.lock`, e2sim, scenario linked and built),
  and prints the command that fixes each problem.
- `manifest.json` records the ns-3 tree a run really used (`ns3_tree`), so runs
  on a native install are traceable.
- Workflow "Container images": builds the ns-3 base and the DeltaSim image,
  runs a 1 s episode inside the latter as a non-root user, then publishes both
  on GHCR.

### Fixed
- The container image built ns-3 with `--build-profile=optimized`, which
  adds `-march=native`: on a runner with another CPU every episode died with
  SIGILL (exit code -4). `build-ns3.sh` now uses the `release` profile (same
  `-O3`, portable), and the base image refuses a native-tuned build.
- An ns-3 crash during an episode was recorded as `ok`, because nsoran ends
  the episode as if time had run out. The backend now raises, and
  `episode.json` keeps the error with the last lines of ns-3's stderr.

### Changed
- `docker/compose.yaml` runs as UID/GID 1000 by default (`DELTASIM_UID`,
  `DELTASIM_GID`), so files in `runs/` belong to the user, not to root.
- The DeltaSim image is published on every push to `main` (`latest`) and on
  every tag `v<version>` (`<version>`, e.g. `0.1.0`), always also as
  `sha-<commit>`. The ns-3 base is tagged with a hash of the files it is built
  from and rebuilt only when that hash has no image yet.
- `deltasim validate` prints the number of control steps an episode really
  has (99 for 10 s at 100 ms, not 100).
- The error for a `sim_time_s` that is not a multiple of the control period
  shows both values and the nearest valid times.

[Unreleased]: https://github.com/eliezerroman/deltasim/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/eliezerroman/deltasim/releases/tag/v0.1.0
