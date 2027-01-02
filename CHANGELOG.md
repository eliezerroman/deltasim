# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0.0, a minor version may
break compatibility; configs and outputs carry their own `schema_version`.

## [Unreleased]

### Added

- `tests/docs` runs the commands of the README, the tutorials, the how-tos
  and the agents reference, in one shell session per document, and compares
  each output a document shows with what its command prints (`…` stands for
  any text). A marker after each title gives the document's group:
  `python` runs in CI on every push (`uv run pytest -m docs`), `image` in
  the DeltaSim image of the commit (`pytest -m docs_image`), `long` weekly
  and on tags (`pytest -m docs_long`, the G3 how-to with seed 1), `skip`
  never, with a reason. CONTRIBUTING says how to write one.
- `scripts/release.py`: `prepare X.Y.Z --date D` sets the version, the date,
  the changelog section and the citation of a release; `doi` and `start`
  add its DOI and the next development version afterwards; `check`, run by
  CI on every push and tag, says whether the files agree.
- `ns3/patches`: DeltaSim's first patch to ns-O-RAN. The 3GPP channel's
  beamforming gain keeps, per link, the sines and cosines it used to
  compute again for every signal, and reuses them only while the sub-bands,
  delays and angles are exactly the same (in scenario A, sin and cos were
  54.5% of the instructions, 4.3% with the patch). Scenario A runs 2.1 times
  faster on a 6-core desktop (G0: 173.5 s for 60 s instead of 370.4 s) and
  2.4 times in a cloud container, and its KPM hashes do not change. `fetch-ns3.sh` and the image apply the patches;
  `ns3/scripts/apply-patches.sh` applies them to a tree fetched before.
  `deltasim doctor` warns about a patch that is not applied, and
  `manifest.json` records each patch under `ns3_tree.patches`.
- A test of the ns3 group checks that 10 s of scenario A, seeds 1 and 2,
  give the reference KPM hashes of the performance page.

### Changed

- "ns-3 tests" runs on every pull request to `main` and every push to it, as
  well as weekly, on tags and by hand, with one job per document of the
  `image` group beside the integration tests; a new push to a pull request
  stops the run of the previous one. The ns-3 base image is built by a
  reusable workflow (`ns3-base.yml`) that both "ns-3 tests" and "Container
  images" call, so a pull request that changes the base builds and
  publishes it under the hash of its inputs before its tests run.
- mypy is strict for every module, `scripts/` and `tests/docs/` included,
  instead of a list of seven.
- The release steps in CONTRIBUTING use `scripts/release.py`.

### Fixed

- The how-to on hardware profiles breaks the profile on purpose and then
  said to put it back by running step 1 again, which nothing did; it now
  keeps a copy and moves it back, so its later steps run on a valid file.
  `tests/docs` found it.

## [0.4.0] - 2026-12-31

