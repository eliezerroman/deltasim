# Tutorial 04 · Scenario B from the cache

You will run scenario B with an LLM rApp on the MEC host that decides where
each UE's tasks run, without an LLM server: its answers come from a small
cache that was recorded with the real models. You will see what its decisions
cost in simulated time (Δ), when they take effect, and what its two shadows
would have answered. About 15 minutes, with Docker set up as in
[tutorial 01](01-first-experiment.md). You need no GPU and no model download.

What you get here is a functional check, not a result: one seed, 30 simulated
seconds, and the scenario's provisional parameters
([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md)).

## 1. Scenario B and the experiment

`configs/scenarios/scenario-b.yaml` runs scenario A's network (six UEs, NR
and LTE cells, downlink UDP flows) for 120 s, with two hosts behind the core:
`mec` and `cloud`, the same Xeon E5645 server at both sites. Their link delays
come from crowd-sourced 5G round trips (Xu et al., IMC '21): the part of the
RTT past the first three hops, halved, 0.123 ms to the MEC and 1.406 ms to the
cloud.

`configs/experiments/f3-b-rapp-mec.yaml` puts the placement rApp on the MEC
host. It asks Qwen3-1.7B, every 2 s, where each UE's tasks should run; each of
its inferences takes one of the host's two slots. From 1 s on, every UE
generates an image classification (MobileNetV2) about once a second:

```yaml
agents:
  - ref: llm-rapp-placement
    period_ms: 2000
    runs_on: mec
    llm_profile: qwen3-1-7b-xeon-e5645
    shadows:
      - {use: observation}                 # its model on the true observation at t_apply
      - {use: model, model: qwen3-8b}      # another model on its own observation
edge:
  ue_profile: raspberry-pi-4-fp32   # MobileNetV2 in 193 ms on the UE, so offloading can pay off
  radio: {nr: nr-mmwave-narayanan2021, lte: lte-huang2012}
  hosts: {mec: xeon-e5645, cloud: xeon-e5645}   # the same server at both sites
  start_ms: 1000          # after the UEs open their connections (connect_at_ms: 500)
  initial_target: mec     # where tasks run until an action places them
  tasks:
    - task_class: mobilenetv2-224
      arrival: {kind: poisson, rate_hz: 1}   # provisional: closed with the advisor
      ues: all
```

Check it, for 30 s and with the cache of this tutorial:

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim validate configs/experiments/f3-b-rapp-mec.yaml \
    --set scenario.params.sim_time_s=30 --set llm.cache=data/cache/tutorial/f3-b-rapp-mec-30s.jsonl
```

```text
configs/experiments/f3-b-rapp-mec.yaml: ok (1 seed(s), 299 control steps each)
agents, when they decide:
  llm-rapp-placement: every 2000 ms, taking the time of its LLM calls on profile qwen3-1-7b-xeon-e5645, on host mec, queued with its tasks
agent llm-rapp-placement: asks qwen3-1.7b with prompt rapp-placement (SHA-256 d3b2519a7746...)
  shadow llm-rapp-placement/observation: asks qwen3-1.7b on the true observation when the decision takes effect, never acts
  shadow llm-rapp-placement/model: asks qwen3-8b on the agent's observation, never acts
edge: tasks from 1000 ms; every UE is raspberry-pi-4-fp32
  until an action places them, tasks run on mec
  host mec: xeon-e5645, link 10000 Mb/s, 0.123 ms
  host cloud: xeon-e5645, link 10000 Mb/s, 1.406 ms
  tasks mobilenetv2-224: poisson (rate_hz 1) at UEs 1-6
  files used (fingerprints):
    lte-huang2012: 0fe28d088c08
    mobilenetv2-224: 9c29aaf4721d
    nr-mmwave-narayanan2021: 4b2c794731d4
    raspberry-pi-4-fp32: 21b401b6dac9
    xeon-e5645: 2950169ae004
llm models:
  qwen3-1.7b: models/Qwen3-1.7B-Q4_K_M.gguf (SHA-256 d2387ca2dbfe...) at http://llm-agent:8080
  qwen3-8b: models/Qwen3-8B-Q4_K_M.gguf (SHA-256 d98cdcbd03e1...) at http://llm-shadow:8080
llm cache: data/cache/tutorial/f3-b-rapp-mec-30s.jsonl, 5 answer(s)
llm profiles:
  qwen3-1-7b-xeon-e5645: theoretical, models/Qwen3-1.7B-Q4_K_M.gguf on xeon-e5645, 13.6 s for 400 tokens in and 50 out (fingerprint 5ce76350541a)
```

The servers listed under `llm models` are not asked: a run replays the cache
unless you say `--llm-cache record`.

## 2. The cache

The cache holds the five answers of that run: one JSON line each, with the
request, the server's answer and the SHA-256 of the model file. It is small
enough to be kept in git, and `data/registry.toml` lists it with its SHA-256.
Check your copy:

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim data fetch cache/tutorial/f3-b-rapp-mec-30s.jsonl
```

```text
ok      cache/tutorial/f3-b-rapp-mec-30s.jsonl (already here, SHA-256 checked)
```

## 3. Run it

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f3-b-rapp-mec.yaml \
    --set scenario.params.sim_time_s=30 --set llm.cache=data/cache/tutorial/f3-b-rapp-mec-30s.jsonl
```

A few minutes (285 s in a 4-core container). The run ends with:

```text
warning: agent 'llm-rapp-placement' is still deciding (decision 1, until t=17373.2 ms) when its observation of step 21 reaches it, at t=2105 ms, so it skips that step: a busy agent skips the steps that come while it decides (ADR-0003, decision 2). decisions.csv marks every skipped step (status busy); this warning is not repeated in the episode
runs/f3-b-rapp-mec/<time>-<hash>: ok
```

The warning is the point of the scenario: a decision of the rApp takes longer
than its period.

## 4. What a decision costs

```bash
d=$(ls -td runs/f3-b-rapp-mec/*/ | head -1); awk -F, 'NR == 1 || $27 != "busy"' "$d"seed-0001/decisions.csv | cut -d, -f1,3,6,7,12,15,16,17,19,20
```

```text
decision_id,k,node,t_dec_ms,end_ms,prefill_ms,decode_ms,decision_ms,n_in,n_out
1,1,mec,105.000000,17373.158872,15140.726449,2127.432423,17268.158872,565,37
10,181,mec,18105.000000,35587.540839,15355.108416,2127.432423,17482.540839,573,37
```

At the first step (105 ms), before any task, the rApp asked where the six
UEs' tasks should run: a prompt of 565 tokens and an answer of 37. On the
Xeon E5645 profile, Qwen3-1.7B reads 37.3 tokens/s and writes 17.4 tokens/s,
so the decision took 15.14 s to read and 2.13 s to write: Δ = 17.27 s, and it
took effect at 17.37 s. The MEC host had a free slot, so it did not wait in
the queue (`queue_ms` is 0). Δ is the time on the profile's hardware, not the
time the recording took: the same call took 5.5 s on the machine that
recorded it (`wall_ms` in its line of the cache), and less than a millisecond
here, from the cache (`wall_ms` in `decisions.csv`).

The profile is theoretical: a roofline of the server's peak FLOP/s and memory
bandwidth, scaled by the efficiency of llama.cpp measured on another CPU
([edge models](../reference/edge-models.md#llm-profiles)).

While it decided, the steps of 2.1 s, 4.1 s, … 16.1 s came and went:

```bash
awk -F, '$27 == "busy"' "$d"seed-0001/decisions.csv | wc -l
```

```text
13
```

13 skipped steps, 8 during the first decision and 5 during the second, which
started at 18.1 s and would have ended at 35.6 s, after the episode.

## 5. When it takes effect

```bash
cut -d, -f1,5,13,14,16,17,20 "$d"seed-0001/actions.csv
```

```text
action_id,imsi,t_dec_ms,t_apply_ms,status,target,decision_id
1,1,105.000000,17373.158872,applied,device,1
2,3,105.000000,17373.158872,applied,device,1
3,5,105.000000,17373.158872,applied,device,1
```

The rApp answered `device` for UEs 1, 3 and 5 and `mec` for the others. Every
task until then ran where `initial_target` put it:

```bash
awk -F, 'NR > 1 {print $4, ($5 == "" ? "no-action" : "action-" $5), $6}' "$d"seed-0001/tasks.csv | sort | uniq -c
```

```text
     12 device action-1 ok
     21 device action-2 ok
      1 device action-2 unfinished
     15 device action-3 ok
    101 mec no-action ok
     31 mec no-action unfinished
```

The 132 tasks on the MEC host had no action: they arrived before 17.37 s, or
came from UEs 2, 4 and 6, which the rApp left where they were: a decision
that does not change a UE's place sends nothing. After 17.37 s, the tasks of
UEs 1, 3 and 5 ran on the UE (actions 1, 2 and 3). Uploads to the MEC host
took very different times from one UE to the next:

```bash
awk -F, 'NR > 1 && $4 == "mec" && $12 != "" {s[$2] += $12; n[$2]++} END {for (u in s) printf "UE %s: %d uploads, mean %.0f ms\n", u, n[u], s[u] / n[u]}' "$d"seed-0001/tasks.csv | sort
```

```text
UE 1: 15 uploads, mean 182 ms
UE 2: 32 uploads, mean 1169 ms
UE 3: 14 uploads, mean 1757 ms
UE 4: 18 uploads, mean 271 ms
UE 5: 3 uploads, mean 373 ms
UE 6: 22 uploads, mean 14173 ms
```

UE 6 took 14 s on average to upload an image, and the rApp kept it on the
MEC host. On the UE, a task takes 193 ms. A decision made at 105 ms, on what
the network looked like then, took effect 17 s later.

## 6. What the shadows said

Each shadow asks a question that changes nothing in the network
([LLM agents](../reference/agents.md#shadows)):

```bash
paste -d, <(cut -d, -f1,3,8,9 "$d"seed-0001/shadows.csv) <(rev "$d"seed-0001/shadows.csv | cut -d, -f1,2 | rev)
```

```text
decision_id,shadow,t_obs_ms,status,agrees,distance
1,llm-rapp-placement/observation,17300.000000,ok,false,0.5
1,llm-rapp-placement/model,100.000000,ok,false,0.5
10,llm-rapp-placement/observation,,episode_ended,,
10,llm-rapp-placement/model,18100.000000,ok,true,0
```

- The observation shadow asked Qwen3-1.7B the same question on the network
  of 17.3 s, the step at which decision 1 took effect. It answered `device`
  for all six UEs: half of the UEs differ from the agent's answer
  (`distance` 0.5). It did not ask for decision 10, which would have taken
  effect after the end.
- The model shadow asked Qwen3-8B the agent's own question, at once. For
  decision 1 it answered `mec` for all six; for decision 10 it gave the
  agent's answer.

The answers are in the `answer` and `agent_answer` columns. With one seed and
two decisions this is a functional check, not a finding about either model.

## 7. The same network as the recording

```bash
cut -d, -f7,11,12,16-23 "$d"summary.csv
```

```text
kpm_sha256,tasks,tasks_ok,decisions,decision_mean_ms,skipped_steps,invalid_answers,agreement_observation,agreement_model,llm_cache_hits,llm_cache_misses
8cae1125ada0afe1000cee3627523fb9961cb0982ff432ccc157ca7d400954ff,181,149,2,17375.349856,13,0,0.0,0.5,5,0
```

All five answers came from the cache (`llm_cache_hits`), and the KPM hash is
the recording's, `8cae1125…`. Every answer, and so every action, was the
one recorded, and ns-3 gave the same network. A different hash with the same
image would be a bug: please [open an issue](https://github.com/eliezerroman/deltasim/issues).

## 8. Record your own answers

To ask the models yourself, start the two servers and run with
`--llm-cache record` into a new cache, as in
[record and replay LLM answers](../how-to/record-llm-answers.md). Recording
this run took about 6 minutes on 4 CPU cores. Your answers may differ from the
cache's: the sampling seed is fixed, but llama.cpp's arithmetic depends on the
CPU it runs on, and a different answer changes the run from then on.

## What you learned

- In scenario B an LLM decision costs Δ of simulated time, from its tokens on
  the profile of the hardware it runs on; the agent skips the steps that
  come while it decides.
- `initial_target` says where tasks run before any action; an action takes
  effect when its decision ends.
- The shadows record what the same model would say on the network at that
  instant, and what a larger model would say on the same question.
- A cache of answers replays a run with no server: the same answers, the same
  network, the same `kpm_sha256`.

Next: the variants of scenario B are the `f3-b-*` files of
`configs/experiments/`, with the commands to run each in its header; the
[ADR-0003](../adr/0003-llm-agents-and-scenario-b.md) explains what gate G3
checks with them.
