# Degradations (reference)

A degradation changes what agents receive: values become noisy or coarse,
reports get lost. The environment keeps the true observation; agents get the
degraded copy. Source of truth: `src/deltasim/degradations/`. Configure them
in the experiment's `degradations` list
([configuration](configuration.md#degradations)); write your own with
[Add a degradation](../how-to/add-a-degradation.md).

## Built-in degradations

Each has a file in `configs/degradations/` with the same name, to use as
`ref` and override with `params`.

| `kind` | Stage | Params | What the agent gets |
| --- | --- | --- | --- |
| `obs-noise` | measure | `field`, `sigma` (≥ 0, in the field's unit) | The field plus sigma × N(0, 1), drawn for every report. A report delivered again keeps the noise it got the first time. 0 changes nothing. |
| `obs-quantization` | encode | `field`, `step` (≥ 0, in the field's unit) | The field rounded to the nearest multiple of `step`. A field encoded with b bits over a range R has a step of R / 2^b. 0 changes nothing. |
| `obs-loss` | transport | `probability` (0 to 1) | Each new UE report is lost independently. The agent keeps the last report that arrived, with its older `ue.t_ms`; a UE none of whose reports has arrived yet is absent from `obs.ues`. Cell reports are not affected. 0 changes nothing. |

`field` is a UE field read from a KPM column: `nr.sinr_db`,
`nr.buffer_bytes`, `lte.sinr_db`, `pdcp.tx_packets`, `pdcp.tx_mbps`,
`pdcp.lte_packets`, `pdcp.nr_packets` or `pdcp.delay_ms`
([observation reference](observation.md)). A missing value stays missing, a
count stays a whole number, and no value goes below the field's minimum (0
for counts, sizes, rates and delays). Derived fields follow: noise on
`pdcp.lte_packets` changes `pdcp.lte_share`.

## Rules every degradation follows

- **Order by stage.** Measure (error in the measured value), then encode
  (what reporting does to it), then transport (what happens on the way).
  Within a stage, the order of the experiment file. A lost report therefore
  keeps the noise it was measured with, and reordering the file changes
  nothing. `deltasim validate` prints the order.
- **Typed reports only.** With at least one degradation, `obs.kpm` and every
  `ue.raw` are empty, so the true value of a degraded field cannot be read
  from the raw rows. To use a column under degradation, promote it to a
  typed field ([observation reference](observation.md#adding-a-field)).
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

## What a run records

| File | What it says about degradations |
| --- | --- |
| `config.resolved.yaml` | The list as resolved: `name`, `kind`, `params`, `labels`. |
| `manifest.json` | `degradations`: the same list, with the `labels`, for grouping results. |
| `seed-NNNN/episode.json` | `degradations`: counters of each, by name; `obs-loss` gives `reports` (new UE reports in the episode) and `reports_lost`. |

`steps.csv`, `outcome.csv` and the KPM files always describe the true
network. A per-step record of what each agent received next to the truth is
part of the log of F1.