DOI: [10.5281/zenodo.25839037](https://doi.org/10.5281/zenodo.25839037).

Phase F3 (LLM agents and scenario B): agents can ask an LLM, and a decision
costs, in simulated time, what its tokens take on the hardware it runs on.
An LLM profile gives that time from the `usage` of each answer, measured on
a machine or worked out from a roofline, so Δ is the same on any machine
that replays it. An agent placed on a node (`runs_on`: the UE or a host)
decides as a job in that node's FIFO queue, so its inference and the node's
tasks wait for each other; an agent still deciding skips the steps that
reach it, or queues the tasks. Answers are recorded once against llama.cpp's
server on CPU and replayed with no server, and shadow agents ask the same
question with the true observation or a larger model, without acting.
Scenario B runs scenario A's ns-3 program with a MEC and a cloud host at
link delays measured by Xu et al. (IMC '21). Gate G3 passed
(`studies/f3-gate`): 12 runs of four experiments, seeds 1 to 3, were
recorded end to end and replayed with no server, byte for byte outside a
closed list of fields; every decision was worked out again to the
nanosecond; and tasks at the MEC waited 0.93 to 1.31 ms on average with the
rApp there, against 0.015 to 0.025 ms with it in the cloud. The recorded
answers are on Zenodo
([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)), and
the author reproduced the gate's figure from them on a machine with no GPU.
In DeltaSim, an rApp is a decision loop longer than 1 s and the place where
it runs: its actions reach ns-3 with no A1 policy and no xApp in between.
Left out, as F3's cut list allows: joules per token in the LLM profile (a
designed extension; the node's power times the inference time stays). The
LLM servers for an NVIDIA GPU are in compose but not tested. ns-O-RAN and
nsoran are not modified.

### Added
- ADR-0003, the decisions of F3: the shadow agent as a measuring instrument
  with two uses (the agent's model with the true observation at t_apply, and
  another, larger model with the agent's observation), a busy agent that
  skips steps in the policy mode and queues tasks in the per-task mode,
  inference as a job in the queue of the node where the agent runs, a
  `runs_on` field per agent, an LLM profile in a measured and a theoretical
  mode, the inference client with a response cache (`record` and `replay`)
  and llama.cpp's server on CPU as the reference, no retry after an invalid
  answer, scenario B on scenario A's ns-3 program, the four checks of gate
  G3, and the new outputs. Its consequences record what each step settled,
  with three amendments: decision 2's formula is t_leave =
  max(t_arrival + d_obs, t_free) + agent delay + Δ + d_action, so that a
  task does not wait for its observation once more after a busy agent is
  free; the rows of the shadows are a file of their own, `shadows.csv`, not
  rows of `decisions.csv`; and check G3.4 asks that tasks that find an
  inference at the MEC wait longer, while a decision that finds its node
  full and waits is an ns-3 test with a load set by `--set`, since a
  realistic load fills the MEC for about 0.7 % of the decisions.
- `docs/references.bib`: the references of F3 (Splitwise, a roofline survey
  of LLM inference, Kaplan et al.'s scaling laws, MELTing Point, From Words to
  Watts, Wilkins et al.'s energy models, Understanding O-RAN and Pazzaglia et
  al. on deadline misses), each checked in the full text at the place
  DeltaSim uses.
- Study `studies/f3-spike`: a throwaway spike with llama.cpp's server on CPU
  in compose, pinned by digest, and five open models (Qwen3 and Qwen2.5,
  Apache 2.0) pinned by commit and SHA-256. It checks that answers keep to a
  JSON schema and carry `usage`, the size of a prompt with 6 UEs, and
  recording and replaying an LLM rApp through a response cache over the
  replay backend. It also measures the wall time and memory of the models
  loaded in pairs, in a cloud container and on the author's machine, and
  fits the measured mode of the LLM profile. Its result is in ADR-0003:
  Qwen3-1.7B for the agents and Qwen3-8B for the model shadow.
  `data/models/` keeps the downloaded models out of git.
- LLM servers for agents (`deltasim.llm`, F3 step 3): an OpenAI-compatible
  client with the standard library only, and a response cache in an
  append-only JSONL file, keyed by the SHA-256 of the request and of the
  model's file, written under a file lock. An experiment's new `llm:` section
  declares the models its agents ask (name, entry of `data/registry.toml`,
  server URL) and the cache file. Agents reach the servers as `self.llm`
  (`Agent.use_llm`); an answer cut by the token limit, that is not JSON or
  that fails the agent's own check (`chat(..., check=f)`) is marked invalid,
  with no retry, and the reason is its `invalid` in `llm_calls.jsonl`
  (`length`, `json` or the check's). Every request carries `cache_prompt:
  false`, so that llama.cpp's server does not reuse the previous request's
  prompt, which can change an answer. `deltasim run --llm-cache record` asks
  the servers for the answers the cache lacks, after checking that each runs
  its model's file; `replay`, the default, never asks one and stops an
  episode at a request it does not have, naming the agent, the step and the
  key. Every call is a line of the episode's `llm_calls.jsonl`, and the
  manifest gains an `llm` section; `episode.json` counts the calls, hits and
  misses. How-to [record and replay LLM
  answers](docs/how-to/record-llm-answers.md).
- `deltasim data fetch`: downloads entries of `data/registry.toml`, or every
  file an experiment's `llm` section uses, resumes an interrupted download
  and checks size and SHA-256, giving sizes in the unit that fits (kB, MB or
  GB). The registry lists Qwen3-1.7B and Qwen3-8B.
- `docker/compose.yaml`: the LLM servers `llm-agent` and `llm-shadow`
  (llama.cpp b13597 on CPU, pinned by digest, as measured by the F3 spike),
  and `llm-agent-cuda` and `llm-shadow-cuda` for an NVIDIA GPU, not tested
  yet. Start them with `docker compose -f docker/compose.yaml up -d --wait
  llm-agent llm-shadow`.
- LLM profiles and Δ from tokens (F3 step 4, `deltasim.decisions`). A
  profile of the new kind `llm` (`configs/profiles/`) ties a model's file
  to a device profile, in a measured mode (t_0, prefill and decode rates,
  and the token ranges they were fitted on) or a theoretical one (a
  roofline from P, S, the device's peak compute and memory bandwidth and
  two efficiencies). An agent entry's `decision_ms` takes a number, as
  before, or `profile` with `llm_profile`, and then Δ of each decision is
  the time of the tokens of its LLM calls on that profile, and
  `decision_ms` in `actions.csv` and `tasks.csv` varies per decision. With
  `runs_on` (`device` or a host of `edge.hosts`) the inference is a job in
  that node's FIFO queue, beside the tasks, from t_dec + d_obs, and its wait
  is part of Δ; a `SetPlacement` decided there is taken by the edge model at
  t_dec + d_obs, with its `t_apply` unchanged; `runs_on: device` gives each
  UE its own instance of a per-task agent. Profiles of Qwen3-1.7B and
  Qwen3-8B on the author's machine, from the spike, on the new device
  profile `ryzen-5-5500` (its base clock, 3.6 GHz, and TDP, 65 W, are AMD's
  specification, as the author gave them; the idle and maximum power stay
  hypotheses, with no power meter), and a theoretical example. A fifth kind
  of source, `{study, where}`, which `deltasim validate` checks against the
  study's JSON file.
- `decisions.csv`: one row per decision of every agent, with its instants,
  queue wait, t_0, prefill, decode, Δ, tokens, cache hits, energy and the
  observation's age. `actions.csv` gains `decision_id`; `summary.csv` gains
  `decisions`, `decision_mean_ms`, `llm_cache_hits` and `llm_cache_misses`;
  `edge_state.csv` gains `inference_utilization` and `inference_energy_j`;
  `episode.json` gains `decisions_outside_fit`; the manifest's `llm` section
  gains the fingerprint of each LLM profile.
- The busy agent (F3 step 5, ADR-0003 decision 2): an agent decides one
  thing at a time, and Δ may be longer than its period. A step whose
  observation reaches the agent while it is still deciding is skipped: the
  agent is not called, the step is a row of `decisions.csv` with status
  `busy` and a reason naming the decision under way, and the first skipped
  step of each agent and episode is a warning on stderr. A task that
  reaches a busy per-task agent waits in its FIFO queue (one per UE with
  `runs_on: device`) and is decided when the agent takes it, at
  max(arrival + d_obs, the end of the agent's last decision), on the
  observation and the edge of its arrival; a task still waiting at the end
  is never decided. The wait is the new column `agent_wait_ms` of
  `decisions.csv`, `actions.csv` and `tasks.csv` (last in the two tables of
  v0.3.0); `summary.csv` gains `skipped_steps` and `invalid_answers`, and
  `TaskResult` gains `agent_wait_ms`.
- The LLM agents (F3 step 6, `deltasim.agents.llm`): `llm-rapp`, an rApp
  that asks an LLM for the LTE/NR split (`action: split`, file
  `llm-rapp-split`) or the target of every UE's tasks (`action: placement`,
  file `llm-rapp-placement`, with the edge on) and sends only what changes;
  and `llm-device`, which asks where each task runs, per task. Each asks one
  question per decision, with a table of the UEs (and of the nodes) as CSV
  and a JSON schema of one value per UE; checks the answer a second time
  (one value per UE, fractions from 0 to 1, targets that exist); and falls
  back to the values in force, or to the device, after an invalid answer.
  The seed of a question comes from the step or the task. They decide with
  `decision_ms: profile` by default: without an `llm_profile` the
  experiment is refused, with `decision_ms: 0` named as the way to the ideal
  agent, and the profile must be of the model the agent asks (other agents
  still default to `decision_ms: 0`). `deltasim validate` prints each LLM
  agent's prompt and shadows. The bases `LlmAgent` and `LlmTaskAgent` are
  for agents of your own. The agents reference, ADR-0003 and the study of
  G3 say what "rApp" means in DeltaSim: the agent's loop (longer than 1 s)
  and where it runs, not its interfaces. Its actions reach ns-3 and the edge
  model directly, with no A1 policy and no xApp in between, so the rApp
  variants measure the cost of a slow decision loop, not an O-RAN
  deployment.
- Prompts (`configs/prompts/`): YAML files with the system and user
  templates, `max_tokens` and the sampling, checked against the fields of
  their agent when the experiment loads. The resolved config holds each
  prompt with the SHA-256 of its file, and the manifest names it. The
  repository's prompts come from the F3 spike, with the sampling Qwen
  suggests for the non-thinking mode, and state the agent's goal in one
  sentence: the lowest latency of every task (scenario B), or the highest
  downlink throughput with the lowest PDCP delay (the split). The rApps'
  tables and the device agent's fields leave out the LTE SINR, which this
  build of ns-O-RAN never measures; the observation keeps the field.
  Reference [prompts](docs/reference/prompts.md).
- Shadows (ADR-0003 decision 1): an LLM agent's entry takes `shadows`, of
  `use: observation` (its model on the true observation when the decision
  takes effect: the step of t_apply, or the edge at t_leave per task) and
  `use: model` (another model on the agent's own question). They never act
  and take no simulated time; their calls are cached and replayed like the
  agent's. The new `shadows.csv` has a row per shadow and decision, with
  both outcomes, whether they agree and their distance; `summary.csv` gains
  `agreement_observation` and `agreement_model`. The validator refuses a
  shadow that would measure nothing.
- `configs/experiments/f3-llm-rapp-split.yaml`: the LLM rApp of gate G3.1 on
  scenario A, every 2 s, on the profile of Qwen3-1.7B on the author's
  machine, with both shadows.
- Scenario B (F3 step 7, `configs/scenarios/scenario-b.yaml`): scenario A's
  ns-3 program for 120 s with a MEC and a cloud host, both Xeon E5645, whose
  link delays are half the 5G RTT past the first three hops measured by Xu et
  al. (IMC '21): 0.123 ms and 1.406 ms. Its five experiments, one per
  variant: `f3-b-rapp-cloud`, `f3-b-rapp-mec` and `f3-b-device`, the LLM
  agents with both shadows, and the baselines `f3-b-fixed-placement` and
  `f3-b-greedy-latency`, with a fixed Δ by `--set` (their headers give gate
  G3's, 17404 and 20645 ms). Its UEs are Raspberry Pi 4 boards, and its
  defaults (6 UEs, 200 m, 1 task/s per UE, the rApp every 2 s) are
  provisional.
- `edge.initial_target`: where a UE's tasks run until an action places them,
  `device` (the default) or a host of `edge.hosts`. The placement rApp's
  values in force start there, and `deltasim validate` prints it when it is
  not `device`.
- LLM profiles `qwen3-1-7b-xeon-e5645` and `qwen3-1-7b-raspberry-pi-4`,
  theoretical, with η calibrated on the author's measurement of Qwen3-1.7B
  on the Ryzen 5 5500 and checked on the measured Qwen3-8B (−9 % prefill,
  +2 % decode). η_B = 0.929 comes from the author's two DDR4-2400 modules in
  dual channel (38.4 GB/s): r_d is 23.2 tokens/s on the Xeon and 9.27 on the
  Raspberry Pi 4. The Xeon's 32 GB/s is Intel ARK's, as the author read it;
  the Pi 4's memory cites Raspberry Pi's product brief. A decision of the
  rApp takes about 17.4 s on the Xeon, and one of the device agent about
  20.6 s on the Raspberry Pi 4 (gate G3).
- Tutorial 04, scenario B from the cache: 30 s of the rApp at the MEC,
  replayed from five recorded answers kept in git
  (`data/cache/tutorial/`, in `data/registry.toml`), with no server and no
  GPU, to the recording's `kpm_sha256`.
- Study `studies/f3-gate`, gate G3 (F3 step 8): the 12 runs of ADR-0003
  (four experiments, seeds 1 to 3), recorded once against llama.cpp's
  servers on CPU and replayed with no server. `gate.py` records and replays
  them, resumable; `analyze.py` checks G3.1 to G3.4, working every decision
  out again from the profiles, the cache and the time model with no code of
  `deltasim`, and `--self-check` finds two planted errors; `figure.py`
  draws each task's wait at the MEC (G3.4). All four checks pass. The
  recorded answers are on Zenodo
  ([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)),
  CC-BY-4.0, as four `.jsonl.gz` files listed in `data/registry.toml`, and
  the four experiments name them in `llm.cache`
  (`data/cache/llm/<experiment>.jsonl.gz`): `deltasim data fetch
  cache/llm/<experiment>.jsonl.gz` downloads one, a run of seeds 1 to 3
  replays it as it is, and a replay or `deltasim validate` of one not yet
  downloaded names that command. To record, give a plain file: `--set
  llm.cache=data/cache/llm/<name>.jsonl`.
- The dependency group `plots` (matplotlib), for `figure.py`:
  `uv run --group plots python studies/f3-gate/figure.py`.
- How-to [reproduce a figure of scenario B from the published
  cache](docs/how-to/reproduce-scenario-b-from-the-cache.md).
- Tests: a fake LLM server that answers an instance of an agent's schema;
  the profiles and links of scenario B against their sources; in ns-3, the
  rApp and the device agent with their shadows, every `f3-b-*` variant with
  the fake server, a decision that finds its node full and waits, and the
  replay of tutorial 04's cache. The pytest marker `llm` is for tests
  against the real servers, outside CI (`uv run pytest -m llm`): a short run
  recorded twice and replayed, the example's rApp, and short runs of the
  rApp at the MEC and of the device agent (in the container).

### Changed
- `deltasim`'s container can write `data/cache/` (`--llm-cache record`); the
  folder is kept in git so that the mount belongs to the user. The Docker
  build context leaves out `data/models/`.
- Two runs of the same config in the same second get distinct folders
  (`-2`, `-3`, ... after the name), since a replay of the LLM cache can take
  less than a second.
- The class attribute `Agent.placement` and the `Placement` enum, which no
  code read, are removed: where an agent runs is the experiment's
  `runs_on` (ADR-0003, decision 4). An agent class that sets `placement`
  still works, as a plain class attribute.
- `deltasim validate` no longer requires an agent's `decision_ms` to be at
  most its `period_ms` (a busy agent skips steps instead). It refuses an
  `obs-delay` of `period_ms` or more for an agent that decides per step on a
  host, whose next step would come before its decision had entered the
  host's queue; a custom degradation that delays the observations that long
  stops the episode.
- A per-task agent with a fixed `decision_ms` decides one task at a time, as
  an LLM agent does: of two tasks that arrive together, the second now waits
  Δ for the first, and `delay_ms` in `actions.csv` and the latency in
  `tasks.csv` include that wait (`agent_wait_ms`). `decision_ms` in
  `tasks.csv` is now `leave_ms − arrival_ms − agent_wait_ms`. Before, every
  decision was independent.
- A per-task agent's `decide(obs)` at a step is a decision only if it
  returns actions or asks an LLM; one that only looks, such as
  `greedy-latency`'s, leaves no row in `decisions.csv`. It is not called at
  the steps while the agent is deciding a task.
- ADR-0001 (decision 5) and ADR-0002 (decisions 3, 4 and 7) note the
  amendments of ADR-0003; the time model and the architecture point to what
  F3 changes. The roadmap gives F3's order of work, its cut list and the
  checks of G3.

### Fixed
- `uv run pytest` after a plain `uv sync`, without the ns3 extra, failed on a
  test of the ns-3 adapter that needs nsoran; it is now skipped there.
- The edge's TCP sockets gave up on a connection after ns-3's 6
  retransmission timeouts in a row. With Linux's minimum retransmission
  timeout of 200 ms (F2), and ns-3 setting the RTO back from its backoff
  whenever a socket sends an empty segment (as a server acknowledging a UE's
  uploads), the 6 ran out 9.2 s after the last new ACK in gate G3: the MEC's
  connection to a UE gave up during a radio outage of scenario B, and the
  run stopped (a lost connection is fatal, so that no task vanishes). They
  now take Linux's 15 (`tcp_retries2`, the attribute
  `ns3::deltasim::EdgeOffload::TcpDataRetries`); runs without such an outage
  are unchanged. The fatal message names the UE and the instant.
- Tutorial 02 and the how-to [add an agent](docs/how-to/add-an-agent.md)
  showed `actions.csv` without its last columns (`task_id`, of 0.3.0, and
  now `decision_id` and `agent_wait_ms`), and tutorial 02 said that the row
  of `summary.csv` ends with the KPM hash; tutorial 01's list of a run's
  files gains `decisions.csv`.

## [0.3.0] - 2026-12-21

DOI: [10.5281/zenodo.25503317](https://doi.org/10.5281/zenodo.25503317).

Phase F2 (edge and offloading): tasks generated at the UEs run on the UE
itself, on a MEC host or in the cloud. ns-3 carries every task and its result
over TCP through EN-DC and pauses when a transfer ends; SimPy runs the tasks
on FIFO nodes, with times and power from hardware profiles in YAML, every
value with its source (a paper, a datasheet or a hypothesis), and the
radio's energy has promotion and tail. Agents place the tasks of each UE
(`SetPlacement`, the policy mode) or decide each task at its arrival
(`PlaceTask`, the per-task mode), seeing the edge in `obs.edge`; a per-task
decision keeps the task on its UE for d_obs + Δ + d_action. Every task is
logged with its latency by part and its energy (`tasks.csv`), every node
with its load (`edge_state.csv`). Gate G2 passed as a functional check
(`studies/f2-gate`): the 408 tasks of 15 runs are recorded with no
inconsistency, and the upload time of offloading rises as the NR SINR falls
(Spearman's ρ from −0.52 to −0.76 per seed), with no rule for it in
DeltaSim. Some uploads stall for seconds at a low SINR; this goes into the
review of scenario A with the advisor. Left out, as F2's cut list allows:
the roofline time model, admission by memory and tasks in the replay
backend. The links to the hosts are test values without a source. ns-O-RAN
and nsoran are not modified.

### Added
- ADR-0002, the edge model and task offloading of F2: event-driven
  co-simulation of ns-3 and SimPy, generic tasks, placement by policy (the
  default) or per task, YAML profiles in a measured and a theoretical mode
  with a source for every value, radio energy with promotion and tail, N hosts
  off by default, one TCP connection per (UE, host), FIFO nodes, the new
  outputs, references in the docs, and result quality as a designed
  extension point only.
- `docs/references.bib`: BibTeX of every reference of the edge model and of
  the models noted for later, each DOI checked against Crossref.
- Study `studies/f2-spike`: a throwaway spike of the ns-3 side of the edge
  model. It checks tasks over TCP through EN-DC, pauses at upload ends with
  the result sent at the instant Python gives, two hosts at once, the uplink
  path in scenario A, the cost of a pause, a persistent connection against
  one per task, and KPMs unchanged with the edge off. Its result is in
  ADR-0002. It found two settings the ns-3 side needs, both without a patch
  to ns-O-RAN: 40 uplink HARQ processes, because ns-O-RAN's NR scheduler runs
  out of them with 20, and explicit RNG streams for the edge's nodes.

- The Python core of the edge model (`deltasim.edge`, step 3 of F2), on
  SimPy 4.1 (a new dependency). It runs on its own; coupling it to ns-3 comes
  next. It has task classes, arrivals (periodic and Poisson, drawn before the
  run from streams keyed by seed, UE and task class), device profiles in a
  measured and a theoretical mode (CMOS or linear power), FIFO nodes with c
  slots whose end is known when a task arrives, a shared SimPy clock in
  integer nanoseconds, node energy, a linear battery, and the UE's radio
  energy with promotion and tail, one timer per (UE, radio).
- Every number in a profile or task class has a source (a DOI with the place
  in the paper, a specification, a hypothesis or a computation); a value
  without one is refused, and inside the repository so is a DOI missing from
  `docs/references.bib`.
- Library: task class `mobilenetv2-224`; six measured device profiles from
  DeepEdgeBench (Jetson Nano with TensorRT, the default UE in tests, and on
  its CPU; Raspberry Pi 4 float32 and int8; Coral Dev Board; Tinker Edge R);
  three Xeon servers from epcAware in the theoretical mode (E5645, the
  default MEC in tests); `example-theoretical`; and radio profiles for LTE
  (Huang et al. 2012) and 5G NR mmWave (Narayanan et al. 2021).
- `deltasim validate` checks profiles and task classes, with clear errors, a
  warning above a profile's power ceiling and a fingerprint of the content.
- `docs/reference/edge-models.md`: every formula, unit and reference of the
  edge model, the profile library, its limits and choices, and the extensions
  designed but not implemented. The file formats are in the configuration
  reference.

- The ns-3 side of the edge model (step 4 of F2). With `--edgeHosts`,
  scenario A builds hosts behind the PGW (rate and one-way delay each), a
  task server on each, and one TCP connection per (UE, host), opened at
  `--edgeConnectAtMs` (500 ms) and kept for the episode. A task's bytes go up
  over EN-DC; its result comes back at the instant Python asks. The
  `ControlBridge` also pauses ns-3 at every upload end and result end and at
  every instant Python asks for (`wake`), with a pause file before each
  pause and a requests file read after it; agents still step on the grid
  only. ns-3 writes `pauses.csv` and `edge_transfers.csv` (bytes, start, end
  and the transport-block bytes each radio carried for the UE). TCP uses
  ns-3's defaults with 1400-byte segments and a minimum retransmission
  timeout of 200 ms, Linux's (`--edgeTcpMinRtoMs`; ns-3's default is RFC
  6298's 1 s). The protocol is in `docs/reference/edge-protocol.md`.
- Python side of the protocol: `deltasim.backends.ns3.edge_protocol`
  (`EdgeSetup`, `EdgeLink`, the pause and request types), checked before
  every write; `Ns3Backend(edge=..., pause_handler=...)` calls the handler at
  every pause and returns to the agents at the grid. The coupling to the
  SimPy edge model and the YAML for hosts come in step 5.
- Integration tests of the edge in ns-3 (`tests/integration/test_edge_ns3.py`).

- The edge in experiments (step 5 of F2, policy mode). An `edge:` section
  names the UEs' device and radio profiles, the hosts to build with their
  profiles, when tasks start and the task streams (task class, periodic or
  Poisson arrivals, UEs); scenarios declare their hosts and links in an
  `edge` block (scenario A: `mec` and `cloud`, test values without a
  source). `deltasim validate` checks it all and prints the hosts, streams and
  the fingerprint of every file; `config.resolved.yaml` keeps a copy of every
  profile and task class used.
- Action `SetPlacement(imsi, target, task_class=None)`: where a UE's tasks run,
  on the device or on a host, for the tasks that arrive strictly after the
  action takes effect. Agent `fixed-placement` (target for every UE, or per
  UE): the baselines all on the device, all on the MEC host, all in the cloud.
- `EdgeCoSim` (`deltasim.edge.cosim`) couples the SimPy edge model to ns-3 at
  every pause: it sends each task at its arrival, runs it on the host when
  its upload ends, sends the result when it is done, and asks ns-3 to wake it
  for the next arrival. After the episode it checks every transfer against
  `edge_transfers.csv` and fails the seed on a mismatch.
- Outputs: `tasks.csv` (one row per task: target, status ok, unfinished or
  refused, the instant of each phase, upload, queue, execution and download
  times that add up to the latency, deadline, bytes per radio, and the UE's
  energy by part after Kumar and Lu, with the host's apart) and
  `edge_state.csv` (per step and node: slots, queue, utilisation, mean tasks
  in the system, energy, state of charge). `summary.csv` gains `tasks`,
  `tasks_ok`, `latency_mean_ms`, `deadline_met_share` and `ue_energy_j`;
  `manifest.json` an `edge` block with the profiles, hosts and fingerprints.
- Example `configs/experiments/f2-fixed-placement.yaml` (a functional check:
  MobileNetV2 tasks at every UE, sent to the MEC host; the device and cloud
  baselines by `--set`), tutorial 03 (tasks at the edge), the how-to
  "Configure the edge", and ns-3 tests (`tests/integration/test_edge_cosim.py`).
- The per-task mode (step 6 of F2, ADR-0002 decision 3). An agent that
  derives from `TaskAgent` answers `decide_task(task, obs)` at every task's
  arrival with `PlaceTask(task_id, target)`, on the newest observation with
  `obs.edge` at that instant. The task waits on its UE until the decision
  reaches it, t_leave = arrival + d_obs + Δ + d_action, and the wait counts
  in its latency; a decision due after the end leaves it unfinished. At most
  one agent per experiment decides per task, only with the edge on
  (`deltasim validate`), and no `SetPlacement` is taken beside it.
- `obs.edge` (`EdgeView`): with the edge on, every observation carries the
  edge at its grid pause: per node, slots, busy slots, queue, backlog (the
  wait a task arriving now would get, exact for a FIFO node), execution time
  of each task class, state of charge and availability; and the tasks
  finished since the previous step, with the parts of their latency. Only
  `obs-delay` applies to it; degrading its fields is designed, not
  implemented.
- Agent `greedy-latency`: Minimum Completion Time per task
  (`braun2001comparison`), with the network's rates estimated as an EWMA of
  the UE's own transfers, as MAUI profiles the network (`cuervo2010maui`),
  and an initial rate that is a hypothesis. Example
  `configs/experiments/f2-greedy-latency.yaml` (Raspberry Pi 4 UEs, FP32; a
  functional check), unit tests, and ns-3 tests
  (`tests/integration/test_per_task_ns3.py`): answering every task at once
  equals the fixed placement down to the KPM files, and a 35 ms decision
  chain holds every task 35 ms on its UE.
- Study `studies/f2-gate`, gate G2 as a functional check: every task sent
  to the MEC host from UEs in cells of 100, 200 and 400 m, five seeds, at a
  light load. `analyze.py` checks that every task is recorded (ids, the parts
  of each latency, energy, one `edge_state.csv` row per node and step,
  Little's law on every node) and pairs each upload with the NR SINR of its
  UE, against a criterion fixed before the runs. Gate G2 passed on
  2026-12-21: 0 problems in 408 tasks; Spearman's ρ between SINR and upload
  time from −0.52 to −0.76 per seed; median upload 175, 237 and 477 ms by
  radius; no line of `deltasim.edge` reads the SINR.
- How-to *Add a hardware profile*: write a profile, validate it, read the
  validator's errors and run an experiment on it.
- ADR-0002: a note that tasks in the replay backend were cut from F2, as
  the roadmap's cut list allows (`deltasim validate` refuses the edge with
  `backend: replay`).

### Changed
- `actions.csv` gains `target` and `task_class`, at the end; for a
  `SetPlacement`, `t_obs_ms` is empty and the edge model fills when it took
  effect.
- `actions.csv` gains `task_id`, at the end: one `PlaceTask` row per task
  with an agent that decides per task. `tasks.csv` gains `leave_ms` and
  `decision_ms`, at the end (the wait for that decision, 0 without one): the
  latency is decision + upload + queue + execution + download, a local
  task's queue counts from `leave_ms`, and `ue_wait_j` from the send.
  `episode.json` gains `task_decisions` and `wall_task_decisions_s`; in
  `steps.csv` the wall time of those decisions moves from `wall_backend_s`
  to `wall_agents_s`.
- `ActionOrigin` (what an action degradation can key its draws on) gains
  `task_id`, for a `PlaceTask`.
- The environment numbers every action of an episode, whatever it goes to,
  and `Backend.step(actions, action_ids=None)` receives the numbers; the ns-3
  backend still numbers actions itself when it gets none.
- Host names cannot start with `ue-`: `edge_state.csv` names the UEs' nodes
  `ue-<imsi>`.
- Scenario A sets 40 NR HARQ processes instead of 20, edge on or off: with
  20, task uploads stop ns-O-RAN's NR scheduler at an assertion (F2 spike).
  Without the edge the KPM files and `outcome.csv` are byte for byte those
  of 20 (seeds 1 and 2). With the edge on, the TCP handshakes at
  `ConnectAt` are traffic on each UE's radio, so the KPMs differ slightly
  from a run without the edge from then on; hosts alone change nothing.
- The ns-3 module needs `libapplications`, `libpoint-to-point` and
  `libinternet` too; rebuild the Docker image after updating.
- ADR-0001 confirmed with the advisor, amended by ADR-0002: no DNN replay
  tables among the large data (decision 3); result quality joins the
  extensions in code, designed only (decision 5).
- Roadmap: G1 reworded to what a functional check shows (the xApp beats the
  50/50 split without degradations; every degradation reaches the agent,
  changes what it does and is logged); passed, with a caveat. F2 row and G2
  follow ADR-0002 (no accuracy, no DNN tables, no `deltasim data fetch` in
  F2); the decisions of the meeting with the advisor, the order and the cuts
  of F2, and a list of models noted for after 1.0 (device temperature, KiBaM
  battery).

### Fixed
- The container command for the tests that need ns-3, given in
  `CONTRIBUTING.md`, failed: the image has neither pytest nor `tests/`. The
  Dockerfile now has a `test` target (the image plus the development
  dependencies, `tests/`, `data/` and `docs/`) and `docker/compose.yaml` a
  `test` service, so `docker compose -f docker/compose.yaml run --rm test
  pytest -m ns3` works as your user. The default target is still the image
  that runs experiments, without the test files.
- The link to the edge models in the `tasks.csv` section of
  `docs/reference/outputs.md` pointed to `docs/explanation/`; the page is in
  `docs/reference/`.

## [0.2.0] - 2026-12-15

DOI: [10.5281/zenodo.25255652](https://doi.org/10.5281/zenodo.25255652).

Phase F1 (control loop): agents act on the network. Each UE's downlink is
split between LTE and NR by typed actions that ns-3 applies at their
simulated instant, after the observation delay, the agent's decision time Δ
and the action delay; agents see typed observations, possibly degraded
(noise, quantization, loss, delay), and every run logs what they saw next to
the truth. A heuristic xApp (`sinr-threshold`) and a replay backend for
writing agents without ns-3 come with it. Gate G1, part 1 passed: an action
sent with 500 ms of delay is applied at its simulated instant (integration
test in ns-3). Part 2 ran as a functional check (`studies/f1-gate`): the
pieces work together and the xApp delivers more than the fixed 50/50 split
on every seed, but at scenario A's default load its advantage does not
shrink with noise on the SINR it reads and shrinks with observation delay
only at 3 s, mostly because it starts acting later. At that load LTE alone
carries the traffic, so the scenario cannot tell degradations apart; this
goes into the review of scenario A, its load and the baseline of G1 with
the advisor, together with ADR-0001. ns-O-RAN and nsoran are not modified.

### Added
- ns-3 module `deltasim` (`ns3/contrib/deltasim`) with the `ControlBridge`:
  it runs the lockstep handshake, applies each action at
  `t_dec + delay` with nanosecond resolution through public ns-O-RAN APIs
  (no patches), and logs every action in `applied.csv`.
- `deltasim doctor` checks that the module is linked, known to CMake, built
  and up to date.
- The module's `OutcomeRecorder` measures every UE's downlink at the receiving
  application (packets, bytes, delay from the send time in each packet). Each
  seed gets an `outcome.csv` per UE and period, and `summary.csv` gains
  `dl_throughput_mbps`, `dl_delay_ms` and `dl_delivery`. Recording does not
  change the simulation (same KPM hashes).
- Each seed gets an `actions.csv`: every action the agents returned, joined
  with when ns-3 applied it, and its delay in parts (`agent_delay_ms`,
  `obs_delay_ms`, `decision_ms`, `action_delay_ms`). A lost, altered,
  mistimed or unexpected action marks the seed as an error
  (`ActionLogError`).
- Typed action `SetLteSplit(imsi, lte_fraction, delay_ms=0)`, checked when
  it is created; agent errors name the agent and the simulated time.
- Built-in agent `fixed-split`: the same LTE/NR split for every UE (0.5 by
  default, the 50/50 baseline), with optional per-UE overrides.
- `Agent.check_params`, so `deltasim validate` reports an agent's bad
  parameters before ns-3 starts; `--set` reaches list items
  (`agents.0.params.lte_fraction=0.7`).
- How-to guide "Add an agent", tested end to end.
- Calibration study of scenario A (`studies/f1-calibration`): fixed splits
  over load x LTE share x seed, and how much room they leave to an
  adaptive agent; scripts and results.
- Built-in agent `sinr-threshold`, the heuristic xApp of F1: a UE's downlink
  goes over LTE (`fallback_lte_fraction`) while its NR SINR is below
  `threshold_db - hysteresis_db`, and back to `lte_fraction` once it is
  above `threshold_db + hysteresis_db`, like 3GPP events A2 and A1. It sends
  an action only when a UE switches. Experiment `f1-sinr-threshold.yaml`;
  reference page `docs/reference/agents.md` for every built-in agent.
- `studies/f1-calibration/sinr.py`: the NR SINR of every report next to what
  the UE received in the next period, over the calibration runs. Above about
  10 dB a UE on the 50/50 split loses practically nothing at the default
  load; the defaults of `sinr-threshold` (10 and 14 dB) come from it.
- Study `studies/f1-gate`, gate G1 part 2 as a functional check: the
  `sinr-threshold` xApp against fixed splits (50/50 and all-LTE) on paired
  seeds, with noise on the NR SINR it reads (`obs-noise`) or late
  observations (`obs-delay`); `sweep.py` takes the seeds, levels, baselines,
  load and xApp parameters, and `analyze.py` writes the paired gaps, the
  check, and the gap once every xApp run has acted. Results of the release
  run in `studies/f1-gate/results`. `studies/README.md` lists the studies.
- Each seed gets an `observations.csv`, the log of what the agents received:
  one row per step and UE, with every typed field as it really was
  (`nr.sinr_db`) and as the agents received it (`delivered.nr.sinr_db`),
  the time of the report they got and d_obs. Written for every run, with or
  without degradations, and kept up to the step where an episode fails.
- `deltasim docs outputs` prints `docs/reference/outputs.md`, generated from
  the data dictionary (`deltasim.outputs.schema`); a test fails when the page
  is out of date.
- Typed observation: `obs.ues[imsi]` holds each UE's newest report (NR SINR,
  RLC buffer, PDCP packets, throughput, delay and LTE share) and
  `obs.cells[cell_id]` each cell's active UEs, in plain units, with `None`
  for "not reported". A field catalog (`deltasim.observation`) says where
  each value comes from and generates `docs/reference/observation.md`; the
  source facts cite ns-O-RAN's code. Raw rows stay in `obs.kpm`. Read-only:
  ns-O-RAN is not changed and the KPM hashes are the same.
- `ue.raw`: every column of a UE's report, as a number in ns-O-RAN's own
  units (unchecked), by source (`ue.raw["cu-up.lte"][...]`). Columns left
  out of the typed fields on purpose are listed in code (`NOT_TYPED`) with
  the reason.
- `deltasim kpm-columns <seed directory>`: every KPM column of a run, the
  values it took and what DeltaSim reads from it.
  `docs/reference/kpm-columns.md` is its output for scenario A (125 columns).
- Replay backend (`backend: replay`, `replay.run: <run directory>`): an
  earlier run's KPM files delivered again, step by step, by the same reader,
  without ns-3 or nsoran (about 0.1 s for a 10 s episode). It is open loop:
  actions are logged, not applied. The loader checks that the recording
  describes the experiment's network (scenario, program, control period,
  ns-3 arguments, seed and length) and says what differs. Any ns-3
  experiment becomes a replay with `--set backend=replay --set
  replay.run=...`.
- Reference recording `data/recordings/scenario-a-noop` (scenario A, seed 1,
  10 s, no actions, 288 KB, CC-BY-4.0) and experiment `replay-a`, so the
  tutorial and CI work offline. A test checks that the recording is intact.
- Tutorial 02 "An agent without ns-3": install with `uv sync`, write an
  agent, develop it on the recording, then measure it in ns-3. Tested end to
  end, including the ns-3 step.
- An integration test (marker `ns3`) records a run with actions and replays
  it: the agents see the same observations at every step and return the
  same actions.
- The image workflow runs a replay inside the image with an agent from a
  mounted `my_agents/` before publishing it.
- Degradations: plugins that change what agents receive, configured in
  `configs/degradations/` and listed in the experiment's `degradations`.
  The environment keeps the true observation and hands agents the degraded
  copy, typed fields only (`obs.kpm` and `ue.raw` are empty under
  degradation, so the truth cannot be read around them). They act by stage,
  measure, encode, transport, whatever their order in the file. Random
  draws are keyed by the episode seed, the degradation's name and the report,
  so levels of a degradation share their draws and results are reproducible.
  Free-form `labels` go to the manifest for the analysis; each degradation's
  counters go to `episode.json`.
- Built-in degradations `obs-noise` (Gaussian noise on any measured UE
  field), `obs-quantization` (a field in steps of fixed size) and `obs-loss`
  (UE reports lost with a fixed probability; the agent keeps the last that
  arrived). Interface for new ones: `ObservationDegradation`, or
  `FieldDegradation` for one numeric field.
- How-to "Add a degradation", tested end to end, and
  `docs/reference/degradations.md`.
- `deltasim validate` prints the degradations in the order they act.
- The time model (`deltasim.timing`, docs/explanation/time-model.md): an
  action takes effect at t_dec + its own delay + d_obs + Δ + d_action, all
  scheduled by ns-3 to the nanosecond. Each agent of an experiment can have
  a decision period (`period_ms`, a multiple of T) and a decision time
  (`decision_ms`, Δ); `deltasim validate` prints them, and the manifest
  lists every agent with them.
- Built-in degradations `obs-delay` (observations reach the agents late;
  sets `obs.age_ms`) and `action-delay` (actions reach the network late).
  Interface for new action degradations: `ActionDegradation`, which gets
  each action and where it comes from (`ActionOrigin`); `check_number` is
  exported for parameter checks. The how-to adds an example (jitter).
- The image workflow also runs a degraded replay inside the image, and a
  1 s ns-3 run that checks every action is applied 200 ms after its
  decision with d_obs 150 ms, Δ 20 ms and d_action 30 ms.
- An integration test (marker `ns3`) runs degradations in a closed loop:
  at level zero the network is the same as without them; with every report
  lost the agent never acts; with d_obs 150 ms, Δ 20 ms and d_action 30 ms
  ns-3 applies each action exactly 200 ms after its decision instant.

### Changed
- `ROADMAP.md` has no fixed dates: phases follow in order, as the work
  allows, and the status is given by release. The README, the Portuguese
  overview and the architecture page describe what 0.2.0 does; the README's
  minimal agent returns `SetLteSplit` actions.
- `docs/reference/outputs.md` is generated: its text moved into
  `deltasim.outputs.schema` (each table's title, introduction, notes and
  column descriptions). The files themselves are unchanged apart from the new
  `observations.csv`; the output schema stays at version 1.
- Runs say which backend made them: `manifest.json` gains `backend`,
  `closed_loop` and `replay` (the recording and the SHA-256 of its config);
  a replay's `episode.json` gains `replay_of` and `actions_not_applied`.
  For a replay, the actions' status is `open_loop`, the `dl_*` columns are
  empty and there is no `outcome.csv`. The config hash of an ns-3 experiment
  is unchanged.
- An agent named `module.path:ClassName` is also looked up in the working
  directory, so `my_agents/` works without `PYTHONPATH`, natively and in
  Docker.
- `docker/compose.yaml` mounts `data/` (read-only), for the recordings.
- The degradation interface designed in F0 is replaced: no `origin` and
  `mechanism` tags in code (labels in the YAML instead), `degrade` instead
  of `apply`, and a declared `stage`.
- `obs.age_ms` is a float (ms), set by `obs-delay`; `actions.csv`'s
  `delay_ms` is now the whole time from t_dec to t_apply (the agent's own
  delay is `agent_delay_ms`), and delays are written without trailing zeros
  (`250`, `0`, `12.5`). `EdgeAgenticEnv` takes observation and action
  degradations and gains `dispatch`; `run_episode` also takes agents with a
  period and decision time (`ScheduledAgent`).
- The field catalog says which fields are whole numbers and their minimum
  (`FieldSpec.integer`, `FieldSpec.minimum`); `deltasim.observation` gains
  `ue_value`, `with_ue_value` and `measured_ue_fields`.
- `fixed-split` finds the UEs in `obs.ues`. The helper
  `deltasim.kpm.imsis_in`, added earlier in this cycle, is removed.
- **Breaking:** `Action(kind, target, value)` is replaced by `SetLteSplit`;
  agents that returned `Action("qos_split", ...)` must return
  `SetLteSplit(imsi, lte_fraction)` (see `docs/how-to/add-an-agent.md`).
  The ns-3 backend rejects any action it cannot apply.
- `Action.t_apply_ms` is replaced by `Action.delay_ms` (relative to the
  decision instant `t_dec = k·T + 5 ms`).
- Scenario A reads `deltasim_actions.csv` (parameter `actionsFileName`)
  instead of ns-O-RAN's `qos_actions.csv` (`controlFileName`), whose
  timestamp column ns-O-RAN ignores.
- `ns3/scripts/build-ns3.sh` re-runs CMake on an existing tree, keeping its
  options, so that a newly linked module is found.

### Fixed
- `deltasim run` of an ns-3 experiment without an ns-3 tree printed a
  traceback after creating an empty run directory. It now writes nothing,
  says how to point to ns-3, and how to replay a recording instead.
- `deltasim digest` accepts a seed directory; given `seed-0001/ns3`, as its
  help suggested, it printed nothing, because the files are one level below.
- Inside the container image, `deltasim doctor` skipped the module check
  (there is no repository copy in `/work`); it now checks the module in the
  ns-3 tree. It also no longer asks to rebuild the module after an edit to
  its README, which a rebuild would never clear.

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

[Unreleased]: https://github.com/eliezerroman/deltasim/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/eliezerroman/deltasim/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/eliezerroman/deltasim/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/eliezerroman/deltasim/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/eliezerroman/deltasim/releases/tag/v0.1.0
