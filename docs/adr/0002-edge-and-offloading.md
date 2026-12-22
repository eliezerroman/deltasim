# ADR-0002: Edge model and task offloading (F2)

- Status: accepted on 2026-12-17. The result of the F2 spike was added to
  the consequences on 2026-12-17. A note on the replay backend, cut from F2,
  was added on 2026-12-21. Decisions 3, 4 and 7 were amended by
  [ADR-0003](0003-llm-agents-and-scenario-b.md) on 2026-12-22.
- Date: 2026-12-17
- Deciders: Eliezer, advisor

## Context

F2 adds the edge: tasks generated at the UEs run on the device itself, on a
MEC server or in the cloud. Facts checked before deciding:

- ns-3 and Python alternate every T = 100 ms. The `ControlBridge`
  ([ADR-0001](0001-structural-decisions.md), decision 1) runs the handshake
  and applies each action at t_apply = t_dec + agent delay + d_obs + Δ +
  d_action, the time model of F1 ([time model](../explanation/time-model.md)).
- In ns-O-RAN (commit `8c42089`), `McUePdcp::DoTransmitPdcpSdu` sends the
  UE's uplink over NR while the NR connection is active, and over LTE the rest
  of the time (attribute `LteUplink`, false by default). The `SetUeQoS` call
  behind `SetLteSplit` splits the downlink only.
- ns-O-RAN does not implement the release of the RRC connection
  (`LteUeRrc::DoRecvRrcConnectionRelease` is empty): a UE stays connected and
  never returns to idle.
- Scenario A has one remote host behind a 10 ms point-to-point link and only
  downlink UDP traffic. It takes about 6 s of wall time per simulated second
  ([performance](../explanation/performance.md)).
- Computing is modelled in SimPy, which has no network of its own. EdgeSimPy
  (GPL-3.0, fixed Mesa steps, its own network), EdgeCloudSim and iFogSim have
  their own clock and network and do not fit a co-simulation with ns-3;
  EdgeSimPy serves as a catalogue of models and values.
- Meeting with the advisor on 2026-12-16: the evaluation of scenarios and the
  usability tests are postponed; the gates up to F3 are functional checks, not
  experiments.
- Other groups will test tasks we do not know, and there is no device to
  measure: profiles come from papers or from hypotheses. With no inference
  times measured on a server, the MEC uses the theoretical mode; the default
  UE in tests is a Jetson Nano, with values from DeepEdgeBench checked in the
  paper.

## Decisions

1. **Event-driven co-simulation.** ns-3 runs until the first of these
   instants: the next decision of the T grid, the end of any task transfer, or
   an instant Python asked for earlier. At the pause SimPy advances to the
   same instant and returns what to schedule. Rejected: exchanging data on the
   grid only, which is wrong by up to T at every hand-over between the two
   simulators.
2. **Generic task** τ = (D_in, D_out, W, M, t_max), grouped into task classes
   in YAML. W is in cycles (CPU) or FLOP (accelerator); t_max is optional.
   Rejected: a task as a DNN inference with an accuracy.
3. **Placement in two modes.** Per-UE policy (the default): `decide(obs)`
   returns `SetPlacement(imsi, target, task_class=None)`, valid from t_apply
   until the next action. Per task: the agent declares
   `decision_mode = "per_task"` and implements `decide_task(task, obs)`; the
   task leaves at t_arrival + d_obs + Δ_task + d_action. Rejected: only one of
   the two modes.
4. **YAML profiles in two modes.** Measured (a table of time and of power or
   energy per task class) or theoretical (n, f, κ and, optionally, a
   roofline). Every number has a source: a DOI with the place in the paper, a
   datasheet, or `hypothesis`. The validator refuses a value with no source;
   the manifest keeps the hash and the values. The radio profile has
   transfer (α_u, α_d, β), promotion and tail. Promotion and tail are counted
   in Python from the instants of each transfer, because ns-O-RAN keeps the
   UE always connected; this is documented in
   `docs/reference/edge-models.md`. Rejected: values with no source, or the
   theoretical mode only.
5. **N hosts declared in the scenario**, each one an ns-3 node behind the PGW
   with its own link (rate and delay) and a node in SimPy. Off by default;
   when off, no node is created. Rejected: MEC and cloud fixed in the code.
