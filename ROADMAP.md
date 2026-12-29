# Roadmap

DeltaSim grows in phases, in this order. A phase ends with a gate: an
objective test that must pass before the next phase starts. Each phase also
has a usability criterion, checked by someone outside the project. There are
no fixed dates: each phase starts when the one before it is done, at the pace
the work allows. When time runs short, scope is cut in the order of the
[cut list](#cut-list-first-to-go-first).

| Phase | Status | Delivers | Gate | Usability criterion |
| --- | --- | --- | --- | --- |
| F0 Foundation | done, v0.1.0 | repo, scenario A, lockstep env, no-op agent, YAML validation, manifest, Docker images, CI | G0: same seed → same KPMs, other seed → other KPMs; wall time of a 60 s episode recorded | a colleague runs Tutorial 01 from the README alone on a clean machine |
| F1 Control loop | done, v0.2.0 | ControlBridge (t_apply), typed actions, `applied.csv`, degradations, log schema v1, heuristic xApp, replay backend | G1: an action sent with 500 ms delay is applied at the right simulated instant; the heuristic xApp beats a fixed 50/50 split without degradations, and every configured degradation reaches the agent, changes what it does and is recorded in the log | someone adds an agent following the how-to in under an hour; the replay tutorial runs without Docker |
| F2 Edge and offloading | done, v0.3.0 | SimPy edge model (tasks and task classes, FIFO nodes, N hosts such as MEC and cloud), hardware profiles v0 (measured and theoretical, a source for every value), radio energy with promotion and tail, TaskOffloadApp over TCP with event-driven pauses, placement by policy (default) or per task, `tasks.csv` and `edge_state.csv` ([ADR-0002](docs/adr/0002-edge-and-offloading.md)) | G2: every task has its latency by component, energy and node load recorded; offloading latency rises when SINR falls, with no rule written for it | a new hardware profile is a YAML file, validated with clear errors |
| F3 LLM agents, scenario B | in progress | inference client + response cache, Δ from tokens and profile, busy agent, LLM rApp, device agent, shadow agent, scenario B with sourced links to the MEC and the cloud ([ADR-0003](docs/adr/0003-llm-agents-and-scenario-b.md)) | G3: scenarios A and B run end to end with 3 seeds; a rerun with a full cache reproduces them without the LLM server, byte for byte; every decision's Δ matches its tokens and profile; the node's queue shows in Δ | someone reproduces a scenario B figure from the published cache without a GPU |
| F4 Scenario C, pilot | planned | negotiation protocol, scenario C, `deltasim sweep`, `deltasim collect`, pilot campaign, power analysis | G4: every hypothesis has an effect estimate with a confidence interval; seeds for the final campaign computed | a sweep starts with one command and resumes after a crash |
| F5 Campaign, release | planned | final campaign, figures from logs, v1.0.0 with DOI | G5: every dissertation figure regenerates with one command from published logs | someone outside regenerates one figure from the published logs |

## Status (v0.3.0)

- **F0, F1 and F2 are done.** Gate G0 passed in F0. Gate G2 passed in F2, as
  a functional check (below). Gate G1 passed, with a caveat. Part 1: an
  action sent with 500 ms of delay is applied at its simulated instant (an
  integration test in ns-3). Part 2 ran as a functional check, not as an
  experiment, in [studies/f1-gate](studies/f1-gate/README.md): the xApp
  beats the 50/50 split on every seed, and every degradation reaches it,
  changes what it does and is recorded in the log. The caveat: the check ran
  at one load only; the comparison under realistic settings belongs to the
  campaign (F4–F5).
- **G1 was reworded on 2026-12-17.** Its first text also asked that the
  xApp's advantage shrink as observations degrade. That is an experimental
  question: the answer depends on the scenario and its load, and at scenario
  A's default load it is no, because LTE alone carries the traffic there. The
  gates up to F3 check that the pieces work together, so G1 now asks that
  every degradation reach the agent, change what it does and be logged.
- **Meeting with the advisor (2026-12-16):** the usability checks are
  postponed, to be run later by the author; scenarios (scenario A's load, the
  baseline of G1) are evaluated once the simulator can run complete scenarios,
  such as scenario C, and not before; the gates up to F3 are functional
  checks, not experiments. [ADR-0001](docs/adr/0001-structural-decisions.md)
  was confirmed on 2026-12-17, amended by
  [ADR-0002](docs/adr/0002-edge-and-offloading.md).
- **Open, not blocking:** the check of the license with Inova Unicamp
  (ADR-0001, decision 9).
- **F2**, the edge model and task offloading, as decided in ADR-0002, came
  in this order:
  1. these decisions in the repository (ADRs, roadmap, `docs/references.bib`);
  2. a throwaway spike of the ns-3 side: tasks over TCP, event-driven pauses
     and their cost, two hosts in parallel, the uplink path, KPMs unchanged
     with the edge off (done on 2026-12-17:
     [studies/f2-spike](studies/f2-spike/README.md); its result and what the
     ns-3 side must do because of it are in ADR-0002);
  3. the Python core of the edge (tasks, profiles, SimPy nodes, radio energy),
     in parallel with the spike (done: `src/deltasim/edge`, with the models in
     [docs/reference/edge-models.md](docs/reference/edge-models.md));
  4. the ns-3 side: TaskOffloadApp, task server, pauses in the
     `ControlBridge` (done, with the protocol in
     [docs/reference/edge-protocol.md](docs/reference/edge-protocol.md));
  5. the coupling of both and the policy mode (done: `EdgeCoSim`, the
     `edge:` section, `SetPlacement` and `fixed-placement`, `tasks.csv` and
     `edge_state.csv`; [tutorial 03](docs/tutorials/03-edge-offloading.md));
  6. the per-task mode (done: `TaskAgent`, `PlaceTask`, `obs.edge` and
     `greedy-latency`; [agents](docs/reference/agents.md#deciding-per-task));
  7. gate G2 (passed on 2026-12-21, as a functional check:
     [studies/f2-gate](studies/f2-gate/README.md)) and v0.3.0.
- **Gate G2 passed on 2026-12-21**, as a functional check
  ([studies/f2-gate](studies/f2-gate/README.md)): in 15 runs (5 seeds, cells
  of 100, 200 and 400 m), every one of the 408 tasks has its latency by
  part, its energy and its node's load recorded, with no inconsistency; and
  the upload time of offloading rises as the NR SINR falls (Spearman's ρ
  from −0.52 to −0.76 per seed; median upload 175, 237 and 477 ms by
  radius), with no line of the edge model reading the SINR. Some uploads
  stall for seconds at a low SINR; this goes into the review of scenario A
  with the advisor. The usability criterion is checked later, as decided
  on 2026-12-16, with the how-to
  [add a hardware profile](docs/how-to/add-a-hardware-profile.md).
- **F3**, LLM agents and scenario B, as decided in
  [ADR-0003](docs/adr/0003-llm-agents-and-scenario-b.md) on 2026-12-22,
  comes in this order:
  1. these decisions in the repository (ADR-0003, roadmap,
     `docs/references.bib`);
  2. a throwaway spike with a real LLM server (`studies/f3-spike`): the
     server on CPU in compose, the wall time and memory of the candidate
     models, the size of a prompt, record and replay through the cache; the
     models are downloaded from Hugging Face (done on 2026-12-25, in a cloud
     container and on the author's machine:
     [studies/f3-spike](studies/f3-spike/README.md); its result and what PRs
     3 to 6 must do because of it are in ADR-0003);
  3. the inference client and the response cache (done on 2026-12-26:
     `deltasim.llm`, the `llm:` section, `deltasim run --llm-cache`,
     `deltasim data fetch` and the servers in `docker/compose.yaml`;
     [how-to](docs/how-to/record-llm-answers.md));
  4. LLM profiles and Δ from tokens, `runs_on`, inference in the node's
     queue, `decisions.csv` (done on 2026-12-26: `deltasim.decisions`, the
     `llm` profiles in `configs/profiles/`;
     [time model](docs/explanation/time-model.md#the-time-of-an-llm-decision));
  5. the busy agent (done on 2026-12-26: skipped steps in the policy mode,
     a FIFO queue of tasks in the per-task mode, `agent_wait_ms`;
     [time model](docs/explanation/time-model.md#a-busy-agent));
  6. the LLM agents: the LLM rApp, the device agent and the shadow agent in
     its two uses (done on 2026-12-26: `llm-rapp`, `llm-device`, prompts in
     `configs/prompts/`, `shadows.csv`, the example
     `configs/experiments/f3-llm-rapp-split.yaml`;
     [agents](docs/reference/agents.md#llm-agents));
  7. scenario B and tutorial 04 (done on 2026-12-27:
     `configs/scenarios/scenario-b.yaml`, `edge.initial_target`, the LLM
     profiles of the Xeon E5645 and the Raspberry Pi 4, the five
     `configs/experiments/f3-b-*.yaml`, and tutorial 04 from a small cache in
     git, with no GPU and no server;
     [tutorial 04](docs/tutorials/04-scenario-b-from-the-cache.md));
  8. gate G3 and v0.4.0: G3 passed on 2026-12-28, its 12 runs recorded once
     and replayed with no server, with the cache on Zenodo
     ([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608);
     [studies/f3-gate](studies/f3-gate/README.md),
     [how-to](docs/how-to/reproduce-scenario-b-from-the-cache.md)); v0.4.0
     comes next, and its DOI after it.

## Cut list (first to go first)

1. Demonstration with the real RIC and handover.
2. RL-trained xApp (the heuristic stays as baseline).
3. Measurement on a real device (literature profiles stay).
4. Fractional factorial design (one-factor sweeps stay).
5. Scenario C reduced to one negotiation round.

Never cut: the lockstep loop, t_apply, the degradation layer, the shadow agent
and the cloud vs edge comparison.

Within F2, first to go first: the roofline time model (W/(n·f) and measured
tables stay); admission by memory; tasks in the replay backend (replay keeps
the RAN only); the `greedy-latency` agent (the example in the how-to stays).
Never cut in F2: the two placement modes, the two profile modes and the exact
synchronisation of ns-3 and SimPy.

Within F3, first to go first: the theoretical mode of the LLM profile (the
measured mode stays); joules per token in the LLM profile (the node's power
times the inference time stays); inference in the node's queue (the agent
gets a processor of its own); the device agent (the rApp in the cloud and at
the MEC keeps the cloud vs edge comparison). Never cut in F3: the response
cache with its `replay` mode, Δ from tokens and profile, the busy agent, the
shadow agent in its two uses and the cloud vs edge comparison.

## After 1.0

Noted for later, not planned in any phase:

- Device temperature and thermal throttling: under a high load a device heats
  up and lowers its frequency, so its tasks take longer (a HotSpot-style
  thermal model, `skadron2003temperature` and `skadron2004temperature` in
  [docs/references.bib](docs/references.bib)).
- Kinetic battery model (KiBaM, `manwell1993lead`) in place of the linear
  state of charge of F2.
