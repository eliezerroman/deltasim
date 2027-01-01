# Tutorial 02 · Develop an agent without ns-3

<!-- docs-test: python -->

You will install DeltaSim with Python only, replay a recorded run of
scenario A, write an agent that reacts to the NR signal quality, and read
what it decided. About 15 minutes, with no Docker and no ns-3. Tested on
Linux.

You need: git, a terminal and [uv](https://docs.astral.sh/uv/getting-started/installation/),
which installs the right Python by itself.

## 1. Install

```bash
git clone https://github.com/eliezerroman/deltasim.git
cd deltasim
uv sync
```

This installs DeltaSim and its Python dependencies in `.venv/`. It does not
install ns-3 nor nsoran, the bridge to it: the replay does not need them.

## 2. Replay a recorded run

```bash
uv run deltasim run configs/experiments/replay-a.yaml
```

Expected, in about a second: `runs/replay-a/<time>-<hash>: ok`.

`data/recordings/scenario-a-noop` holds a 10 s run of scenario A with seed 1,
recorded by DeltaSim with the ns3 backend and an agent that did nothing: the
reference run of tutorial 01. The replay backend gave the experiment's agent
(`fixed-split`) the KPM reports of that run, step by step, exactly as ns-3
had delivered them: 99 control steps in a tenth of a second, where ns-3 takes
about a minute and a half.

```bash
d=$(ls -td runs/replay-a/*/ | head -1); cat "$d"summary.csv
```

In the row, `kpm_sha256` is `b1c7e6677d4b…`, the recording's, the same as
the reference in tutorial 01: the agent saw exactly that network. The three
`dl_` columns after it, the outcome, are empty. The next step says why.

## 3. Open loop

A recording does not react. The agent's actions are written to `actions.csv`,
but they cannot change a network that already happened:

```bash
head -3 "$d"seed-0001/actions.csv
```

```text
action_id,k,agent,type,imsi,lte_fraction,delay_ms,agent_delay_ms,obs_delay_ms,decision_ms,action_delay_ms,t_obs_ms,t_dec_ms,t_apply_ms,t_applied_ms,status,target,task_class,task_id,decision_id,agent_wait_ms
1,1,fixed-split,SetLteSplit,1,0.5,0,0,0,0,0,,,,,open_loop,,,,1,0
2,1,fixed-split,SetLteSplit,2,0.5,0,0,0,0,0,,,,,open_loop,,,,1,0
```

Every action has the status `open_loop`, and the columns ns-3 would fill
(when it applied the action) stay empty. `manifest.json` says
`"closed_loop": false` and names the recording. So a replay answers "what does
my agent decide, given this network?", quickly and the same way every time.
It cannot answer "does my agent make the network better?": that needs ns-3
(step 6).

## 4. Write an agent

This agent sends 90 % of a UE's downlink over LTE while the UE's NR signal is
weak (SINR below 15 dB), and goes back to 50/50 once the SINR is above 20 dB.
Between the two thresholds it keeps what it had, so that a SINR hovering
around 15 dB does not make it switch at every step. It only sends an action
when its decision changes. DeltaSim ships a tested agent built on the same
rule, `sinr-threshold` ([agents reference](../reference/agents.md)); here you
write one from scratch to see how.

```bash
mkdir -p my_agents && cat > my_agents/weak_nr.py <<'EOF'
"""Sends more of a UE's traffic over LTE while its NR link is weak."""

from deltasim.agents import Agent
from deltasim.types import SetLteSplit


class WeakNr(Agent):
    def reset(self, seed):
        self.split = {}  # IMSI -> LTE fraction last sent

    def decide(self, obs):
        low, high = self.params["low_db"], self.params["high_db"]
        actions = []
        for imsi, ue in sorted(obs.ues.items()):
            sinr = ue.nr.sinr_db  # dB; None if not reported
            current = self.split.get(imsi, 0.5)  # ns-3 starts at 50/50
            if sinr is None:
                wanted = current
            elif sinr < low:
                wanted = self.params["weak_fraction"]
            elif sinr > high:
                wanted = 0.5
            else:
                wanted = current  # between the thresholds: no change
            if wanted != current:
                self.split[imsi] = wanted
                actions.append(SetLteSplit(imsi, wanted))
        return actions
EOF
```

`obs.ues[imsi]` is the newest report of each UE, with plain units; the
[observation reference](../reference/observation.md) lists every field. The
agent's parameters come from its configuration:

```bash
cat > configs/agents/weak-nr.yaml <<'EOF'
schema_version: 1
name: weak-nr
kind: my_agents.weak_nr:WeakNr
description: More traffic over LTE while a UE's NR SINR is below low_db.
params:
  low_db: 15          # below this NR SINR, send weak_fraction over LTE
  high_db: 20         # above this, back to 50/50
  weak_fraction: 0.9
EOF
```

`kind` names the class as `module.path:ClassName`; DeltaSim finds
`my_agents/` in the folder you run it from. The experiment is an ordinary
ns-3 experiment of scenario A:

```bash
cat > configs/experiments/weak-nr.yaml <<'EOF'
schema_version: 1
name: weak-nr
description: Scenario A with the weak-nr agent.
backend: ns3
scenario:
  ref: scenario-a
  params:
    sim_time_s: 10
episode:
  control_period_ms: 100
agents:
  - ref: weak-nr
degradations: []
seeds: [1]
output:
  root: runs
EOF
```

## 5. Develop it on the recording

Two `--set` options turn the ns-3 experiment into a replay of the recording,
without editing it:

```bash
uv run deltasim run configs/experiments/weak-nr.yaml --set backend=replay --set replay.run=data/recordings/scenario-a-noop
```

Expected: `runs/weak-nr/<time>-<hash>: ok`. What did the agent decide?

```bash
d=$(ls -td runs/weak-nr/*/ | head -1); cut -d, -f2,5,6,16 "$d"seed-0001/actions.csv | head -5
```

```text
k,imsi,lte_fraction,status
17,5,0.9,open_loop
20,4,0.9,open_loop
36,6,0.9,open_loop
50,5,0.5,open_loop
```

At step 17 (1.7 s) the NR SINR of UE 5 fell below 15 dB, and the agent moved
it to 90 % LTE; at step 50 UE 5 was above 20 dB again and went back to 50/50.
In all, the agent sent 16 actions:

```bash
tail -n +2 "$d"seed-0001/actions.csv | wc -l
```

Change a parameter without touching the code, and run again:

```bash
uv run deltasim run configs/experiments/weak-nr.yaml --set backend=replay --set replay.run=data/recordings/scenario-a-noop --set agents.0.params.low_db=10
```

```bash
d=$(ls -td runs/weak-nr/*/ | head -1); tail -n +2 "$d"seed-0001/actions.csv | wc -l
```

With a threshold of 10 dB the agent acts 7 times. Every run takes about a
second and gives the same result, so you can change the agent, rerun and
compare as often as you like. A mistake in the agent stops the episode with
an error that names the agent and the simulated time, as it would in ns-3.

## 6. Measure it in ns-3

Whether moving weak UEs to LTE helps is a question for the real simulation,
in which every action changes what happens next. With Docker set up as in
[tutorial 01](01-first-experiment.md), run the same experiment without the
two `--set` options:

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/my_agents:/work/my_agents:ro" deltasim deltasim run configs/experiments/weak-nr.yaml
```

```bash
cat $(ls -td runs/weak-nr/*/ | head -1)summary.csv
```

This time the `dl_` columns are filled, and `actions.csv` says when ns-3
applied each action. Compare them with the recording, in which nobody acted:

```bash
cat data/recordings/scenario-a-noop/summary.csv
```

On our machine the two rows had these values in
`dl_throughput_mbps,dl_delay_ms,dl_delivery`:

```text
weak-nr (ns-3, closed loop):   60.036,16.073,0.9971
recording (nobody acted):      59.987,15.923,0.9963
```

Two things stand out.

**The difference is tiny.** Throughput went up by 0.05 Mbit/s, delay up by
0.15 ms and delivery up by less than 0.1 percentage point. With one seed, a
difference this small cannot be told apart from chance. To find out whether
the agent helps, run more seeds (`--set 'seeds=[1,2,3,4,5]'`) and compare the
spread, not one number.

**In ns-3 the agent decided differently.** It acted 13 times, not 16, and
mostly at other steps:

```bash
d=$(ls -td runs/weak-nr/*/ | head -1); cut -d, -f2,5,6,16 "$d"seed-0001/actions.csv | head -5
```

```text
k,imsi,lte_fraction,status
17,5,0.9,applied
18,4,0.9,applied
20,5,0.5,applied
22,6,0.9,applied
```

The first action is the same as in the replay. From then on, ns-3 runs with
UE 5 on LTE, so the other UEs measure something else: UE 4 crosses the
threshold at step 18 instead of 20. A replay cannot show this, because the
recording was made without the agent. That is what open loop means, and why
the numbers that go into a paper come from the ns3 backend.

## What you learned

- A replay delivers a recorded ns-3 run again, step by step, in about a
  second and without ns-3. Use it to write and debug agents.
- It is open loop: actions are logged as `open_loop` and the outcome stays
  empty. Compare agents with the ns3 backend.
- Any ns-3 experiment becomes a replay with `--set backend=replay --set
  replay.run=<run directory>`. Any of your own runs can be a recording, as
  long as the experiment describes the same network; `deltasim validate`
  says what differs ([configuration reference](../reference/configuration.md#replay)).
