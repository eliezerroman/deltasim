# Tutorial 03 · Tasks at the edge

<!-- docs-test: image -->

You will run scenario A with inference tasks at every UE, sent to a MEC host,
follow one task from the UE to the host and back, and compare three places to
run them: on the UE, on the MEC host and in the cloud. About 15 minutes, with
Docker set up as in [tutorial 01](01-first-experiment.md).

What you get here is a functional check, not a result about offloading: one
seed, five simulated seconds, and host links with test values.

## 1. The experiment

`configs/experiments/f2-fixed-placement.yaml` is scenario A for 5 s with an
`edge:` section:

```yaml
agents:
  - ref: fixed-placement
    params:
      target: mec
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

From 1 s on, each of the six UEs generates, on average twice a second, an
image classification with MobileNetV2: a 224 × 224 image in (150 528 bytes),
a result out (4000 bytes). Each UE is a Jetson Nano board with the radios of a
5G phone. Scenario A has two hosts behind the core network: `mec`, 1 ms away,
and `cloud`, 20 ms away; both are Xeon E5645 servers here. The agent
`fixed-placement` sends every UE's tasks to `mec`. Check it:

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim validate configs/experiments/f2-fixed-placement.yaml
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

Every number in those files has a source; the
[edge models reference](../reference/edge-models.md) explains each model and
lists the library.

## 2. Run it

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f2-fixed-placement.yaml
```

Under a minute. ns-3 carries every task over TCP, through the cells, to the
host and back; the edge model in Python decides where each task goes, queues
it and runs it on the host's profile, and asks ns-3 to pause at each arrival.
The seed's folder has two new files, `tasks.csv` and `edge_state.csv`.

## 3. Follow a task

```bash
d=$(ls -td runs/f2-fixed-placement/*/ | head -1); cut -d, -f1,2,4,6,12-16 "$d"seed-0001/tasks.csv | head -4
```

```text
task_id,imsi,target,status,upload_ms,queue_ms,exec_ms,download_ms,latency_ms
0,3,mec,ok,145.598914,0.000000,20.833333,246.807047,413.239294
1,3,mec,ok,364.761478,0.000000,20.833333,25.135619,410.730430
2,2,mec,ok,252.797008,0.000000,20.833333,12.933149,286.563490
```

Task 0 of UE 3 took 146 ms to reach the MEC host, ran at once for 21 ms, and
its result took 247 ms to come back: 413 ms in all. The parts always add up
to the latency. Running took little; carrying the image through a cell that
already serves six 10 Mb/s downlink flows took most of it. Where each task
went, and when, comes from the agent's actions:

```bash
cut -d, -f1-4,13,14,16,17 "$d"seed-0001/actions.csv | head -3
```

```text
action_id,k,agent,type,t_dec_ms,t_apply_ms,status,target
1,1,fixed-placement,SetPlacement,105.000000,105.000000,applied,mec
2,1,fixed-placement,SetPlacement,105.000000,105.000000,applied,mec
```

At the first step (105 ms) the agent sent each of the six UEs to `mec`; each
task arriving after that went there.

## 4. Unfinished tasks

```bash
tail -n +2 "$d"seed-0001/tasks.csv | cut -d, -f6 | sort | uniq -c
```

```text
     41 ok
     13 unfinished
```

13 of the 54 tasks had no result when the episode ended at 5 s: they were
still on their way. Their latency is unknown, so `latency_mean_ms` in
`summary.csv` averages only the 41 that finished, and is too optimistic.
Always read it next to `tasks` and `tasks_ok`.

## 5. Energy

```bash
cut -d, -f1,2,4,25-31 "$d"seed-0001/tasks.csv | head -3
```

```text
task_id,imsi,target,ue_compute_j,ue_radio_transfer_j,ue_radio_promotion_j,ue_radio_tail_j,ue_wait_j,ue_total_j,host_incremental_j
0,3,mec,,1.22953737,3.16396107,0.00862774492,0.0289791662,4.43110536,1.42604164
1,3,mec,,0.832966586,0,0.155733029,0.0289791662,1.01767878,1.42604164
```

