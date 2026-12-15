# Degradations (reference)

A degradation changes what passes between the network and the agents:
values become noisy or coarse, reports get lost or arrive late, actions
arrive late. The environment keeps the true observation; agents get the
degraded copy. Source of truth: `src/deltasim/degradations/`. Configure them
in the experiment's `degradations` list
([configuration](configuration.md#degradations)); write your own with
[Add a degradation](../how-to/add-a-degradation.md). How delays and the
agents' decision times combine is explained in the
[time model](../explanation/time-model.md).

## Built-in degradations

Each has a file in `configs/degradations/` with the same name, to use as
`ref` and override with `params`.

| `kind` | Stage | Params | What the agent gets |
| --- | --- | --- | --- |
| `obs-noise` | measure | `field`, `sigma` (≥ 0, in the field's unit) | The field plus sigma × N(0, 1), drawn for every report. A report delivered again keeps the noise it got the first time. 0 changes nothing. |
| `obs-quantization` | encode | `field`, `step` (≥ 0, in the field's unit) | The field rounded to the nearest multiple of `step`. A field encoded with b bits over a range R has a step of R / 2^b. 0 changes nothing. |
| `obs-loss` | transport | `probability` (0 to 1) | Each new UE report is lost independently. The agent keeps the last report that arrived, with its older `ue.t_ms`; a UE none of whose reports has arrived yet is absent from `obs.ues`. Cell reports are not affected. 0 changes nothing. |
| `obs-delay` | transport | `delay_ms` (≥ 0) | d_obs: the observation of t_k as if it arrived at t_k + `delay_ms`. Values unchanged; `obs.age_ms` grows by `delay_ms`, and every action decided on it takes effect `delay_ms` later. 0 changes nothing. |
| `action-delay` | action | `delay_ms` (≥ 0) | d_action: every action takes effect `delay_ms` later. The observation is unchanged. 0 changes nothing. |

`field` is a UE field read from a KPM column: `nr.sinr_db`,
`nr.buffer_bytes`, `lte.sinr_db`, `pdcp.tx_packets`, `pdcp.tx_mbps`,
`pdcp.lte_packets`, `pdcp.nr_packets` or `pdcp.delay_ms`
([observation reference](observation.md)). A missing value stays missing, a
count stays a whole number, and no value goes below the field's minimum (0
for counts, sizes, rates and delays). Derived fields follow: noise on
`pdcp.lte_packets` changes `pdcp.lte_share`.

## Rules every degradation follows

- **Order by stage.** Measure (error in the measured value), then encode
  (what reporting does to it), then transport (what happens on the way to
  the agents); after the agents, action (what happens to an action on its
  way to the network). Within a stage, the order of the experiment file. A
  lost report therefore keeps the noise it was measured with, and reordering
  the file changes nothing. `deltasim validate` prints the order.
- **Typed reports only.** With at least one observation degradation (any
  stage but action), `obs.kpm` and every `ue.raw` are empty, so the true
  value of a degraded field cannot be read from the raw rows. To use a
  column under degradation, promote it to a typed field
  ([observation reference](observation.md#adding-a-field)).
- **Delays move the action, not the observation.** ns-3 waits while the
  agents decide, so a delay is added to the instant the action takes effect
  ([time model](../explanation/time-model.md)). An action degradation may
  make an action later, never earlier.
- **Reproducible draws.** A random draw depends only on the episode seed, the
  degradation's name and what it is for (the UE and the report time). The
  same seed gives the same result on any machine; two levels of a
  degradation use the same draws (the noise at sigma 2 is exactly twice the
  noise at sigma 1, and the reports lost at probability 0.1 are also lost at
  0.3), which makes levels directly comparable; and a change in what the
  agents do, which changes the reports that follow, does not change the
  draws of other reports.
- **Names are unique** within an experiment, because they seed the draws and
  label the results. To use the same file twice, give an entry a `name`.

## Writing your own

| Base class | Write | For |
| --- | --- | --- |
| `ObservationDegradation` | `stage` (`Stage.MEASURE`, `ENCODE` or `TRANSPORT`) and `degrade(obs) -> Observation` | Any change to the observation. |
| `FieldDegradation` | `stage` and `degrade_value(value, report) -> float` | A change to one numeric UE field, value by value; parameter `field`. |
| `ActionDegradation` | `degrade(action, origin) -> Action` | A change to each action on its way to the network; `origin` holds `agent`, `k`, `t_ms` and `index`. |

All of them may define `check_params(params)` (problems reported by
`deltasim validate`), `reset(seed)` (state per episode) and `summary()`
(counters for `episode.json`), and draw random numbers with
`self.uniform(*key)` and `self.normal(*key)`. All are in
`deltasim.degradations`; the [how-to](../how-to/add-a-degradation.md) walks
through one of each kind.

## What a run records

| File | What it says about degradations |
| --- | --- |
| `config.resolved.yaml` | The list as resolved: `name`, `kind`, `params`, `labels`. |
| `manifest.json` | `degradations`: the same list, with the `labels`, for grouping results. |
| `seed-NNNN/episode.json` | `degradations`: counters of each, by name; `obs-loss` gives `reports` (new UE reports in the episode) and `reports_lost`, `action-delay` gives `actions`. |
| `seed-NNNN/observations.csv` | For every step and UE, each field as it really was (`nr.sinr_db`) and as the agents received it (`delivered.nr.sinr_db`), with the time of the report they got (`delivered.report_t_ms`) and d_obs (`delivered.age_ms`). |
| `seed-NNNN/actions.csv` | For every action, its delay in parts: `agent_delay_ms`, `obs_delay_ms` (d_obs), `decision_ms` (Δ) and `action_delay_ms` (d_action), which add up to `delay_ms`. |

`steps.csv`, `outcome.csv` and the KPM files always describe the true
network. `observations.csv` is the only file with what the agents received,
and the [output reference](outputs.md#observationscsv--one-row-per-control-step-and-ue)
describes every column.
