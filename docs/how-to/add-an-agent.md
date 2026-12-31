# Add an agent

<!-- docs-test: image -->

An agent turns observations into actions. You will change the built-in
baseline without writing code, write an agent of your own in a file outside
DeltaSim, and check what it did. About 20 minutes; the runs take a few
minutes each.

The commands are for a native install ([build from source](build-from-source.md),
with `DELTASIM_NS3_PATH` exported). With Docker, run them as shown in
[Running your agent in Docker](#running-your-agent-in-docker).

## 1. Without code: the fixed-split agent

`fixed-split` sets each UE's LTE/NR split once, the first time it sees the UE,
and never changes it. At 0.5, ns-3's default, it is the 50/50 baseline that
adaptive agents are compared with.

```bash
uv run deltasim run configs/experiments/f1-fixed-split.yaml --set agents.0.params.lte_fraction=0.7
```

`per_ue` overrides the split for chosen UEs (IMSIs), for example UE 3 at
70% LTE and 30% NR, the others at 50/50:

```bash
uv run deltasim run configs/experiments/f1-fixed-split.yaml --set 'agents.0.params.per_ue={3: 0.7}'
```

Bad values stop the run before ns-3 starts, with the file and the field:

<!-- docs-test: fails -->
```bash
uv run deltasim validate configs/experiments/f1-fixed-split.yaml --set agents.0.params.lte_fraction=1.5
```

The adaptive heuristic `sinr-threshold` works the same way. It sends a UE's
downlink over LTE while the UE's NR SINR is low: below `threshold_db -
hysteresis_db`, 12 - 2 = 10 dB by default. Here a UE counts as weak below
15 dB instead:

```bash
uv run deltasim run configs/experiments/f1-sinr-threshold.yaml --set agents.0.params.threshold_db=17
```

The [agents reference](../reference/agents.md) describes every built-in
agent and its parameters.

## 2. Your own agent

This agent sends one UE entirely over LTE once the simulation reaches a given
time, with a delay. It shows the four things an agent can define: parameters
checked at load time, a reset per episode, the decision, and the delay.

```bash
mkdir -p my_agents && cat > my_agents/late_switch.py <<'EOF'
"""Sends one UE entirely over LTE once the simulation reaches at_ms."""

from deltasim.agents import Agent
from deltasim.types import SetLteSplit


class LateSwitch(Agent):
    @classmethod
    def check_params(cls, params):
        """Problems with the YAML params, reported by `deltasim validate`."""
        problems = []
        for name in ("imsi", "at_ms"):
            if not isinstance(params.get(name), int):
                problems.append(f"{name}: required, an integer")
        return problems

    def reset(self, seed):
        """Called before every episode (seed any randomness here)."""
        self.done = False

    def decide(self, obs):
        """Called once per control step; return [] to change nothing."""
        if self.done or obs.t_ms < self.params["at_ms"]:
            return []
        self.done = True
        delay = self.params.get("delay_ms", 0)
        return [SetLteSplit(self.params["imsi"], 1.0, delay_ms=delay)]
EOF
```

Its configuration names the class as `module.path:ClassName`:

```bash
cat > configs/agents/late-switch.yaml <<'EOF'
schema_version: 1
name: late-switch
kind: my_agents.late_switch:LateSwitch
description: UE 3 goes all over LTE at 1 s, 250 ms after deciding it.
params:
  imsi: 3
  at_ms: 1000
  delay_ms: 250
EOF
```

And an experiment that uses it:

```bash
cat > configs/experiments/late-switch.yaml <<'EOF'
schema_version: 1
name: late-switch
description: Scenario A with the late-switch agent.
backend: ns3
scenario:
  ref: scenario-a
  params:
    sim_time_s: 3
episode:
  control_period_ms: 100
agents:
  - ref: late-switch
degradations: []
seeds: [1]
output:
  root: runs
EOF
```

Run it from the folder that contains `my_agents/`: DeltaSim looks for
`module.path` in the installed packages, then in the working directory.

```bash
uv run deltasim run configs/experiments/late-switch.yaml
```

To try an agent in a second instead of a run of ns-3, replay a recorded run:
add `--set backend=replay --set replay.run=data/recordings/scenario-a-noop`.
The agent sees the observations of that run, but its actions are not applied
([tutorial 02](../tutorials/02-agent-without-ns3.md)).

## 3. Check what it did

```bash
cat runs/late-switch/*/seed-0001/actions.csv
```

```text
action_id,k,agent,type,imsi,lte_fraction,delay_ms,agent_delay_ms,obs_delay_ms,decision_ms,action_delay_ms,t_obs_ms,t_dec_ms,t_apply_ms,t_applied_ms,status,target,task_class,task_id,decision_id,agent_wait_ms
1,10,late-switch,SetLteSplit,3,1.0,250,250,0,0,0,1000,1005.000000,1255.000000,1255.000000,applied,,,,10,0
```

The agent saw the KPMs up to 1000 ms, decided at step 10
(`t_dec` = 10 × 100 + 5 ms), and ns-3 applied the action 250 ms later, at
1255 ms. All 250 ms are the agent's own delay; late observations, a
decision time and late actions would add to it
([time model](../explanation/time-model.md)). The [output reference](../reference/outputs.md) explains every
column.

What the agent saw at each step is in `seed-0001/observations.csv`, one row
per step and UE (with degradations, next to the truth). How the network did
is in `summary.csv` (columns `dl_throughput_mbps`,
`dl_delay_ms`, `dl_delivery`) and, per UE and period, in
`seed-0001/outcome.csv`. Both are measured at the UEs, not taken from the
KPMs the agent sees.

## Running your agent in Docker

The container sees `configs/`, `runs/` and `data/` from your folder, but not
`my_agents/`: mount it. The built-in `fixed-split` does not need that: prefix
the commands of section 1 with
`docker compose -f docker/compose.yaml run --rm deltasim`.

```bash
docker compose -f docker/compose.yaml run --rm \
    -v "$PWD/my_agents:/work/my_agents:ro" \
    deltasim deltasim run configs/experiments/late-switch.yaml
```

## What an agent can rely on

- `decide(obs)` is called once per control step k, at `t_dec` = k × T + 5 ms
  of simulated time. ns-3 is paused while agents decide, so a slow agent costs
  wall time, not simulated time.
- `obs.t_ms` is k × T. `obs.ues[imsi]` is the newest report of each UE, with
  plain units: NR SINR (`ue.nr.sinr_db`), the split actually used
  (`ue.pdcp.lte_share`), PDCP delay (`ue.pdcp.delay_ms`) and more; `None` means
  not reported. The [observation reference](../reference/observation.md)
  lists every field, its unit and where it comes from. Every other KPM column
  is in `ue.raw`, as a number but in ns-O-RAN's own units
  ([KPM columns](../reference/kpm-columns.md)), and the raw rows stay in
  `obs.kpm`.
- Return a list of actions from `deltasim.types`: `SetLteSplit(imsi,
  lte_fraction, delay_ms=0)` for the LTE/NR split, and, with the edge on,
  `SetPlacement(imsi, target, task_class=None, delay_ms=0)` for where a UE's
  tasks run ([agents reference](../reference/agents.md#actions)). A bad value
  raises an error naming the agent and the simulated time.
- `self.params` holds the YAML `params`, after the experiment's overrides and
  `--set`.
- Several agents can run together (`agents:` is a list); they are asked in
  order and their actions are sent together.
- With the edge on, an agent can decide where each task runs when it
  arrives instead: derive from `TaskAgent` and implement
  `decide_task(task, obs)`, which returns `PlaceTask(task.task_id, target)`.
  The task waits on its UE for the decision, so Δ and the delays count in its
  latency. An example and the rules are in
  [configure the edge](configure-the-edge.md#one-task-at-a-time) and the
  [agents reference](../reference/agents.md#deciding-per-task).
- With an `llm:` section in the experiment, an agent can ask an LLM:
  `self.llm.chat(model, messages, seed=..., max_tokens=...)`, answered from a
  cache of recorded answers
  ([agents reference](../reference/agents.md#llm-servers),
  [record and replay LLM answers](record-llm-answers.md)).

To ship an agent with DeltaSim instead, put the class in `src/deltasim/agents/`,
decorate it with `@registry.register("my-name")`, import it in
`src/deltasim/agents/__init__.py`, and use `kind: my-name`.
`src/deltasim/agents/fixed_split.py` and `sinr_threshold.py` are complete
examples.
