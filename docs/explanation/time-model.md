# Time model

When an agent sees the network and when its decision takes effect shape what
the agent can achieve: information that arrives late describes a network that
has moved on, and a decision that takes effect late acts on that network.
DeltaSim models four delays and how often each agent decides. This page
explains how they combine and what they mean for an experiment. The source is
`src/deltasim/timing.py`.

## One decision, in simulated time

Every control period T (100 ms by default), ns-3 writes the KPM reports of
t_k = k·T and pauses at the decision instant t_dec = t_k + 5 ms (ns-O-RAN's
margin for the reports to be written; see
[architecture](architecture.md#one-control-step)).
While ns-3 is paused, the agents decide, so in simulated time no time passes
between the observation and the decision. (With the edge of F2 on, ns-3 also
pauses between decision instants, at edge events; the agents do not step
there. See the [edge protocol](../reference/edge-protocol.md#pauses).)
The time a real system would need
is added to the moment the action takes effect instead. ns-3's
`ControlBridge` applies each action at

```text
t_apply = t_dec + agent delay + d_obs + Δ + d_action
```

| Part | What it is | Set by | Column of `actions.csv` |
| --- | --- | --- | --- |
| agent delay | A delay the agent put on the action itself (`SetLteSplit(..., delay_ms=250)`). | the agent | `agent_delay_ms` |
| d_obs | How late the observation reaches the agents. | `obs-delay` | `obs_delay_ms` |
| Δ | The agent's decision time. | `decision_ms` of the agent in the experiment, or its LLM calls ([below](#the-time-of-an-llm-decision)) | `decision_ms` |
| d_action | How long the action takes to reach the network. | `action-delay` | `action_delay_ms` |

Δ is a fixed number, or, with `decision_ms: profile`, the time of each
decision's LLM calls on the hardware the agent runs on
([below](#the-time-of-an-llm-decision)). Every decision is a row of
`decisions.csv`, and each action carries its decision's `decision_id`.

`delay_ms` in `actions.csv` is their sum, and `t_apply_ms = t_dec_ms +
delay_ms`; `t_applied_ms` is when ns-3 really applied the action. ns-3
schedules it with nanosecond resolution, and the run fails if any action was
scheduled at another time.

An example, with T = 100 ms, d_obs = 150 ms, Δ = 20 ms and d_action = 30 ms:

| Simulated time | What happens |
| --- | --- |
| 100 ms | ns-3 writes the reports of t_1. |
| 105 ms | t_dec: ns-3 pauses; the agent gets the reports of 100 ms, with `obs.age_ms` = 150, and decides. |
| 105 ms + 200 ms = 305 ms | ns-3 applies the action. |

Meanwhile the network kept running: the reports of 200 and 300 ms were
written, and the agent decided on them too, each decision taking effect
200 ms after its own t_dec. The integration test
`tests/integration/test_degradations.py` checks this example in ns-3.

## How often an agent decides

An agent decides on the first observation and then every `period_ms` (a
multiple of T; by default every period). Between its decisions the
observations still pass through the degradations: a report that arrives
while the agent is idle counts as delivered for `obs-loss`. Two agents in
one experiment can have different periods and decision times; the
degradations are shared by all agents.

An agent must finish deciding before its next observation: Δ ≤ `period_ms`.
With a fixed `decision_ms` the validator checks it; with `decision_ms:
profile`, a decision that starts while the agent's previous one is still
running stops the episode, naming both. An agent still busy when the next
observation arrives (which would have to skip or queue it) is not modelled
yet. F3 will model it
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decision 2): a busy
agent skips the steps that arrive meanwhile and then decides on the newest
observation.

## Deciding per task

An agent that decides per task ([agents](../reference/agents.md#deciding-per-task))
is asked at a task's arrival, t_arrival, which is usually between two
decision instants: ns-3 pauses there. The same four delays apply, with the
arrival as t_dec, and the answer takes effect when the task leaves its UE:

```text
t_leave = t_arrival + agent delay + d_obs + Δ + d_action
```

d_obs is the `age_ms` of the newest observation the agents received, the one
the agent decides on. Until t_leave the task waits on its UE, so the decision
chain is part of the task's latency, unlike a `SetPlacement`'s, which only
moves the instant from which the placement holds:

```text
latency = decision + upload + queue + exec + download
```

with decision = t_leave − t_arrival (`decision_ms` in `tasks.csv`). A remote
task is sent at t_leave; a local one joins its UE's queue then, at a pause ns-3
is woken for. The UE's idle energy while waiting for a remote result
(`ue_wait_j`) counts from the send, not during the decision. An example, with
d_obs = 10 ms, Δ = 5 ms and d_action = 20 ms:

| Simulated time | What happens |
| --- | --- |
| 1000 ms | A task arrives at UE 1; ns-3 pauses. The agent decides on the observation of 900 ms (`obs.age_ms` = 10) with `obs.edge` at 1000 ms, and answers `mec`. |
| 1035 ms | t_leave: the task's upload starts. |

The integration test `tests/integration/test_per_task_ns3.py` checks this
example in ns-3: every upload starts 35 ms after its task arrived.

With a fixed `decision_ms`, each decision is independent. Δ is the time to
decide one task, and two tasks that arrive together are decided at once,
each with its own Δ. With `decision_ms: profile`, an agent decides one task
at a time, so two tasks that arrive together at an agent on a host stop the
episode; with `runs_on: device`, each UE has its own instance, and only two
tasks of the same UE do. An agent busy with one task while another waits is
not modelled yet. In F3, tasks will wait for a busy agent in FIFO order
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decision 2).

## The time of an LLM decision

With `decision_ms: profile` and an `llm_profile`
([configuration](../reference/configuration.md#agent-timing)), Δ is worked
out for each decision from the LLM calls the agent made while deciding
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decisions 3 to 5).
The tokens are the `usage` of each cached answer, so Δ is the same on any
machine and in a replay; the times the server measured are logged and never
used. For a decision with calls i = 1, ..., m:

```text
measured:     Δ_inf = m · t_0 + Σ n_in,i / r_p + Σ n_out,i / r_d
theoretical:  Δ_inf = 2 · P · Σ n_in,i / (η_F · F) + S · Σ n_out,i / (η_B · B)
Δ = t_queue + Δ_inf
```

with the values of the [LLM profile](../reference/edge-models.md#llm-profiles).
Each of t_0, prefill and decode is rounded to the nanosecond, and a decision
with no call takes no time.

Where the agent runs (`runs_on`) decides t_queue:

| `runs_on` | The inference | t_queue | Its energy |
| --- | --- | --- | --- |
| none | runs on no node | 0 | only in `decisions.csv` |
| a host, such as `mec` | is a job in the host's FIFO queue, beside the tasks | the wait for a slot | the host's, in `edge_state.csv` too |
| `device` | is a job in the queue of the task's UE; each UE has its own instance of the agent | the wait for the UE's slot | the UE's, from its battery |

The job enters the queue at t_enter = t_dec + d_obs, when the observation
reaches the agent. With d_obs > 0 that is after t_dec: ns-3 is woken at
t_enter, the job is queued there, and the decision's actions are sent from
that pause. Their t_apply is the same formula as above, so only the queue
sees the difference: a task that reaches the node between t_dec and t_enter
gets its slot before the inference. A `SetLteSplit` decided this way stops
the episode, because ns-3 takes a step's splits only at that step's pause;
give an agent that splits traffic no `runs_on`, or d_obs = 0.

An example, with the MEC of 2 slots, d_obs = 30 ms, a decision of 200 tokens
in and 20 out on a profile with r_p = 10 000 and r_d = 1 000 tokens/s
(Δ_inf = 40 ms), and two tasks of 20.8 ms that reach the MEC at 1030 ms:

| Simulated time | What happens |
| --- | --- |
| 1005 ms | t_dec of step 10: the agent decides on the reports of 1000 ms. |
| 1030 ms | The two tasks reach the MEC and take both slots. |
| 1035 ms | t_enter: ns-3 is woken; the inference waits for a slot. |
| 1050.8 ms | A slot frees; the inference starts (t_queue = 15.8 ms). |
| 1090.8 ms | The inference ends: Δ = 55.8 ms. |
| 1090.8 ms | t_apply = 1005 + 30 + 55.8 ms. |

`decisions.csv` has the parts (`queue_ms`, `t0_ms`, `prefill_ms`,
`decode_ms`), the tokens, the energy, and `obs_age_ms`, the age of the
observation when the decision ends. The unit test
`tests/unit/test_decisions.py` checks this example, and the other cases of
this section.

## What the agent knows

The agent sees `obs.age_ms` = d_obs, so it knows how old its information is.
For a UE report the age is `obs.t_ms - ue.t_ms + obs.age_ms`: older still if
the report was lost and an earlier one kept. The agent does not see d_action,
which belongs to the way back.

## What only the sum changes

For the network, only the total delay matters. An observation delay of 50 ms
and an action delay of 50 ms move every action to the same instant, so for an
agent that ignores `obs.age_ms` they give the same result. They differ in what
the agent can know and react to, which is why they are separate parts. An
analysis that compares them needs an agent that uses the age.

## Why the observation is not held back

Another way to model d_obs is to hand the agent, at t_k, the report of
t_k − d_obs and apply its action at once. That only works for delays that are
whole multiples of T: a delay of 50 ms would deliver information 100 ms old.
Shifting the instant the action takes effect works for any delay, to the
nanosecond, and gives the same network as holding the observation back
whenever both are possible.

## Not modelled yet

- Delays that vary (jitter) or follow a distribution: the built-in delays
  are fixed. A degradation can draw a delay with its keyed draws
  ([add a degradation](../how-to/add-a-degradation.md)).
- Lost actions.
- Different observation or action delays per agent.
- An agent that is still deciding when its next observation arrives, or,
  per task, when the next task arrives (a queue of decisions); planned for
  F3 in [ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decision 2.
