# Agents (reference)

<!-- docs-test: image -->

An agent turns observations into actions: at every control step it reads
`obs` ([observation reference](observation.md)) and returns zero or more
actions. With the edge on, an agent can instead decide where each task runs
when it arrives ([deciding per task](#deciding-per-task)). Source of truth: `src/deltasim/agents/`. Configure agents in the
experiment's `agents` list ([configuration](configuration.md)), say when
they decide with `period_ms` and `decision_ms`
([time model](../explanation/time-model.md)), and write your own with
[Add an agent](../how-to/add-an-agent.md).

## Built-in agents

Each has a file in `configs/agents/` with the same name, to use as `ref` and
override with `params`.

| `kind` | Params | What it does |
| --- | --- | --- |
| `noop` | none | Never acts. The F0 baseline, used to check the loop. |
| `fixed-split` | `lte_fraction` (0 to 1, default 0.5), `per_ue` (`{imsi: fraction}`) | Sets each UE's LTE/NR split the first time it sees the UE, and never again. At 0.5, ns-3's own default, it is the 50/50 baseline: the same network as `noop`. |
| `sinr-threshold` | `threshold_db` (default 12), `hysteresis_db` (≥ 0, default 2), `lte_fraction` (0 to 1, default 0.5), `fallback_lte_fraction` (0 to 1, default 1.0) | Sends a UE's downlink over LTE while its NR SINR is low, and back to the normal split once it recovers. Below. |
| `fixed-placement` | `target` (`device` or a host of `edge.hosts`, default `device`), `per_ue` (`{imsi: target}`) | With the edge on: sets where each UE's tasks run the first time it sees the UE, and never again. With `device`, `mec` and `cloud` it gives the three baselines of the policy mode. |
| `greedy-latency` | `initial_rate_mbps` (> 0, default 50, a hypothesis), `alpha` (0 to 1, default 0.5) | With the edge on, per task: sends each task where its estimated completion time is smallest (Minimum Completion Time). [Below](#greedy-latency). |
| `llm-rapp` | `action` (`split` or `placement`), `model` (a name of `llm.models`), `prompt` (a file of `configs/prompts/`) | An rApp that asks an LLM, at every decision, for the LTE/NR split (`split`) or the target (`placement`, with the edge on) of every UE, and sends what changes. Files `llm-rapp-split` and `llm-rapp-placement`. [Below](#llm-agents). |
| `llm-device` | `model`, `prompt` | With the edge on, per task: asks an LLM where the task runs. [Below](#llm-agents). |

Ready-made experiments: `f0-noop.yaml`, `f1-fixed-split.yaml`,
`f1-sinr-threshold.yaml`, `f2-fixed-placement.yaml`, `f2-greedy-latency.yaml`
and `f3-llm-rapp-split.yaml` in `configs/experiments/`.

## Actions

Defined in `deltasim.types`. Each takes effect at t_apply = t_dec + its
`delay_ms`, plus the delays the [time model](../explanation/time-model.md) adds;
`actions.csv` records every one ([outputs](outputs.md#actionscsv--one-row-per-action)).
The environment numbers the actions of an episode 1, 2, ... and sends each
`SetLteSplit` to ns-3 and each `SetPlacement` and `PlaceTask` to the edge
model, under that number.

| Action | Fields | Goes to | Effect |
| --- | --- | --- | --- |
| `SetLteSplit` | `imsi`, `lte_fraction` (0 to 1) | ns-3 (`ControlBridge`) | Share of the UE's downlink packets sent over LTE, at the eNB's PDCP. 0.5 is ns-3's default. |
| `SetPlacement` | `imsi`, `target` (`device` or a host), `task_class` (default `None`: all) | the edge model | Where the UE's tasks (of that class) run. It holds for the tasks that arrive strictly after t_apply; a task already on its way keeps its target. Before any `SetPlacement` every task runs on `edge.initial_target` (the device by default), and when several match a task, the one applied last wins. Needs the edge on. |
| `PlaceTask` | `task_id`, `target` (`device` or a host) | the edge model | Where one task runs: the answer of `decide_task`, never returned by `decide` ([below](#deciding-per-task)). The task leaves its UE at t_apply. |

The runner checks each action against the episode before sending it: the IMSI
exists, and for `SetPlacement` the target is `device` or a host of
`edge.hosts` and the task class is one of `edge.tasks`. A wrong value stops
the episode with an error naming the agent.

## Deciding per task

The second placement mode of [ADR-0002](../adr/0002-edge-and-offloading.md)
(decision 3). An agent that derives from `TaskAgent` (`deltasim.agents`) is
asked at every task's arrival:

```python
from deltasim.agents import TaskAgent
from deltasim.types import PlaceTask


class ShortQueue(TaskAgent):
    def decide_task(self, task, obs):  # task: TaskView; obs.edge: the edge now
        mec = obs.edge.nodes["mec"]
        return PlaceTask(task.task_id, "mec" if mec.backlog_ms < 50 else "device")
```

- **What it sees.** `task` (`TaskView`): `task_id`, `imsi`, `task_class`,
  `d_in_bytes`, `d_out_bytes`, `deadline_ms` (`None` without one) and
  `arrival_ms`. `obs`: the newest observation the agents received at the
  task's arrival, with `obs.edge` replaced by the edge at that instant
  ([observation](observation.md#the-edge-obsedge)), even if the agent takes
  the task later. Before the first observation, an empty one at t = 0.
- **One at a time.** The agent decides one task at a time, with a fixed
  `decision_ms` too ([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md),
  decision 2). The task reaches the agent at t_arrival + d_obs; if the agent
  is still deciding another, the task waits in its FIFO queue, and the agent
  takes it when free, at t_take = max(t_arrival + d_obs, t_free).
  `decide_task` is called then, at t_take: a task still waiting at the end
  of the episode is never decided, costs no LLM call and has no row in
  `decisions.csv`. Tasks that arrive at the same instant are taken in
  `task_id` order. An agent with Δ = 0 is never busy, so no task waits.
- **When the task leaves.** It waits on its UE until the decision reaches
  it: t_leave = t_arrival + d_obs + agent wait + Δ + d_action, plus the
  `PlaceTask`'s own `delay_ms`. d_obs is the observation's `age_ms`, the
  agent wait t_take − (t_arrival + d_obs), Δ the agent's `decision_ms` and
  d_action what the action degradations add
  ([time model](../explanation/time-model.md#a-busy-agent)). A remote task
  is sent at t_leave; a local one joins its UE's queue then. The wait is part
  of the task's latency (`agent_wait_ms` and `decision_ms` in `tasks.csv`); a
  decision due at or after the end of the episode leaves the task unfinished
  on its UE.
- **On every UE.** With `runs_on: device`, each UE that has tasks gets its
  own instance of the agent class, deciding only that UE's tasks, its
  inference queued on that UE, with its own queue of tasks: a UE's tasks
  never wait for another UE's. It decides only per task: `decide(obs)` is
  not called at the steps, since no instance is the network's. Each
  instance is reset with a seed derived from
  the episode's seed and its name, `<agent>/ue-<imsi>` (SHA-256, as a
  degradation's seed, kept below 2³¹): instances draw apart from each
  other, and the same in every run.
- **Checks.** The answer must be a `PlaceTask` for the same `task_id`, with
  `device` or a host of `edge.hosts` as target; anything else stops the
  episode with an error naming the agent, the task and the instant.
- **With other agents.** At most one agent of an experiment decides per task,
  and only with an `edge:` section (`deltasim validate` says so). The other
  agents still act on the network at every step, but none may send a
  `SetPlacement`: the episode stops with an error naming both agents.
  `decide(obs)` is still called at every step of the agent's period, except
  with `runs_on: device` and while the agent is deciding a task; it returns
  nothing unless the agent overrides it. A call that returns no action and
  asks no LLM, as `greedy-latency`'s, which only learns from the
  observation, is not a decision: it takes no time and has no row in
  `decisions.csv`. One that does is, and keeps the agent busy like a task.

`actions.csv` has one `PlaceTask` row per task, with its `task_id`, its
delays and when it applied (t_dec is the arrival, t_applied the departure),
and `episode.json` how many decisions were made and their wall time
([outputs](outputs.md)).

## LLM servers

An experiment with an [`llm:` section](configuration.md#llm) gives every
agent the run's LLM servers as `self.llm` (`deltasim.llm.AgentLlm`), set
before each episode (`Agent.use_llm`, which an agent may override). Without
the section, `self.llm` raises an error naming the agent. The
[LLM agents](#llm-agents) are built on it; an agent of your own can call it
directly:

```python
from deltasim.agents import Agent
from deltasim.types import SetLteSplit


class AskTheModel(Agent):
    def reset(self, seed):
        self.seed, self.k = seed, 0

    def decide(self, obs):
        self.k += 1
        answer = self.llm.chat(
            "qwen3-1.7b",  # a name of llm.models
            [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
            seed=self.seed * 100_000 + self.k,  # the same in a replay
            max_tokens=64,
            schema={
                "type": "object",
                "properties": {"lte": {"type": "number"}},
                "required": ["lte"],
            },
            sampling={"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0},
            extra={"chat_template_kwargs": {"enable_thinking": False}},
        )
        if answer.invalid:  # "length" or "json": no retry
            return []
        return [SetLteSplit(imsi, min(max(answer.data["lte"], 0), 1)) for imsi in obs.ues]
```

- **What `chat` sends.** `POST /v1/chat/completions` with `model`,
  `messages`, `seed`, `max_tokens`, `cache_prompt: false`, the `sampling`
  values, the `extra` fields and, with `schema`, a `response_format` of type
  `json_schema`. Every field is part of the cache key, so a request repeated
  in a replay finds its answer. `cache_prompt: false` stops llama.cpp's
  server from reusing the prompt of the previous request, which can change
  the answer: an answer then depends on its request alone.
- **What it returns.** `LlmAnswer`: `content`; `data`, the content read as
  JSON when a schema was asked; `invalid`, `length` (cut by the token limit)
  or `json` (not JSON), else `None`; `finish_reason`; `usage` as the server
  sent it, with `prompt_tokens` and `completion_tokens`; `from_cache`; and the
  whole `response`.
- **Invalid answers.** Not asked again ([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md),
  decision 7): the agent falls back, for example to no action. What the
  schema cannot say (a target that does not exist, a value out of range) is
  for the agent to check: `chat(..., check=f)` calls `f(data)` on valid JSON,
  and a text it returns is the answer's `invalid`, written so in
  `llm_calls.jsonl`.
- **Errors.** In a replay, a request the cache lacks stops the episode with a
  `CacheMiss` naming the agent, the step and the key. In a recording, a
  server that fails stops it with an `LlmServerError`; the answers recorded
  so far stay in the cache.
- **Logged.** Every call is a line of the episode's `llm_calls.jsonl`
  ([outputs](outputs.md#llm_callsjsonl--one-line-per-llm-call)).
- **Δ from the tokens.** With `decision_ms: profile` and an `llm_profile`
  ([configuration](configuration.md#agent-timing)), the calls an agent
  makes while deciding are its decision's: their `usage` gives Δ on the
  profile's hardware ([time model](../explanation/time-model.md#the-time-of-an-llm-decision)).
  Every call must ask the profile's model, and its answer must carry
  `usage`; the episode stops otherwise. A decision with no call takes no
  time. Each decision is a row of `decisions.csv`
  ([outputs](outputs.md#decisionscsv--one-row-per-decision)), whatever the
  agent's `decision_ms`.
- **Busy.** An agent is busy while it decides, and Δ may be longer than its
  period. A step that comes meanwhile is skipped: the agent is not called,
  asks nothing, and the step is a row of `decisions.csv` with status `busy`
  ([time model](../explanation/time-model.md#a-busy-agent)). An agent that
  decides per task queues the tasks instead
  ([deciding per task](#deciding-per-task)).

## LLM agents

Agents that ask a model of `llm.models` at every decision
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md)). Each needs an
[`llm:` section](configuration.md#llm), and decides with
`decision_ms: profile` unless told otherwise: its `llm_profile` gives Δ from
the tokens of its calls ([agent timing](configuration.md#agent-timing)).
Without a profile the experiment is refused; `decision_ms: 0` gives the
ideal agent, which decides in no time.

| File | `kind` | Decides | Fields of its prompt |
| --- | --- | --- | --- |
| `llm-rapp-split` | `llm-rapp`, `action: split` | at its steps, the LTE fraction of every UE (`SetLteSplit`) | `t_ms`, `ue_table` |
| `llm-rapp-placement` | `llm-rapp`, `action: placement` | at its steps, the target of every UE's tasks (`SetPlacement`); needs the edge | `t_ms`, `ue_table`, `node_table` |
| `llm-device` | `llm-device` | per task, where it runs (`PlaceTask`); needs the edge | `t_ms`, `task_id`, `task_class`, `d_in_bytes`, `d_out_bytes`, `deadline`, `nr_sinr_db`, `pdcp_mbps`, `node_table` |

Each prompt is a file of `configs/prompts/` named by `params.prompt`; the
[prompts reference](prompts.md) gives its format and what each field holds.

**What "rApp" means here.** In DeltaSim, "rApp" names the agent's control
loop (longer than 1 s, as in the non-RT RIC) and where it runs (the cloud or
the MEC), not its interfaces. Its actions reach ns-3 and the edge model
directly, at t_apply. In O-RAN, an rApp would state a policy over A1, an
xApp in the near-RT RIC would enforce it over E2, and where a UE's tasks run
would be a decision of the edge's orchestration, outside the RAN. Those
steps are left out ([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md),
what PR 8 settled); their delay can be given as the action's `delay_ms`. The
rApp variants measure the cost of a slow decision loop, not an O-RAN
deployment.

### A decision

1. **The question.** The agent fills its prompt's fields from the
   observation: the rApp writes a table of the UEs as CSV, one row per UE by
   IMSI, with the value in force (the split it last sent, 0.5 before; or the
   target, `edge.initial_target` before, the device by default); with the
   edge, a table of the nodes. With no UE
   to decide for, or the edge not yet reported, it asks nothing and the
   decision takes no time.
2. **The schema.** The answer must be JSON with one list of one value per UE
   (`lte_fraction`, numbers from 0 to 1; or `target`, one of `device` and the
   hosts), or for a task one `target`. llama.cpp's server constrains the
   answer to the schema.
3. **The second check.** The agent checks again what the schema cannot
   guarantee: one value per UE, each a fraction between 0 and 1, each target
   a node. The reason of a failed check is the answer's `invalid`, as are
   `length` (cut by `max_tokens`) and `json`.
4. **The outcome.** A valid answer gives the value of every UE; an invalid
   one falls back to the values in force (the rApp changes nothing) or to the
   device (`llm-device`), and is not asked again (decision 7).
5. **The actions.** The rApp sends only the values that change from those in
   force; `llm-device` places the task.

The seed of each question comes from the episode's seed and the agent's name,
with the step (`k-<step>`) or the task (`task-<id>`): the same question gets
the same seed in a replay, whatever came before it, and with any
`decision_ms`. Thinking is off in every request (the non-thinking mode of
Qwen3).

### Shadows

A shadow asks the agent's question again and never acts: it measures how the
answer depends on when the agent observed, or on the model
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decision 1). List them
on the agent's entry:

```yaml
agents:
  - ref: llm-rapp-split
    llm_profile: qwen3-1-7b-ryzen-5-5500
    shadows:
      - {use: observation}               # the agent's model, on the truth when it takes effect
      - {use: model, model: qwen3-8b}    # another model, on the agent's observation
```

- **`use: observation`** asks the agent's model on the true observation (no
  degradation) at the instant the decision takes effect, t_apply: on the
  grid, the observation of step ⌊(t_apply − 5 ms) / T⌋, the last decision
  instant at or before it; per task, the edge at t_leave, a pause ns-3 is
  woken for. Its answer is what the agent would have answered had it decided
  without cost on what holds when its decision lands. A decision that takes
  effect at or after the end of the episode has nothing to compare
  (`episode_ended`).
- **`use: model`** asks another model of `llm.models` the agent's own
  question, at once.

Each shadow is named `<agent>/<use>`, the `agent` of its lines in
`llm_calls.jsonl`; its calls are cached and replayed like the agent's, and
take no simulated time. Every decision that asked is a row per shadow of
[`shadows.csv`](outputs.md#shadowscsv--one-row-per-shadow-and-decision),
with both outcomes after the fallback, whether they agree and their
distance: the mean absolute difference of the splits, or the share of UEs
(or the task) whose target differs. The summary gives the share of
agreement of each use. The validator refuses a shadow that would measure
nothing: on an agent that asks no LLM, a second shadow of the same use, a
`use: model` with the agent's own model, or a `use: observation` with
another model (that is `use: combined`, designed but not implemented).

### Try it

```bash
uv run deltasim validate configs/experiments/f3-llm-rapp-split.yaml
```

Running it needs the answers of both models: record them once with the LLM
servers running, then every run replays them
([record LLM answers](../how-to/record-llm-answers.md)).

### Writing an LLM agent

Subclass `deltasim.agents.LlmAgent` (at steps) or `LlmTaskAgent` (per task)
and give `prompt_fields`, the fields your prompts may use, and:

- `question(obs, context)` (`question(obs, task)` per task): a `Question`
  from `make_question(key, fields, schema, context, order)`, or None to ask
  nothing. `context` is what the agent holds when it asks (by default the
  step; the rApp's policy in force), kept for the fallback and the shadows.
- `problem(question, data)`: the second check, a reason or None.
- `read(question, data)` and `fallback(question)`: the outcome, a
  JSON-compatible value.
- `actions(question, outcome)` (at steps only): the actions to send.
- `distance(a, b)`: between two outcomes, 0 when they agree.

The base class asks, logs and checks; its shadows come with it.

### Limits

- The prompts are the spike's, tried on scenario A with 6 UEs. Their effect
  on the decisions is a result of F3, not a property of DeltaSim.
- One question per decision: the agent does not ask again after an invalid
  answer (decision 7), and does not keep a history of past answers.
- The model shadow asks at once, whether or not the agent's decision lands
  before the end of the episode.

## greedy-latency

A greedy heuristic per task, the Minimum Completion Time rule (MCT) of the
mapping heuristics compared by Braun et al. (`braun2001comparison`): each
task goes where it is expected to finish first, without looking ahead.

### The rule

At each arrival the agent estimates the task's completion time on every
target and picks the smallest:

| Target | Estimated completion time |
| --- | --- |
| `device` | `backlog_ms + exec_ms` of the UE's node |
| host h | `max(upload, backlog_ms of h) + exec_ms of h + download` |

`backlog_ms` and `exec_ms` come from `obs.edge`, exact at the arrival. On a
host the task's queue drains while it uploads, hence the max. The transfer
times are 8 · bytes / rate, with one rate per UE, host and direction,
estimated from the UE's own transfers, as MAUI profiles the network from the
transfers it makes (`cuervo2010maui`): an exponentially weighted moving
average (EWMA) of the rate each finished task showed, 8 · `d_in_bytes` /
`upload_ms` up and 8 · `d_out_bytes` / `download_ms` down, with weight
`alpha` on the newest. The first transfer replaces the initial rate,
`initial_rate_mbps`, a hypothesis. Ties go to the device, then to the hosts
in name order, and a node that is not available is never chosen.

### Try it

`f2-greedy-latency.yaml` runs it on scenario A with Raspberry Pi 4 UEs
running MobileNetV2 in FP32, 193 ms per task on the UE: slow enough for a
host to pay off when the network is fast.

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f2-greedy-latency.yaml
```

With seed 1, 36 of the 54 tasks finished (14 in the cloud, 11 on the MEC
host, 11 on the UEs), with a mean latency of 790 ms; running every task on
its UE finishes 53 in 273 ms. The estimates arrive only with the results:
until a UE's first result comes back, about half a second later, both hosts
look faster than the UE (24 ms of upload at 50 Mbit/s, against 193 ms of
execution), and the six UEs offloading together fill the uplink.
The commands that count the placements and run the comparison are in
[configure the edge](../how-to/configure-the-edge.md#one-task-at-a-time).

### Limits

- **Greedy.** It ignores the tasks that will reach a host before this one,
  and its own wait for the decision.
- **Latency only.** Energy and deadlines play no part.
- **Stale estimates.** A host it stops choosing keeps its last estimate: a
  network that got better is not seen again. The initial rate decides which
  hosts it tries first.

## sinr-threshold

A threshold heuristic of the kind a near-RT RIC xApp runs: one rule per UE,
on one measurement, with no model of the network.

### The rule

For every UE, the agent remembers whether its NR link is good or weak, and
compares each new report of the UE's NR SINR (`ue.nr.sinr_db`) with a band
around `threshold_db`:

| The UE's NR is | and its NR SINR is | then the UE becomes | and the agent sends |
| --- | --- | --- | --- |
| good | below `threshold_db - hysteresis_db` | weak | `SetLteSplit(imsi, fallback_lte_fraction)` |
| weak | above `threshold_db + hysteresis_db` | good | `SetLteSplit(imsi, lte_fraction)` |
| either | inside the band, or not reported | unchanged | nothing |

With the defaults, NR is weak below 10 dB and good again above 14 dB; a weak
UE sends everything over LTE, a good one splits 50/50. The band is the
hysteresis of 3GPP measurement events: leaving it downwards is event A2's
entering condition (Ms + Hys < Thresh) and upwards event A1's (Ms - Hys >
Thresh), TS 38.331, 5.5.4.2 and 5.5.4.3. A SINR that hovers around the
threshold therefore does not switch the UE at every report. There is no
time-to-trigger: the first report outside the band switches.

The first time it sees a UE the agent sends its split, as `fixed-split`
does: the fallback if its NR is already weak, the normal split otherwise.
After that it sends an action only when a UE changes state, so
`actions.csv` lists exactly the switches.

With `threshold_db` so low that no UE is ever weak, the agent sends the same
actions as `fixed-split` and the network is the same, KPM hash included
(`tests/integration/test_sinr_threshold.py`).

### Try it

On the recording, in a second ([tutorial 02](../tutorials/02-agent-without-ns3.md)):

```bash
uv run deltasim run configs/experiments/f1-sinr-threshold.yaml --set backend=replay --set replay.run=data/recordings/scenario-a-noop
```

```bash
d=$(ls -td runs/f1-sinr-threshold/*/ | head -1); cut -d, -f2,5,6,16 "$d"seed-0001/actions.csv | sed -n '1p;8,12p'
```

```text
k,imsi,lte_fraction,status
26,5,1.0,open_loop
32,4,1.0,open_loop
40,4,0.5,open_loop
40,5,0.5,open_loop
42,5,1.0,open_loop
```

At step 26 the NR SINR of UE 5 fell below 10 dB and the agent moved it to
LTE; at step 40 it was above 14 dB and went back to 50/50. In all, 17
actions: one per UE at the first step, then 11 switches. Without the band
(`--set agents.0.params.hysteresis_db=0`) the agent sends 39; with noise of
3 dB on the SINR it sees (`--set 'degradations=[{ref: obs-noise, params:
{field: nr.sinr_db, sigma: 3}}]'`), 37.

In ns-3, where every switch changes the network:

```bash
uv run deltasim run configs/experiments/f1-sinr-threshold.yaml
```

### Choosing the threshold

The defaults come from scenario A at its default load (61 Mb/s): with the
50/50 split, a UE whose NR SINR is above about 10 dB receives practically
every packet in the next period; between 5 and 10 dB it loses packets in half
of the periods, below 5 dB in almost all
([the study](../../studies/f1-calibration/README.md#nr-sinr-as-a-signal),
tables in `studies/f1-calibration/results/sinr.md`).

Where the losses start depends on how much traffic NR carries: around 25 dB
with everything over NR, 15 to 20 dB at 50/50 under 92 Mb/s. A threshold is
right for one scenario, one load and one normal split; choose it again when
any of them changes. `studies/f1-calibration/sinr.py` computes the same
tables from your own runs of the calibration sweep.

### Under degradations

The agent decides on what it receives, so every degradation reaches it:

- **Noise** on `nr.sinr_db` (`obs-noise`) makes it switch when it should
  not, and miss switches it should make. Noise much smaller than the band
  (4 dB wide by default) is mostly absorbed.
- **Quantization** (`obs-quantization`) moves the SINR it compares with the
  band by up to half a step.
- **Lost reports** (`obs-loss`): it judges the last report that arrived, so
  it reacts when the next one gets through. The same report seen again never
  triggers twice.
- **Delays** (`obs-delay`, `decision_ms`, `action-delay`) and a longer
  `period_ms`: each switch takes effect later, while the UE keeps losing
  packets on a weak NR link.

What noise and delay cost, against fixed splits on the same seeds, is
measured in [studies/f1-gate](../../studies/f1-gate/README.md) (gate G1): at
scenario A's default load, little, because the fallback (all LTE) is also the
best fixed split there. What the agent received at each step, next to the truth, is in
`observations.csv` ([output reference](outputs.md)); join it with
`actions.csv` on `k` and `imsi` to see each switch next to the SINR behind it.

### Limits

- **One signal.** Only the NR SINR: this ns-O-RAN build never reports the
  LTE SINR, and the agent reads nothing else.
- **No view of LTE.** It does not check whether LTE can carry the UEs it
  moves there. LTE alone carries about 70 Mb/s in scenario A; when the UEs
  on the fallback need more than that, moving one more makes things worse.
- **Two splits.** A UE is either on the normal split or on the fallback,
  never in between, and each UE is judged on its own.

To change any of this, subclass `SinrThreshold` (or start from
`src/deltasim/agents/sinr_threshold.py`) and register it under a new name,
as in [Add an agent](../how-to/add-an-agent.md).
