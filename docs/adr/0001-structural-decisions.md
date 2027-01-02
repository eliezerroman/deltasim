# ADR-0001: Structural decisions for DeltaSim

- Status: accepted. Provisionally on 2026-12-13, so that F1 could start;
  confirmed with the advisor on 2026-12-17, with the amendments of
  [ADR-0002](0002-edge-and-offloading.md) to decisions 3 and 5, and of
  [ADR-0003](0003-llm-agents-and-scenario-b.md) to decision 5 on
  2026-12-22. Decision 1 was amended by
  [ADR-0004](0004-patches-to-ns-o-ran.md) on 2027-01-01. The check of
  the license with Inova Unicamp (decision 9) is still open.
- Date: 2026-12-13
- Deciders: Eliezer, advisor

## Context

DeltaSim must serve a master's dissertation due in June 2027, written by one
person, and be usable by other O-RAN and edge-computing groups: understood in
under an hour, installed with one command in a container, configured by a
validated YAML file, with documented outputs, small extension points and
reproducible runs. Facts checked in the code before deciding:

- ns-O-RAN commit `8c42089` (ns-3 3.38). `LteEnbNetDevice::ReadControlFile`
  is not virtual and dispatches on the control file's name
  (`ts_actions_for_ns3.csv`, `es_actions_for_ns3.csv`, `qos_actions.csv`).
  `SetUeQoS`, `GetRrc`, `SetStartTime` and `LteEnbRrc::TakeUeHoControl` /
  `PerformHandoverToTargetCell` are public.
- nsoran 0.0.2 (PyPI, GPL-3.0) runs `./ns3 build` in `setup_sim`, polls with a
  10 s timeout, rewrites stdout/stderr on every poll, needs a `ues` parameter
  and does not forward the seed to ns-3.
- Same seed gives byte-identical KPM files once the timestamp offset is pinned
  (`SetStartTime(0)`); lockstep and offline runs give identical KPMs.

## Decisions

1. **New C++ lives in an ns-3 contrib module** (`ns3/contrib/deltasim`, from
   F1) linked into an ns-O-RAN checkout pinned in `ns3/upstream.lock`; no
   patches. Timing of actions (t_apply) is done by a `ControlBridge` in that
   module through public APIs. Fallback if a spike proves this impossible: a
   short numbered patch series in `ns3/patches/`, applied with `git apply`.
   Rejected: a fork (opaque diff, rebase cost), git submodules (heavy clones,
   confusing for newcomers). *Amended by ADR-0004: patches that make ns-O-RAN
   faster and keep its results bit for bit are allowed, in that series.*
2. **nsoran is a pinned dependency** (`nsoran==0.0.2`, optional extra `ns3`),
   touched only by `backends/ns3/nsoran_adapter.py`, which neutralises the
   behaviours above. Fork only if a blocking bug stays unanswered upstream for
   two weeks. Rejected: vendoring (GPL-3.0 copy without upstream fixes).
3. **Monorepo** for Python, C++, configs, docs and analysis; large data
   (LLM cache, reference runs) as Zenodo release files listed in
   `data/registry.toml` with SHA-256. *Amended by ADR-0002: the DNN replay
   tables first listed here are no longer planned.*
4. **A replay backend** (F1) implements the same `Backend` protocol from
   recorded KPMs: agents can be developed without ns-3 and CI runs an end-to-end
   test in under a minute. It is open loop and says so in every manifest.
5. **Plugins by name** (decorator registry) plus `module:Class` import paths for
   external code; entry points only if an external package appears. Only agents
   and degradations are code; profiles and scenarios are validated YAML.
   *Amended by ADR-0002: result quality (accuracy, for example) joins the
   extensions in code, designed but not implemented; task classes are
   validated YAML too. Amended by ADR-0003: LLM profiles and prompt
   templates are validated YAML too.*
6. **Configuration** with pydantic v2 models that forbid unknown fields; an
   experiment composes scenario, agents, degradations and seeds by reference,
   with `--set` overrides. Rejected: Hydra (implicit composition rules).
7. **Outputs**: one folder per experiment run and one per seed; CSV for
   tables, JSONL for nested records, JSON for metadata; a data dictionary in
   code. Deviates from the implementation plan (Parquet): volumes are small
   and CSV opens everywhere.
8. **Language**: English for code, docs, commits and issues; Portuguese for
   the dissertation and `docs/pt-BR/`.
9. **License**: GPL-2.0-or-later for all code (compatible with ns-3's GPL-2.0
   and nsoran's GPL-3.0), CC-BY-4.0 for `data/`. To confirm with Inova Unicamp.

## Consequences

- Installing needs only Docker; building from source is documented but
  secondary.
- If the `ControlBridge` spike fails, decision 1 falls back to patches and
  this ADR is superseded. Spike result (2026-12-14): it works with public
  APIs only (`LteEnbNetDevice::GetRrc` and `SetUeQoS`,
  `LteEnbRrc::GetRntiFromImsi`); an action sent with a 500 ms delay is
  applied at exactly `t_dec` + 500 ms, and with no actions the KPMs are
  byte-identical to F0's. Decision 1 stands. The bridge also takes over the
  lockstep handshake, so the eNB's own control path stays off.
- Bumping any pinned upstream version is a CHANGELOG item and reruns G0.
