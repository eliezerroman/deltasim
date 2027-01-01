# Configure the edge

<!-- docs-test: image -->

The edge adds tasks to an experiment: every UE generates inference tasks, and
an agent decides where each UE's tasks run, on the UE itself or on a host
behind the core network. This guide turns the edge on in an experiment, picks
the devices and the tasks, chooses where the tasks run, adds a host, and reads
what happened. [Tutorial 03](../tutorials/03-edge-offloading.md) walks through
the example first; the fields are in the
[configuration reference](../reference/configuration.md#edge), the models in
[edge models](../reference/edge-models.md).

The edge needs ns-3: a replay has no network to carry the tasks. The commands
below run DeltaSim in the container of [tutorial 01](../tutorials/01-first-experiment.md),
through a shell function that also mounts `my_agents/` (step 3):

```bash
mkdir -p my_agents
ds() { docker compose -f docker/compose.yaml run --rm -v "$PWD/my_agents:/work/my_agents:ro" deltasim deltasim "$@"; }
```

With ns-3 built from source ([how-to](build-from-source.md)), use
`ds() { uv run deltasim "$@"; }` instead.

## 1. Turn the edge on

Add an `edge:` section to the experiment. The one of
`configs/experiments/f2-fixed-placement.yaml` is:

```yaml
edge:
  ue_profile: jetson-nano-tensorrt
  radio: {nr: nr-mmwave-narayanan2021, lte: lte-huang2012}
  hosts: {mec: xeon-e5645, cloud: xeon-e5645}  # host of the scenario -> device profile
  start_ms: 1000        # after the UEs open their connections (connect_at_ms: 500)
  tasks:
    - task_class: mobilenetv2-224
      arrival: {kind: poisson, rate_hz: 2}
      ues: all
```

Each UE is a `jetson-nano-tensorrt` board with the radios of a 5G phone; the
scenario's hosts `mec` and `cloud` are both Xeon E5645 servers; from 1 s on,
every UE generates MobileNetV2 inferences, on average two per second, at
random instants (Poisson). `deltasim validate` checks the section and prints
what it understood:

```bash
ds validate configs/experiments/f2-fixed-placement.yaml
```

```text
configs/experiments/f2-fixed-placement.yaml: ok (1 seed(s), 49 control steps each)
edge: tasks from 1000 ms; every UE is jetson-nano-tensorrt
  host mec: xeon-e5645, link 10000 Mb/s, 1 ms
  host cloud: xeon-e5645, link 10000 Mb/s, 20 ms
  tasks mobilenetv2-224: poisson (rate_hz 2) at UEs 1-6
  files used (fingerprints):
    jetson-nano-tensorrt: e798afd10100
    lte-huang2012: 0fe28d088c08
    mobilenetv2-224: 9c29aaf4721d
    nr-mmwave-narayanan2021: 4b2c794731d4
    xeon-e5645: 2950169ae004
```

The fingerprints identify the content of each file: when one changes, so does
its fingerprint, in the output and in `manifest.json`. A mistake stops
before ns-3 starts, with the field named:

<!-- docs-test: fails -->
```bash
ds validate configs/experiments/f2-fixed-placement.yaml --set edge.start_ms=200
```

```text
configuration error in configs/experiments/f2-fixed-placement.yaml:
  - edge.start_ms: 200 ms is before the scenario's connect_at_ms (500 ms); no task can leave before the TCP connections open
```

## 2. Pick the devices and the tasks

Profiles and task classes are files, chosen by name: the library, with the
source of every number, is in [edge models](../reference/edge-models.md#profile-library).
Change one from the command line, without editing the experiment:

```bash
ds validate configs/experiments/f2-fixed-placement.yaml --set edge.ue_profile=jetson-nano-cpu --set edge.hosts.cloud=xeon-e5430
```

A value that no file has, such as a faster MEC server, needs a new profile
with its source ([add a hardware profile](add-a-hardware-profile.md));
a guess is written as a `hypothesis`, which says so in every run that uses it.

Each entry of `tasks` is one stream of tasks per UE. A periodic stream sends
at fixed intervals, from `offset_ms` after `start_ms`. Give each UE its own
offset, or every UE sends at the same instant; the examples use Poisson
arrivals for that reason. Two streams of different UEs:

```yaml
  tasks:
    - task_class: mobilenetv2-224
      arrival: {kind: periodic, rate_hz: 10, offset_ms: 0}
      ues: [1, 2]
    - task_class: mobilenetv2-224
      arrival: {kind: poisson, rate_hz: 1}
      ues: [3, 4, 5, 6]
```

A UE cannot have the same task class twice.

## 3. Decide where the tasks run

Before any decision, every task runs on its UE, or on the host that
`edge.initial_target` names (`initial_target: mec`, as in scenario B's rApp
variants). The agent `fixed-placement`
sends each UE to one place for the whole episode, the baselines of offloading
studies: all on the device, all on the MEC host, all in the cloud. In the
example its `target` is `mec`; the other two need one option:

```bash
ds run configs/experiments/f2-fixed-placement.yaml --set agents.0.params.target=cloud
```

`per_ue` sends some UEs elsewhere, here UEs 1 and 2 to the cloud and the rest
to the MEC host:

```bash
ds validate configs/experiments/f2-fixed-placement.yaml --set 'agents.0.params.per_ue={1: cloud, 2: cloud}'
```

An agent of your own decides with `SetPlacement(imsi, target, task_class)`,
the way `SetLteSplit` changes the split ([actions](../reference/agents.md#actions)).
This one offloads a UE's tasks while its NR link is good and keeps them on
the UE while it is weak, a channel-aware rule:

```bash
cat > my_agents/offload_on_good_nr.py <<'EOF'
"""Offloads a UE's tasks to a host while its NR SINR is above a threshold."""

from deltasim.agents import Agent
from deltasim.types import SetPlacement


class OffloadOnGoodNr(Agent):
    def reset(self, seed):
        self.where = {}  # IMSI -> target last sent

    def decide(self, obs):
        actions = []
        for imsi, ue in sorted(obs.ues.items()):
            sinr = ue.nr.sinr_db  # dB; None if not reported
            if sinr is None:
                continue
            good = sinr >= self.params["min_sinr_db"]
            wanted = self.params["host"] if good else "device"
            if wanted != self.where.get(imsi, "device"):  # every task starts on the device
                self.where[imsi] = wanted
                actions.append(SetPlacement(imsi, wanted))
        return actions
EOF
cat > configs/agents/offload-on-good-nr.yaml <<'EOF'
schema_version: 1
name: offload-on-good-nr
kind: my_agents.offload_on_good_nr:OffloadOnGoodNr
description: Offloads a UE's tasks to a host while its NR SINR is above min_sinr_db.
params:
  host: mec
  min_sinr_db: 10
EOF
```

```bash
ds run configs/experiments/f2-fixed-placement.yaml --set 'agents=[{ref: offload-on-good-nr}]'
```

Every UE starts on the MEC host; after that the agent acts only when a UE's
SINR crosses the threshold:

```bash
d=$(ls -td runs/f2-fixed-placement/*/ | head -1); cut -d, -f2,4,5,17 "$d"seed-0001/actions.csv | awk -F, 'NR == 1 || $1 > 1'
```

```text
k,type,imsi,target
37,SetPlacement,2,device
39,SetPlacement,2,mec
42,SetPlacement,2,device
44,SetPlacement,2,mec
```

With seed 1, only UE 2 crossed it, twice, and none of its tasks arrived while
it was on the device. A threshold this simple switches back and forth; the
hysteresis of `sinr-threshold` ([agents](../reference/agents.md#sinr-threshold))
is the usual fix.

The rules for every agent:

- `target` is `device` or a host of the experiment's `edge.hosts`, and
  `task_class` one of its `tasks` (or left out: all of them). The runner checks
  both before the action leaves; a wrong value stops the episode with an error
  naming the agent.
- An action decided at t_dec takes effect at t_apply = t_dec + its delays
  ([time model](../explanation/time-model.md)) and holds for the tasks that
  arrive strictly after t_apply. A task already on its way keeps its target.
- When several actions match a task, the one applied last wins.

`actions.csv` lists every `SetPlacement` with its `target`, `task_class` and
when it took effect, in the same numbering as the `SetLteSplit` actions, and
`tasks.csv` says which action placed each task (`action_id`).

### One task at a time

An agent can instead decide where each task runs when it arrives, with the
state of the edge at that instant: the per-task mode
([agents](../reference/agents.md#deciding-per-task)). The built-in
`greedy-latency` sends each task where it is expected to finish first, from
the queues in `obs.edge` and the rates the UE's last transfers showed. Its
example has slow UEs, Raspberry Pi 4 boards running MobileNetV2 in FP32
(193 ms per task):

```bash
ds run configs/experiments/f2-greedy-latency.yaml
```

```bash
d=$(ls -td runs/f2-greedy-latency/*/ | head -1); tail -n +2 "$d"seed-0001/tasks.csv | cut -d, -f4,6 | sort | uniq -c
```

```text
     14 cloud,ok
      4 cloud,unfinished
     11 device,ok
      1 device,unfinished
     11 mec,ok
     13 mec,unfinished
```

With seed 1, 36 of the 54 tasks finished, with a mean latency of 790 ms,
where running all of them on the UEs finishes 53 in 273 ms on average
(`--set 'agents=[{ref: fixed-placement, params: {target: device}}]'`). The
agent learns the network only from the results that come back: until a UE's
first result arrives, about half a second later, every host looks faster than
the UE, and the six UEs offloading together fill the uplink. A greedy rule
with late feedback, not a tuned policy
([its limits](../reference/agents.md#limits)).

An agent of your own derives from `TaskAgent` and answers
`decide_task(task, obs)` with `PlaceTask(task.task_id, target)`. This one runs
a task on its UE when nothing is ahead of it there, and otherwise on the host
where it waits least:

```bash
cat > my_agents/free_or_least_backlog.py <<'EOF'
"""Runs a task on its UE when the UE is free, else on the host where it waits least."""

from deltasim.agents import TaskAgent
from deltasim.types import PlaceTask


class FreeOrLeastBacklog(TaskAgent):
    def decide_task(self, task, obs):
        if obs.edge.ue(task.imsi).backlog_ms == 0:  # nothing ahead of it on the UE
            return PlaceTask(task.task_id, "device")
        host = min(obs.edge.hosts.values(), key=lambda h: (h.backlog_ms, h.name))
        return PlaceTask(task.task_id, host.name)
EOF
cat > configs/agents/free-or-least-backlog.yaml <<'EOF'
schema_version: 1
name: free-or-least-backlog
kind: my_agents.free_or_least_backlog:FreeOrLeastBacklog
description: Runs a task on its UE when the UE is free, else on the host where it waits least.
EOF
```

Give it a decision time of 5 ms: every task now waits 5 ms on its UE before
it leaves, and that wait is part of its latency (`decision_ms`):

```bash
ds run configs/experiments/f2-greedy-latency.yaml --set 'agents=[{ref: free-or-least-backlog, decision_ms: 5}]'
```

```bash
d=$(ls -td runs/f2-greedy-latency/*/ | head -1); cut -d, -f1,4,7,16,32,33 "$d"seed-0001/tasks.csv | head -4
```

```text
task_id,target,arrival_ms,latency_ms,leave_ms,decision_ms
0,device,1075.485704,198.000000,1080.485704,5.000000
1,cloud,1111.269569,788.730430,1116.269569,5.000000
2,device,1198.715079,198.000000,1203.715079,5.000000
```

Task 1 arrived while task 0 still ran on UE 3, so it went to a host; both
hosts were idle, and `cloud` comes first by name. In all, 36 tasks ran on
the UEs and 18 in the cloud, and 50 of the 54 finished, in 406 ms on average.

The rules of the per-task mode:

- `decide_task` gets the task (`TaskView`) and the newest observation, with
  `obs.edge` at the task's arrival. It must return a `PlaceTask` for that
  task, with `device` or a host of `edge.hosts`; anything else stops the
  episode with an error naming the agent, the task and the instant.
- The task leaves its UE at t_arrival + d_obs + Δ + d_action
  ([time model](../explanation/time-model.md#deciding-per-task)); a decision
  due at or after the end of the episode leaves it unfinished.
- The agent decides one task at a time: a task that reaches it while it
  decides another waits for it, in FIFO order (`agent_wait_ms` in
  `tasks.csv`; [a busy agent](../explanation/time-model.md#a-busy-agent)).
- At most one agent decides per task, and then no agent may send a
  `SetPlacement`. The other agents still act on the network.
- `actions.csv` has one `PlaceTask` row per task, with its `task_id`.

## 4. Add a host

A host is part of the network, so it belongs to the scenario, with its link
to the core network. To keep the shipped scenario as it is, copy it under a
new name and add the host:

```bash
sed -e 's/^name: scenario-a$/name: my-scenario-a/' \
    -e 's/^    cloud: {rate_mbps: 10000, delay_ms: 20}$/&\n    far:   {rate_mbps: 1000, delay_ms: 50}/' \
    configs/scenarios/scenario-a.yaml > configs/scenarios/my-scenario-a.yaml
```

The experiment then picks the scenario and gives the new host a profile;
here UEs 1 and 2 send their tasks to it:

```bash
ds run configs/experiments/f2-fixed-placement.yaml --set scenario.ref=my-scenario-a --set edge.hosts.far=xeon-e5645 --set 'agents.0.params.per_ue={1: far, 2: far}'
```

Host names are lowercase and short; `device`, and names starting with `ue-`,
are reserved ([scenario edge block](../reference/configuration.md#scenario--configsscenariosnameyaml)).
The link values of `scenario-a.yaml` are test values without a source; a study
needs values with one.

## 5. Read what happened

Each seed's folder gains two files, described column by column in the
[output reference](../reference/outputs.md):

- `tasks.csv`: one row per task, with where it ran, the instant of each phase
  (arrival, end of upload, start and end of execution, result, and when it
  left its UE), the duration of each part (`decision_ms + upload_ms +
  queue_ms + exec_ms + download_ms = latency_ms`),
  the deadline, the bytes each radio carried, and the UE's energy by part.
- `edge_state.csv`: one row per control step and node (each UE and each host),
  with its queue, utilisation, energy so far and, for a UE, its battery.

`summary.csv` adds, per seed, `tasks`, `tasks_ok`, `latency_mean_ms`,
`deadline_met_share` and `ue_energy_j`, and `manifest.json` an `edge` block
with the profiles, the hosts and the fingerprints.

A task's `status` is `ok`, `unfinished` (no result by the end of the episode)
or `refused` (its UE's battery was empty). Unfinished tasks stay out of
`latency_mean_ms`, so compare `tasks_ok` with `tasks` before comparing means:

```bash
d=$(ls -td runs/f2-fixed-placement/*/ | head -1); tail -n +2 "$d"seed-0001/tasks.csv | cut -d, -f4,6 | sort | uniq -c
```

After the run with the host `far` of step 4:

```text
      8 far,ok
     11 far,unfinished
     22 mec,ok
     13 mec,unfinished
```

After the episode DeltaSim checks that ns-3 carried exactly the transfers the
edge asked for, with the right sizes and instants. A mismatch marks the seed
as failed, with the reason in `episode.json`; it means a bug, not a result.

## Limits

The [edge models reference](../reference/edge-models.md#limits-and-choices)
lists every limit and choice. The ones that most change how to read a result:

- The TCP connections of the edge share the cells with the scenario's
  traffic, so the KPMs of a run with the edge are not comparable one to one
  with those of a run without it.
- The battery counts the UE's idle and compute energy; the radio and the wait
  are in `tasks.csv` but do not drain it.
- The split of a transfer between NR and LTE is an estimate, from the
  transport-block bytes of the UE in that interval.
- The radio is counted as active for the whole transfer, and promotion and
  tail come from the tasks' transfers alone: the radio energy is what the
  tasks add, an upper bound.
- Short episodes leave many tasks `unfinished`; their latency is censored.
