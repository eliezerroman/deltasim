# Edge models (reference)

The models of DeltaSim's edge (F2): tasks, their arrival, the time and energy
of computing them, the queue of each node, the battery and the radio energy
of the UE; and, from F3, the time and energy of an agent's LLM inference
([LLM profiles](#llm-profiles)). Every formula has its units and its reference; the BibTeX keys are
in [`docs/references.bib`](../references.bib). Decisions:
[ADR-0002](../adr/0002-edge-and-offloading.md). Source of truth:
`src/deltasim/edge/`. File formats: [configuration](configuration.md#edge-files).

The models run in Python, on their own, with no ns-3. In an experiment with an
[`edge:` section](configuration.md#edge) they run in lockstep with ns-3, which
carries the tasks over TCP ([edge protocol](edge-protocol.md)); how a task goes
through an episode, and how its latency and energy are counted, is in
[Tasks in an episode](#tasks-in-an-episode).

## Time and units

Time is an integer number of nanoseconds, the unit of the SimPy clock.
Execution times are rounded to the nearest nanosecond (never below 1 ns), and
energies are computed from the rounded time. Every number in a file carries
its unit in its key: `idle_power_w`, `exec_time_ms`, `tail_power_mw`,
`d_in_bytes`.

## Sources of values

Every number in a profile or a task class is written `{value, source}`, and
the source is one of five kinds:

| Source | Fields | Use |
| --- | --- | --- |
| Paper | `doi`, `where`, optional `note` | A value from a paper, with the table, figure or page. The DOI must be in `docs/references.bib`. |
| Specification | `datasheet` (URL or title), `where`, optional `note` | A value from a datasheet or a specification page. A page that copies the manufacturer's data says so in `note` ("secondary source"). |
| Hypothesis | `hypothesis` (why) | A value the profile's author chose. A profile made only of hypotheses is valid. |
| Derived | `derived` (how) | A value computed from others, e.g. `224 x 224 x 3`. |
| Study | `study` (a JSON file in the repository, from its root), `where` (a JSON pointer), optional `note` | A value measured by a study of the repository, e.g. `{study: studies/f3-spike/results/author-machine/fit-128-512.json, where: /qwen3-1.7b/r_p}`. |

A value without a source, a bare number, a source with two kinds or none,
and a malformed DOI are refused when the file loads. `deltasim validate`
also refuses, inside the repository, a DOI that `docs/references.bib` does
not have, and a study value that is not within 0.1% of the number at its
pointer in the study's file; outside it, it says the DOIs and the study
values were not checked.

## Tasks

A task is τ = (D_in, D_out, W, M, t_max) (`mao2017survey`, `mach2017mobile`):

| Symbol | Key | Unit | Meaning |
| --- | --- | --- | --- |
| D_in | `d_in_bytes` | bytes | Sent from the UE to the node that runs the task. |
| D_out | `d_out_bytes` | bytes | The result, sent back to the UE. |
| W | `work` with `unit` | cycles, FLOP or MAC | The work. MAC counts multiply-adds, as DNN papers do. |
| M | `memory_bytes` | bytes | Memory the task needs. Recorded; admission by memory is an extension (below). |
| t_max | `deadline_ms` | ms | Optional. A task's deadline is its arrival plus t_max. |

Tasks of one kind form a task class, one file in `configs/task-classes/`.
The library has `mobilenetv2-224`, one MobileNetV2 inference on a 224 × 224
RGB image: 300 M MAC and 3.4 M parameters (`sandler2018mobilenetv2`, Table 4).

## Arrivals

Each UE generates the tasks of a class by one of two processes
(`kleinrock1975queueing`):

| Process | Formula | Parameters |
| --- | --- | --- |
| Periodic | a_k = a_0 + k/λ | `rate_hz` (λ), `offset_ms` (a_0) |
| Poisson | a_(k+1) − a_k ~ Exp(λ) | `rate_hz` (λ) |

Every arrival of an episode is drawn before it runs, from a random stream
keyed by the episode's seed, the UE and the task class (a SHA-256 of the
three, as the degradations do): the same seed gives the same tasks, and adding
a UE or a task class changes no other stream. Tasks are numbered 0, 1, 2, …
in order of arrival; ties are ordered by UE, then task class.

## Execution time

| Mode | Formula | From the profile |
| --- | --- | --- |
| Measured | t_exec = table[device, task class] | `task_classes.<name>.exec_time_ms` |
| Theoretical | t_exec = W / (n_t · f · k) | `cores` (n), `slots` (c), `freq_hz` (f), `ops_per_cycle` (k) |

In the theoretical mode (`mao2017survey`) each task gets n_t = n / c cores
(c must divide n). W in cycles is used as it is (k = 1); W in FLOP or MAC is
divided by the profile's `ops_per_cycle.flop` or `ops_per_cycle.mac`, per core.
A measured profile can run only the task classes it has measurements for; the
error says to add one or to use the theoretical mode.

## Queue of a node

Each node runs tasks first come, first served, c at a time (`slots`), as in a
FIFO queue with c servers (`kleinrock1975queueing`):

- t_start = max(t_arrival, first free slot);
- t_queue = t_start − t_arrival;
- t_end = t_start + t_exec.

From F3, the queue also takes the inference jobs of agents that run on the
node (`runs_on`; ADR-0003, decision 3): a job is queued like a task, takes a
slot for its Δ_inf and adds its power p_i while it runs
([LLM profiles](#llm-profiles)). `edge_state.csv` keeps their share apart
(`inference_utilization`, `inference_energy_j`). A job on a UE whose battery
is at `min_soc` is refused, and the episode stops.

Execution times are known, so t_end is known when the task arrives
(ADR-0002, decision 7): the co-simulation can schedule the result's return
without another pause. SimPy runs the same queue, and a test checks that the
end it gives is the end predicted at arrival.

The state of a node at an instant has its busy slots, the tasks waiting, the
energy so far, the state of charge and whether it accepts tasks. Utilisation
over an interval Δt is u = busy time / (c · Δt). The integral of the number of
tasks in the node is kept too: a test checks Little's law, L = λW
(`little1961proof`), and another the mean wait of an M/D/1 queue,
W_q = ρ·s / (2(1 − ρ)).

## Power and energy of a node

The power of a node is its idle power plus what each running task adds
(`fan2007power`):

P(t) = P_idle + Σ p_i, over the tasks running at t.

| Model | p_i, power one task adds | From the profile |
| --- | --- | --- |
| Measured | E_task / t_exec − P_idle, or P_task − P_idle | `energy_j` or `power_w`, `idle_power_w` |
| CMOS | κ · n_t · f³, so the task's energy is κ · W_cycles · f² | `kappa` (J·s²/cycle), `freq_hz`, `cores`, `slots` (`burd1996processor`, `mao2017survey`) |
| Linear | (P_max − P_idle) / c, so P goes from P_idle to P_max as the slots fill | `max_power_w`, `idle_power_w`, `slots` (`fan2007power`, `beloglazov2012optimal`) |

The energy of a node from 0 to T is P_idle · T plus the incremental energy of
every task, p_i · t_exec. A task's own energy is given two ways:

- incremental: p_i · t_exec, what running it adds;
- total: (p_i + P_idle / c) · t_exec, adding its share of the idle power. In
  the measured mode with one slot, this is the measured energy per task.

A measured task whose average power is below the idle power is refused (its
p_i would be negative). If the node, with every slot running a task, would
draw more than `power_ceiling_w`, `deltasim validate` warns but accepts the
file: a ceiling is often a specification, and above it the time and the
energy may come from different measurements, or a unit may be wrong.

## Battery

Optional, in a device profile (`battery`), with a linear state of charge
(`jongerden2009which`):

SoC(t) = SoC(0) − E_used(t) / E_cap,  E_cap = `capacity_wh` × 3600 J.

E_used is the node's energy: its idle power over time plus the energy of the
tasks it runs. For a UE that is idle and compute energy; the radio's energy
and the wait for remote results are computed after the episode
([below](#energy-of-a-task)) and do not drain the battery. The node accepts no
new task once SoC ≤ SoC_min (`min_soc`); the tasks it already accepted run to
the end. The
model ignores rate and recovery effects; the kinetic battery model (KiBaM,
`manwell1993lead`) is noted for after 1.0.

## Radio energy of the UE

While the UE's radio transfers, its power is (`huang2012close`,
`narayanan2021variegated`):

P = α_u · R_u + α_d · R_d + β,  with R in Mbit/s, α in mW per Mbit/s, β in mW.

| Part | Energy | From the profile |
| --- | --- | --- |
| Transfer, α | α · bits / 10⁶ (mJ), whatever the transfer's duration | `alpha_up_mw_per_mbps`, `alpha_down_mw_per_mbps` |
| Transfer, β | β while any transfer is active: β_up with only uploads, β_down with only downloads, max(β_up, β_down) with both | `beta_up_mw`, `beta_down_mw` |
| Promotion | P_pro · T_pro, before a burst that starts from idle | `promotion_power_mw`, `promotion_ms` |
| Tail | P_tail · min(T_tail, gap to the next transfer) after each burst | `tail_power_mw`, `tail_ms` |

A burst is a run of transfers with no gap between them. A transfer that
starts while the tail runs pays no promotion; one that starts when the gap is
T_tail or more does. The UE has one timer per radio, (UE, radio): a transfer
on NR does not touch LTE's tail.

The input is the start, end, size and radio of each transfer. Each transfer is
charged its α energy, an equal share of β with the transfers active at the
same time, the promotion if it opened a burst from idle, and the tail if it
was the last to end in its burst; so the energy of the radio adds up to the
energy of its transfers. Given an instant, a tail still running there is
counted up to it.

## Tasks in an episode

`EdgeCoSim` (`src/deltasim/edge/cosim.py`) runs one episode of the edge. Each
UE that generates tasks has its own node (`ue-<imsi>`, with the experiment's
`ue_profile`), and each host of `edge.hosts` one node with its profile.

**Arrivals.** Every task of the episode is drawn before it starts, from the
episode seed ([Arrivals](#arrivals)), at `start_ms` plus the drawn instants, up
to the end of the episode. ns-3 is asked to pause at each arrival.

**Where it runs.** At its arrival a task goes where the placement table says.
Agents set the table with `SetPlacement(imsi, target, task_class)`: an action
decided at t_dec takes effect at t_apply = t_dec + its delay
([time model](../explanation/time-model.md)) and holds for the tasks that
arrive strictly after t_apply, so a task arriving at that very instant keeps
the earlier target. Before any action every task runs on the device; when
several actions match a task, the one applied last wins (the latest t_apply,
then the latest action id). A task already on its way keeps its target.

**Decided per task.** With an agent that decides per task
([agents](agents.md#deciding-per-task)), the table is not used: at its
arrival the task is handed to the agent, with the edge's state at that
instant (`obs.edge`), and waits on its UE until the decision reaches it,
t_leave = arrival + d_obs + agent wait + Δ + d_action, the agent wait being 0
unless the agent is still deciding an earlier task
([time model](../explanation/time-model.md#a-busy-agent)). It then leaves
for the target the agent chose. A decision due at or after the end of the
episode leaves the task on its UE, `unfinished`.

**Phases.** A task leaves its UE's wait for a decision at t_leave, which is
its arrival unless an agent decides per task. A task on the device then joins
its UE's queue; its start and end are known at once
([Queue of a node](#queue-of-a-node)), and it never touches the network. A
remote task is sent over TCP at t_leave (a 16-byte header, then D_in bytes).
When its last byte reaches the host, it joins the host's queue, and its result
(a 12-byte header, then D_out bytes) leaves when its execution ends. Its
latency ends when the last byte of the result reaches the UE:

latency = decision + upload + queue + execution + download

for a remote task, and decision + queue + execution for a local one, with
decision = t_leave − arrival (0 without a decision per task); `tasks.csv` has
each part, and a test checks that they add up.

**Deadline.** With a `deadline_ms` in the task class, a task meets it if its
result arrives by arrival + deadline. A refused task misses it, and so does an
unfinished one whose deadline passed before the end of the episode.

### Energy of a task

The UE's energy for one task follows Kumar and Lu (`kumar2010cloud`): run
locally, the UE pays the computation; offloaded, it pays the radio and idles
while it waits for the result.

| Part (`tasks.csv`) | Local task | Remote task |
| --- | --- | --- |
| `ue_compute_j` | total energy of the task on the UE's profile, (p_i + P_idle / c) · t_exec ([Power and energy](#power-and-energy-of-a-node)) | empty |
| `ue_radio_transfer_j`, `ue_radio_promotion_j`, `ue_radio_tail_j` | empty | the radio energy of its upload and download ([Radio energy](#radio-energy-of-the-ue)) |
| `ue_wait_j` | empty | P_idle of the UE × (latency − decision − upload − download): the UE idles while the task waits and runs on the host. The wait for a decision per task is left out: the UE is not waiting for a result yet |
| `host_incremental_j` | empty | p_i · t_exec on the host's profile: what the task adds above the host's idle power |

`ue_total_j` is the sum of the UE's parts; the host's energy stays apart.
`summary.csv` adds up `ue_total_j` over the episode's tasks (`ue_energy_j`).

**Split between NR and LTE.** With EN-DC a transfer can go over both radios.
ns-3 records, per transfer, the transport-block (TB) bytes the UE's PHY sent or
received on each radio between its start and end (`edge_transfers.csv`).
DeltaSim splits the transfer's bytes (header and body) in the same proportion,
NR = round(bytes × TB_NR / (TB_NR + TB_LTE)) and LTE the rest, and gives the
radio model one transfer per radio with bytes, with the same start and end.
The TB bytes also count the UE's other traffic in that interval, so they serve
only as a proportion. A finished transfer with no TB bytes on either radio is
an integrity problem, and the episode fails.

**The end of the episode.** A task with no result by the end is `unfinished`:
instants after the end are left empty, it has no latency, and its energy
covers only what happened before the end (a transfer still running is cut
there, and so is its tail). The SimPy clock runs to the end of the episode
after ns-3's last pause, so a local task that ends in between is `ok`.

**Checks.** `EdgeCoSim` checks that every transfer it asked for is in
`edge_transfers.csv` with the right UE, host, size, start and end, and no
other; the actions it applied go to `actions.csv` like ns-3's. A problem marks
the episode as failed, with the reason in `episode.json`.

## LLM profiles

An LLM profile (`type: llm`) gives the time and the power of an agent's LLM
calls on one device (ADR-0003, decision 5). It names a model's file, an
entry of `data/registry.toml`, and a device profile, which must be the
device of the node the agent runs on (`runs_on`). Δ_inf of a decision with
calls i = 1, ..., m:

| Mode | Δ_inf | From the profile |
| --- | --- | --- |
| Measured | m · t_0 + Σ n_in,i / r_p + Σ n_out,i / r_d | `t0_ms`, `prefill_tokens_per_s`, `decode_tokens_per_s`, fitted to a server's timings |
| Theoretical | 2 · P · Σ n_in,i / (η_F · F) + S · Σ n_out,i / (η_B · B) | `model.params` (P), the weights' bytes (S), `peak_flops` (F), `memory_bandwidth_bytes_per_s` (B), `efficiency_flops` (η_F), `efficiency_bandwidth` (η_B) |

The theoretical mode is a roofline (`williams2009roofline`): prefill is
compute-bound, about 2P operations per token with P the parameters outside
the embeddings (`kaplan2020scaling`, Section 2.1), and decode is
memory-bound, every token reading the S bytes of the weights
(`yuan2024llm`, Section 2.2). S is `model.bytes`, or else the registry's
size of the file. Both modes leave out the terms that grow with the context,
so a decode token costs the same whatever the prompt's length: on the
author's machine, a decode token cost 2 to 5% more at 512 tokens in than at
128 ([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), the spike's
result). A measured profile records the token ranges it was fitted on
(`fitted_n_in`, `fitted_n_out`); a call outside them is marked in
`decisions.csv` (`outside_fit`).

n_in and n_out are the `usage` of the answer. t_0, prefill and decode are
each rounded to the nanosecond. The power the inference adds is p_i, as for
a task:

- on a theoretical device, its power model with one task running: κ · n_t ·
  f³, or (P_max − P_idle) / c;
- on a measured device, whose power is given per task class, `power_w`, the
  device's average power during an inference, less P_idle (it must be at
  least P_idle).

Its energy is p_i · Δ_inf, in `decisions.csv` (`energy_j`) and, when the
agent runs on a node, in the node's energy too.

## Profile library

In `configs/profiles/`. Each value's source, with the place in the paper, is
in the file.

### Measured devices (UE)

MobileNetV2 (`mobilenetv2-224`), one inference at a time (one slot).
Time and energy from DeepEdgeBench (`baller2021deepedgebench`, Fig. 4 and
Fig. 5, totals for 5000 inferences divided by 5000), idle power from its
Table III. The ceiling is the board's specified power under load
(`suzen2020benchmark`, Table I).

| Profile | Runtime | t_exec | E_task | P_idle | Ceiling |
| --- | --- | --- | --- | --- | --- |
| `jetson-nano-tensorrt` (default UE in tests) | TensorRT, GPU | 23.7 ms | 0.164 J | 1.391 W | 10 W |
| `jetson-nano-cpu` | TensorFlow Lite, CPU | 181 ms | 0.628 J | 1.391 W | 10 W |
| `raspberry-pi-4-fp32` | TensorFlow Lite, CPU, float32 | 193 ms | 0.743 J | 2.643 W | 7.3 W |
| `raspberry-pi-4-int8` | TensorFlow Lite, CPU, int8 | 128 ms | 0.451 J | 2.643 W | 7.3 W |
| `coral-dev-board` | TensorFlow Lite, Edge TPU, int8 | 4.16 ms | 0.0185 J | 3.081 W | none |
| `tinker-edge-r` | RKNN-Lite, NPU, int8 | 19.3 ms | 0.115 J | 4.932 W | none |

### Theoretical devices (MEC)

Servers with two Intel Xeon CPUs, linear power model. Idle and maximum power
and the number of cores from epcAware (`zakarya2022epcaware`, Table 4,
p. 1643, from SPECpower_ssj2008); the clock from the CPU's specification.
Two slots, one task per CPU on its cores, and one MAC per cycle per core are
hypotheses.

| Profile | Cores | Clock (source) | P_idle | P_max | t_exec of `mobilenetv2-224` |
| --- | --- | --- | --- | --- | --- |
| `xeon-e5430` | 8 (2 × 4) | 2.667 GHz (TechPowerUp, secondary) | 166 W | 265 W | 28.1 ms |
| `xeon-e5507` | 8 (2 × 4) | 2.266 GHz (TechPowerUp, secondary) | 67 W | 218 W | 33.1 ms |
| `xeon-e5645` (default MEC in tests) | 12 (2 × 6) | 2.40 GHz base (Intel) | 63.1 W | 200 W | 20.8 ms |

`example-theoretical` is a made-up quad-core device with the CMOS model and a
battery, every value a hypothesis: copy it to start a profile.

`ryzen-5-5500` is the author's desktop, the machine the F3 spike measured
LLMs on: 6 cores from the spike's `machine.json`, the base clock (3.6 GHz)
of AMD's specification, as the author gave it on 2026-12-26, and a linear
power model whose idle power (30 W) and maximum power (95 W, the idle power
plus the specified TDP of 65 W) are hypotheses: no power meter measured
them. It has no `ops_per_cycle`, so it runs LLM profiles only, not the task
classes.

### LLM profiles

| Profile | Mode | Model | Device | Values |
| --- | --- | --- | --- | --- |
| `qwen3-1-7b-ryzen-5-5500` | measured | Qwen3-1.7B, Q4_K_M | `ryzen-5-5500` | t_0 1.722 ms, r_p 224 tokens/s, r_d 27.81 tokens/s, fitted on 128–512 tokens in and 16–128 out |
| `qwen3-8b-ryzen-5-5500` | measured | Qwen3-8B, Q4_K_M | `ryzen-5-5500` | t_0 1.659 ms, r_p 49.34 tokens/s, r_d 6.945 tokens/s, fitted on the same ranges |
| `example-llm-theoretical` | theoretical | Qwen3-1.7B, Q4_K_M | `example-theoretical` | P 1.4 × 10⁹ (model card), F 2.4 × 10¹⁰ FLOP/s, B 1.7 × 10¹⁰ bytes/s, η_F 0.5, η_B 0.6 |
| `qwen3-1-7b-xeon-e5645` | theoretical | Qwen3-1.7B, Q4_K_M | `xeon-e5645` | F 1.152 × 10¹¹ FLOP/s and B 3.2 × 10¹⁰ bytes/s (hypotheses), η_F 0.907, η_B 0.929: r_p 37.3 tokens/s, r_d 23.2 tokens/s |
| `qwen3-1-7b-raspberry-pi-4` | theoretical | Qwen3-1.7B, Q4_K_M | `raspberry-pi-4-fp32` | F 4.8 × 10¹⁰ FLOP/s, B 1.28 × 10¹⁰ bytes/s (a hypothesis), the same η, `power_w` 3.85 W (a hypothesis): r_p 15.5 tokens/s, r_d 9.27 tokens/s |

The measured values come from the spike's fit, `{study, where}` sources into
`studies/f3-spike/results/author-machine/fit-128-512.json`; llama.cpp build
b13597 on CPU, one request at a time, without reusing the prompt's prefix.
`example-llm-theoretical` is there to copy: its device values are
hypotheses, and with so small an F its prefill (4.3 tokens/s) is slower
than its decode (8 tokens/s), which a device with vector units would not
show.

The two profiles of scenario B take their efficiencies from the author's
measurement of Qwen3-1.7B on the Ryzen 5 5500: η_F = 2 · P · r_p / F_Ryzen
and η_B = r_d · S / B_Ryzen, with F_Ryzen = 6 cores × 3.6 GHz × 32 FP32 FLOP
per cycle (two 256-bit FMA units, a hypothesis) and B_Ryzen = two channels of
DDR4-2400, 38.4 GB/s (the author's two modules, read with `dmidecode`): the
measured decode reads the weights at 93 % of that peak. The same η predicts the measured Qwen3-8B (P 6.95 ×
10⁹, its model card): 45.1 tokens/s of prefill against 49.3 measured (−9 %)
and 7.09 tokens/s of decode against 6.95 (+2 %)
(`tests/unit/test_scenario_b_profiles.py`). Carried to the Xeon E5645, which
has SSE and no AVX, and to the Cortex-A72 of the Raspberry Pi 4, η is an
assumption: llama.cpp's kernels for those cores are slower, so the Δ they
give is a lower bound. The A72's 8 FP32 FLOP per cycle come from Arm's
optimization guide (a 4-lane fused multiply-add per cycle); the other device
values are hypotheses, each saying why in its source. With the token counts
of gate G3 (`studies/f3-gate`), a decision of the placement rApp (577 to 588
tokens in, 39 to 42 out) takes 17.2 to 17.5 s on the Xeon, and one of the
device agent (298 to 304 in, 10 or 11 out) 20.4 to 20.7 s on the Raspberry
Pi 4.

### Radios

| Profile | α_u | α_d | β_up / β_down | Promotion | Tail |
| --- | --- | --- | --- | --- | --- |
| `lte-huang2012` | 438.39 | 51.97 | 1288.04 / 1288.04 mW | 1210.7 mW, 260.1 ms | 1060 mW, 11 576 ms |
| `nr-mmwave-narayanan2021` | 9.42 | 1.81 | 5400 / 5000 mW | 1494 mW, 1907 ms | 1092 mW, 10 500 ms |

α in mW per Mbit/s. LTE: Table 4 (α, β) and Table 3 (promotion, tail) of
`huang2012close`, p. 232. NR mmWave (NSA, Galaxy S20 Ultra):
`narayanan2021variegated`, α from Table 8 (p. 625), β from Fig. 11 (p. 616),
tail power from Table 2 (p. 615), timers from Table 7 (p. 624).

## Limits and choices

- **Promotion and tail are bookkeeping.** ns-O-RAN never releases the UE's
  RRC connection (ADR-0002), so in ns-3 the radio never goes idle and no
  transfer waits for a promotion. DeltaSim counts their energy in Python from
  the instants of each transfer; it adds no delay.
- **One timer per (UE, radio).** LTE and NR have their own promotion and
  tail. A real phone's RRC state machine for EN-DC is more complex.
- **The 5G β is read from a figure.** Narayanan et al. give β only in Fig. 11;
  DeltaSim reads about 5.4 W up and 5.0 W down. It is approximate and is the
  power of the whole phone without the screen, not of the radio alone.
- **The NR promotion power is a choice.** The paper gives the promotion's
  duration (Table 7) but no power for it; DeltaSim uses the power of the 4G to
  5G switch (Table 2, 1494 mW).
- **DeepEdgeBench's time and energy come from two series.** Fig. 4 (time) is
  a run of 5000 inferences; Fig. 5 (energy) is a separate power run of
  5 × 1000. DeltaSim takes each from its figure, with the totals of the
  authors' data in each source's note. For the Jetson Nano with TF-TRT the
  two series differ (20.6 ms against 49.6 ms per inference), and combining
  them gives 17.8 W, above the board's 10 W: that profile is left out, and the
  ceiling warning exists for such cases.
- **The ceilings are specifications.** Süzen et al. give the boards' power
  under load as specified power modes, not measurements; DeltaSim uses them
  only for the ceiling warning, never as idle or maximum power.
- **A UE is a phone's radio with a board's computer.** The radio profiles
  were measured on phones, the device profiles on development boards.
- **Turning MAC into cycles on the MEC is a hypothesis.** No inference time of
  these servers is at hand (ADR-0002), so one MAC per cycle per core and one
  task per CPU are hypotheses, written in each file.
- **The Xeon clocks.** Two of them come from TechPowerUp, a secondary
  source; the E5645's from Intel. epcAware's Table 4 also lists MIPS (2830,
  2533, 2400), which match the clock only for the E5645; DeltaSim uses the
  clocks.
- **Energy is accounted the same way in every mode:** the node's energy is
  P_idle · T plus the incremental energy of its tasks, and each task reports
  both its incremental and its total energy.
- **The end of a task is known when it arrives.** That holds for FIFO with
  known times; processor sharing would need the pauses of ADR-0002,
  decision 1, at every change.
- **Unfinished tasks (censoring).** Tasks without a result by the end of the
  episode are `unfinished` and stay out of `latency_mean_ms`. Under a heavy
  load this pulls the mean down; `tasks` and `tasks_ok` sit next to it so that
  the censoring shows.
- **TCP changes the KPMs.** The edge's handshakes and ACKs share the cells
  with the rest of the traffic ([edge protocol](edge-protocol.md)), so the KPMs
  of an experiment with the edge are not comparable one to one with those of
  one without it.
- **Synchronised periodic arrivals.** With `periodic` and the same
  `offset_ms`, every UE sends at the same instant; the examples use `poisson`.
- **The battery does not see the radio.** During the episode the SoC counts
  the UE's idle and compute energy; the radio and the wait appear in
  `tasks.csv` but do not drain the battery.
- **TB bytes are approximate.** They include the UE's other traffic and HARQ
  retransmissions, so a task's split between NR and LTE is an estimate.
- **The radio is active for the whole transfer.** A transfer runs from the
  instant its bytes are written to the socket to the instant its last byte
  reaches the other end, which includes the host link's delay and TCP's
  dynamics; the radio model counts β over all of it, an upper bound on the
  time the radio is active.
- **Only the tasks' transfers count in the radio model.** Promotion and tail
  are computed from the tasks' transfers alone, as if the UE had no other
  traffic: the energy is what the tasks add, in the spirit of Kumar and Lu.
  In scenario A the UE also receives a constant downlink flow, which in a
  real phone would keep the radio connected.
- **The hosts' links in scenario A have no source.** They are test values,
  the same as the ns-3 tests of the edge; experiments of the dissertation need
  sourced values (F3).

## Extensions, designed and not implemented

Designed so that they fit, left out of the code until the dissertation needs
them:

- **Roofline time** (`williams2009roofline`): t_exec = max(W_ops / (η·P_peak),
  Q / B_mem) for accelerators, in the theoretical mode.
- **Admission by memory** (as in EdgeSimPy, `souza2023edgesimpy`): a task
  waits until Σ M_i + M ≤ M_node.
- **Processor sharing:** the running tasks share the node, and ends move at
  every arrival.
- **Measured time drawn from a distribution**, in place of the mean.
- **Result quality** (accuracy, for example; ADR-0002, decision 10): a value
  per task from a table of the researcher, through an optional plugin.
- **Energy per token** of an LLM profile (ADR-0003, decision 5): joules per
  token of prefill and of decode, measured on the device, in place of the
  node's power model.
- **A late `SetLteSplit`**: with d_obs > 0 on a node, an agent's decision is
  sent at t_dec + d_obs, after ns-3 has left the step's pause, and the
  `ControlBridge` would need to take a split there (a change in ns-3's C++).
- **A context term** in the LLM profiles: a decode token that costs more as
  the prompt grows (`wilkins2024offline`, Section 6.2).
- **Kinetic battery** (`manwell1993lead`) and **device temperature with
  throttling** (`skadron2003temperature`): noted for after 1.0.
