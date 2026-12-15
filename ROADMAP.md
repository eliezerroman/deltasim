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
| F1 Control loop | done, v0.2.0 | ControlBridge (t_apply), typed actions, `applied.csv`, degradations, log schema v1, heuristic xApp, replay backend | G1: an action sent with 500 ms delay is applied at the right simulated instant; xApp beats a fixed 50/50 split and the gap shrinks as observations degrade | someone adds an agent following the how-to in under an hour; the replay tutorial runs without Docker |
| F2 Edge and offloading | next | SimPy edge model, hardware profiles v0, TaskOffloadApp, MEC and cloud hosts, DNN replay tables, `deltasim data fetch` | G2: every task has latency, energy and accuracy; offloading latency rises when SINR falls, with no rule written for it | a new hardware profile is a YAML file, validated with clear errors |
| F3 LLM agents, scenario B | planned | inference client + response cache, Δ from tokens and profile, busy agent, LLM rApp, device agent, shadow agent | G3: scenarios A and B run end to end with 3 seeds; a rerun with a full cache reproduces them without the LLM server | someone reproduces a scenario B figure from the published cache without a GPU |
| F4 Scenario C, pilot | planned | negotiation protocol, scenario C, `deltasim sweep`, `deltasim collect`, pilot campaign, power analysis | G4: every hypothesis has an effect estimate with a confidence interval; seeds for the final campaign computed | a sweep starts with one command and resumes after a crash |
| F5 Campaign, release | planned | final campaign, figures from logs, v1.0.0 with DOI | G5: every dissertation figure regenerates with one command from published logs | someone outside regenerates one figure from the published logs |

## Status (v0.2.0)

- **F0 and F1 are done.** Gate G0 passed in F0. Gate G1, part 1 passed (an
  action with 500 ms of delay is applied at its simulated instant; an
  integration test in ns-3). Part 2 ran as a functional check, not as an
  experiment, in [studies/f1-gate](studies/f1-gate/README.md): the pieces
  work together and the xApp beats the 50/50 split on every seed, but at
  scenario A's default load the gap does not shrink as observations degrade,
  because LTE alone carries the traffic there. The comparison under
  realistic settings belongs to the campaign (F4–F5).
- **Open, not blocking:** the usability checks of F0 and F1; the review of
  the structural decisions ([ADR-0001](docs/adr/0001-structural-decisions.md))
  and of scenario A with the advisor, together with scenario A's load and the
  baseline of G1 ([calibration](studies/f1-calibration/README.md)), so that
  degradations make a difference; the f1-gate check then runs again on the
  chosen load. A change agreed then goes into a new ADR and a later release.
- **Next:** F2, the edge model and task offloading.

## Cut list (first to go first)

1. Demonstration with the real RIC and handover.
2. RL-trained xApp (the heuristic stays as baseline).
3. Measurement on a real device (literature profiles stay).
4. Fractional factorial design (one-factor sweeps stay).
5. Scenario C reduced to one negotiation round.

Never cut: the lockstep loop, t_apply, the degradation layer, the shadow agent
and the cloud vs edge comparison.
