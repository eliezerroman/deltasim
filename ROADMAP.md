# Roadmap

Phases end with a gate: an objective test that must pass before the next phase
starts. Each phase also has a usability criterion checked by someone outside
the project. If a phase runs two weeks late, scope is cut in the order of the
cut list below. Dates are 2026–2027.

| Phase | Dates | Delivers | Gate | Usability criterion |
| --- | --- | --- | --- | --- |
| F0 Foundation | 14 Dec – 15 Jan | repo, scenario A, lockstep env, no-op agent, YAML validation, manifest, Docker images, CI | G0: same seed → same KPMs, other seed → other KPMs; wall time of a 60 s episode recorded | a colleague runs Tutorial 01 from the README alone on a clean machine |
| F1 Control loop | 16 Jan – 13 Feb | ControlBridge (t_apply), typed actions, `applied.csv`, degradations, log schema v1, heuristic xApp, replay backend | G1: an action sent with 500 ms delay is applied at the right simulated instant; xApp beats a fixed 50/50 split and the gap shrinks as observations degrade | someone adds an agent following the how-to in under an hour; the replay tutorial runs without Docker |
| F2 Edge and offloading | 14 Feb – 20 Mar | SimPy edge model, hardware profiles v0, TaskOffloadApp, MEC and cloud hosts, DNN replay tables, `deltasim data fetch` | G2: every task has latency, energy and accuracy; offloading latency rises when SINR falls, with no rule written for it | a new hardware profile is a YAML file, validated with clear errors |
| F3 LLM agents, scenario B | 21 Mar – 24 Apr | inference client + response cache, Δ from tokens and profile, busy agent, LLM rApp, device agent, shadow agent | G3: scenarios A and B run end to end with 3 seeds; a rerun with a full cache reproduces them without the LLM server | someone reproduces a scenario B figure from the published cache without a GPU |
| F4 Scenario C, pilot | 25 Apr – 22 May | negotiation protocol, scenario C, `deltasim sweep`, `deltasim collect`, pilot campaign, power analysis | G4: every hypothesis has an effect estimate with a confidence interval; seeds for the final campaign computed | a sweep starts with one command and resumes after a crash |
| F5 Campaign, release | 23 May – 19 Jun | final campaign, figures from logs, v1.0.0 with DOI | G5: every dissertation figure regenerates with one command from published logs | someone outside regenerates one figure from the published logs |

Status on 2026-12-13: F0 done and released as v0.1.0. Gate G0 passed; the
structural decisions ([ADR-0001](docs/adr/0001-structural-decisions.md)) and
scenario A are accepted provisionally until reviewed with the advisor; the
usability check of F0 is still to be run.

## Cut list (first to go first)

1. Demonstration with the real RIC and handover.
2. RL-trained xApp (the heuristic stays as baseline).
3. Measurement on a real device (literature profiles stay).
4. Fractional factorial design (one-factor sweeps stay).
5. Scenario C reduced to one negotiation round.

Never cut: the lockstep loop, t_apply, the degradation layer, the shadow agent
and the cloud vs edge comparison.
