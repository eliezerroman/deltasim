# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0.0, a minor version may
break compatibility; configs and outputs carry their own `schema_version`.

## [Unreleased]

### Added
- Repository skeleton: package `deltasim`, configs, docs, CI, Docker images.
- Scenario A (`ns3/scenarios/deltasim-scenario-a.cc`): 1 LTE eNB + 1 NR gNB,
  random-walk UEs, KPM timestamps pinned to simulated time.
- Lockstep ns-3 backend on top of nsoran 0.0.2, a do-nothing agent, YAML
  validation with clear errors, run manifests, and the G0 determinism test.