6. **TCP with one persistent connection per (UE, host) pair** and a header
   per task (id and size). The F2 spike compares it with one connection per
   task. Rejected: one connection per task by default (a TCP handshake for
   every task) and UDP (no retransmission).
7. **FIFO queue with c tasks in parallel per node.** In FIFO the end of the
   execution is known on arrival, and the return is scheduled without another
   pause. Processor sharing stays an extension; the rule of decision 1
   already allows it.
8. **Outputs** `tasks.csv` (one row per task) and `edge_state.csv` (one row
   per step T and node), plus an `edge` field in the typed observation, true
   and delivered. All in the data dictionary of log v1.
9. **References in the documentation:** `docs/reference/edge-models.md` with
   the formula, units and DOI of each model; [`docs/references.bib`](../references.bib);
   docstrings cite the BibTeX key.
10. **Result quality (accuracy, for example) is a designed extension point,
    not implemented:** the interface is documented, with no code in F2.

The replay backend keeps working with the edge on: there is no network in
replay, so tasks run only on the device itself, with no offloading.

*Note of 2026-12-21:* tasks in the replay backend were not implemented in F2,
as the third item of F2's cut list in the [roadmap](../../ROADMAP.md) allows.
`deltasim validate` refuses an experiment with an `edge:` section and
`backend: replay` ("the replay backend has no network to carry tasks"), and
replay keeps the RAN only. The paragraph above stays as the design.

## Amendments to ADR-0001

- **Decision 3:** DNN replay tables leave the list of large data. The LLM
  cache and the reference runs stay.
- **Decision 5:** result quality joins the list of extensions in code,
  designed only. Profiles, scenarios and task classes stay validated YAML.

## Consequences

- Easier: any number of hosts and tasks with exact timing; RL agents deciding
  task by task; profiles from papers or from hypotheses, always with their
  source.
- Harder: every extra pause costs wall time; the `ControlBridge` protocol
  grows (events from ns-3, scheduling requests from Python); the C++ module
  grows, still with no patch to ns-O-RAN.
- Spike result ([studies/f2-spike](../../studies/f2-spike/README.md),
  2026-12-17): the decisions stand. Three seeds, 6 s each, functional checks
  only.
  - Tasks go up and come back over TCP through EN-DC.
  - With a pause at each upload end, every result leaves at the instant
    Python gives. Four ways of scheduling the return give the same tasks and
    KPMs: none, the grid alone, events, requested wakes.
  - Two hosts serve tasks at once.
  - Scenario A's uplink goes over NR, and over LTE only while the RRC has the
    UE on LTE.
  - With the edge off, the KPMs are scenario A's.
  - A pause costs about 1 ms of wall time on the spike's machine (debug
    build), so pauses at events are cheap at F2's loads.
  - A connection per task waits for the TCP handshake before its first byte
    (median 14 ms to the MEC, 54 ms to the cloud), so decision 6 stands.
- What the ns-3 side must do because of the spike; none of it patches
  ns-O-RAN:
  - Set `ns3::MmWavePhyMacCommon::NumHarqProcess` to 40. With the default of
    20, ns-O-RAN's NR scheduler runs out of uplink HARQ processes and stops
    at an assertion; from the source, a build without asserts would index
    out of range. 40 leaves scenario A's KPMs unchanged.
  - Build the edge's nodes with explicit RNG streams. With automatic streams,
    the hosts' internet stacks shift the random draws of the scenario, and
    the KPMs change with no task at all.
  - Keep sockets by `Ptr` and close them outside their callbacks. A crash in
    ns-3's TCP (SACK on a closing socket) in the per-task mode went away
    after this; its cause was not isolated.
  - Read the radio of each uplink transfer at the UE's PHY. ns-O-RAN's two
    uplink E2 RLC files get the same traces.
  - Choose TCP's minimum retransmission timeout and write it down: 1 s in
    ns-3 (RFC 6298), 200 ms in Linux. A result lost in a congested downlink
    waits for it.
- Revisit if: the cost of pauses makes the per-task mode impractical;
  scenario A's uplink does not go over NR; the KPMs change with the edge off.
  The spike found none of these.
