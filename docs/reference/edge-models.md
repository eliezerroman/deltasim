# Edge models (reference)

The models of DeltaSim's edge (F2): tasks, their arrival, the time and energy
of computing them, the queue of each node, the battery and the radio energy
of the UE. Every formula has its units and its reference; the BibTeX keys are
in [`docs/references.bib`](../references.bib). Decisions:
[ADR-0002](../adr/0002-edge-and-offloading.md). Source of truth:
`src/deltasim/edge/`. File formats: [configuration](configuration.md#edge-files).

This page covers the Python core: it runs on its own, with no ns-3. Coupling
it to ns-3 (tasks sent over TCP, pauses at the end of each transfer), the
`edge:` section of experiments, `tasks.csv` and `edge_state.csv` come next
([roadmap](../../ROADMAP.md), F2).

## Time and units

Time is an integer number of nanoseconds, the unit of the SimPy clock.
Execution times are rounded to the nearest nanosecond (never below 1 ns), and
energies are computed from the rounded time. Every number in a file carries
its unit in its key: `idle_power_w`, `exec_time_ms`, `tail_power_mw`,
`d_in_bytes`.

## Sources of values

Every number in a profile or a task class is written `{value, source}`, and
the source is one of four kinds:

| Source | Fields | Use |
| --- | --- | --- |
| Paper | `doi`, `where`, optional `note` | A value from a paper, with the table, figure or page. The DOI must be in `docs/references.bib`. |
| Specification | `datasheet` (URL or title), `where`, optional `note` | A value from a datasheet or a specification page. A page that copies the manufacturer's data says so in `note` ("secondary source"). |
| Hypothesis | `hypothesis` (why) | A value the profile's author chose. A profile made only of hypotheses is valid. |
| Derived | `derived` (how) | A value computed from others, e.g. `224 x 224 x 3`. |

A value without a source, a bare number, a source with two kinds or none,
and a malformed DOI are refused when the file loads. `deltasim validate`
also refuses, inside the repository, a DOI that `docs/references.bib` does
not have; outside it, it says the DOIs were not checked.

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

E_used is the node's energy. The node accepts no new task once
SoC ≤ SoC_min (`min_soc`); the tasks it already accepted run to the end. The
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
- **Kinetic battery** (`manwell1993lead`) and **device temperature with
  throttling** (`skadron2003temperature`): noted for after 1.0.