An offloaded task costs the UE its radio and the time it waits idle for the
result, as in Kumar and Lu's offloading model. Task 0 paid 3.2 J to wake the
radios up (promotion): it was UE 3's first transfer. Task 1 came while the
radios were still awake and paid none. The MEC host spent 1.4 J of its own on
each. How each part is computed is in
[edge models](../reference/edge-models.md#energy-of-a-task).

`edge_state.csv` follows every node at each control step. At the last one:

```bash
awk -F, 'NR == 1 || $1 == 49' "$d"seed-0001/edge_state.csv | cut -d, -f3,4,8,10
```

```text
node_kind,node,utilization,energy_j
ue,ue-1,0.000000,6.822855
ue,ue-2,0.000000,6.822855
ue,ue-3,0.000000,6.822855
ue,ue-4,0.000000,6.822855
ue,ue-5,0.000000,6.822855
ue,ue-6,0.000000,6.822855
host,mec,0.208333,369.399249
host,cloud,0.000000,309.5055
```

The UEs never computed, so each spent only its idle power for 4.9 s; the
servers' idle power is much higher. A UE's radio energy is in `tasks.csv`,
not here.

## 6. Three places to run

The other two baselines change only the agent's target:

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f2-fixed-placement.yaml --set agents.0.params.target=device
```

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f2-fixed-placement.yaml --set agents.0.params.target=cloud
```

The tasks are drawn from the seed before the episode starts, so the three
runs had the same 54 tasks at the same instants. Their summaries, in the
order of the runs (MEC, device, cloud):

```bash
for d in $(ls -trd runs/f2-fixed-placement/*/ | tail -3); do tail -1 "$d"summary.csv | cut -d, -f8,11,12,13,15; done
```

```text
58.067,54,41,562.484058,131.876922749
58.86,54,54,23.939437,8.856
56.76,54,25,1260.185822,153.902527926
```

| Tasks run on | Finished | Mean latency (finished) | UE energy | Downlink of the UDP flows |
| --- | --- | --- | --- | --- |
| MEC host | 41 of 54 | 562 ms | 132 J | 58.07 Mb/s |
| the UE | 54 of 54 | 24 ms | 9 J | 58.86 Mb/s |
| cloud | 25 of 54 | 1260 ms | 154 J | 56.76 Mb/s |

On the UE every task took 23.7 ms (one waited 13 ms behind another) and cost
0.16 J. Sent away, the same task waited hundreds of milliseconds for the cell
and cost the UE far more radio energy than the computation it saved. The
cloud did worse than the MEC host: uploads took 1.19 s on average, against
0.39 s. Its link adds 19 ms each way, TCP needs several round trips to send
an image, and the tasks that wait pile up. In this run, offloading also took
a little capacity from the scenario's own traffic (last column).

This says nothing general about offloading. A fast board (a 24 ms
inference) and a large input (150 kB) through a loaded cell are the
conditions in which offloading does not pay; with a slower UE, a heavier
model or a lighter load, the answer changes. The point here is that the
numbers come from one consistent simulation: the time and the energy of
every task, and what offloading did to the network.

## What you learned

- An `edge:` section gives every UE tasks; `deltasim validate` shows the
  devices, hosts and files it uses.
- An agent decides where tasks run with `SetPlacement`; `fixed-placement`
  gives the three baselines.
- `tasks.csv` splits each task's latency and energy into parts that add up;
  `edge_state.csv` follows the nodes; `summary.csv` sums it up per seed.
- Unfinished tasks are counted, not hidden: compare `tasks_ok` with `tasks`.

Next: [configure the edge](../how-to/configure-the-edge.md) for your own
experiment, or write an agent that chooses the place
([add an agent](../how-to/add-an-agent.md)), for each UE or for each task
as it arrives ([one task at a time](../how-to/configure-the-edge.md#one-task-at-a-time)).
