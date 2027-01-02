# Run a parameter sweep

<!-- docs-test: image -->

A sweep runs one experiment over a grid of values and seeds, several runs at a
time, and picks up where it stopped after Ctrl-C, a crash or a reboot. This
guide writes a sweep file, rehearses it, runs it, stops and resumes it, and
joins its results into one table: `deltasim sweep` runs it, `deltasim collect`
makes the table. The fields of the file, the folders and the columns are in
the [sweep reference](../reference/sweeps.md).

The commands below run DeltaSim in the container of
[tutorial 01](../tutorials/01-first-experiment.md):

```bash
ds() { docker compose -f docker/compose.yaml run --rm deltasim deltasim "$@"; }
```

With ns-3 built from source ([how-to](build-from-source.md)), use
`ds() { uv run deltasim "$@"; }` instead.

## 1. Write the sweep file

`configs/sweeps/cell-radius.yaml` runs the fixed-placement baseline of
[tutorial 03](../tutorials/03-edge-offloading.md) at three sizes of the square
where the UEs walk, on four seeds:

```yaml
schema_version: 1
name: cell-radius
description: Task latency of the fixed-placement baseline against the size of the cell.
experiment: configs/experiments/f2-fixed-placement.yaml
set:
  scenario.params.sim_time_s: 10
  edge.tasks.0.arrival.rate_hz: 0.5
factors:
  scenario.params.cell_radius_m: [100, 200, 400]
seeds: [1, 2, 3, 4]
```

The keys are those of `deltasim run --set`. `set` changes every run, each
factor takes each of its levels, and every combination runs on every seed:
3 radii × 4 seeds = 12 runs. A second factor multiplies them again. For
configurations that are not a grid, `variants` names groups of changes, each
crossed with the factors; this one would compare the MEC host with the cloud
at every radius, 24 runs:

```yaml
variants:
  mec: {set: {agents.0.params.target: mec}}
  cloud: {set: {agents.0.params.target: cloud}}
```

## 2. Check it

`--dry-run` resolves every run as `deltasim run` will and lists them in the
order they will run, without running anything:

```bash
ds sweep configs/sweeps/cell-radius.yaml --dry-run
```

```text
Checking 12 runs of configs/sweeps/cell-radius.yaml...
12 runs, 0 done, 12 left to run:
  cell_radius_m=100/s1
  cell_radius_m=200/s1
  cell_radius_m=400/s1
  cell_radius_m=100/s2
…
  cell_radius_m=400/s4
```

A key that does not exist, or a level out of range, stops the sweep here and
names the point. The runs go seed by seed, so a sweep stopped halfway has
every radius on its first seeds.

## 3. Rehearse it

Two simulated seconds a run check the whole chain in a minute or two. `--set`
changes every run, so the rehearsal goes in a folder of its own:

```bash
ds sweep configs/sweeps/cell-radius.yaml --set scenario.params.sim_time_s=2 --output-root runs/rehearsal
```

```text
Checking 12 runs of configs/sweeps/cell-radius.yaml...
12 runs: 0 already done, 12 to run, … at a time
…
12 runs in … min, … per hour with … at a time: 12 ok, 0 failed.
The table: deltasim collect runs/rehearsal/cell-radius
```

## 4. Run it

```bash
ds sweep configs/sweeps/cell-radius.yaml
```

```text
Checking 12 runs of configs/sweeps/cell-radius.yaml...
12 runs: 0 already done, 12 to run, … at a time
[   … min] 1/12 cell_radius_m=…: ok in … s; about … left
…
12 runs in … min, … per hour with … at a time: 12 ok, 0 failed.
The table: deltasim collect runs/sweeps/cell-radius
```

Each run is a `deltasim run` in a folder of its own,
`runs/sweeps/cell-radius/<point>/s<seed>/`, with its output in `log.txt`
there; a line is printed as each run ends, with an estimate of the time left.
`--jobs` sets how many run at a time; by default, as many as the CPUs the
container may use. Each run of ns-3 uses one core and less than 0.2 GB of
memory in scenario A (about 0.3 GB in scenario B with 32 UEs). On a 4-core
cloud machine this sweep takes 2.5 minutes, 4 runs at a time; see
[performance](../explanation/performance.md#sweeps) for the measurements.

A run that fails does not stop the others. At the end the sweep lists the
failed runs, with the error and the path of their `log.txt`, and exits with
1; the same command runs them again.

## 5. Stop it and resume it

Ctrl-C stops the runs in progress and ends the sweep. The same command
resumes it: the runs that ended ok count, and the folders of the others are
deleted and their runs made again. The same holds after a crash, a reboot or
`docker stop`. The rehearsal shows it: delete a run's folder, as a crash in
the middle of it would leave it, and run the sweep again:

```bash
rm -r runs/rehearsal/cell-radius/cell_radius_m=400/s4
ds sweep configs/sweeps/cell-radius.yaml --set scenario.params.sim_time_s=2 --output-root runs/rehearsal
```

```text
Checking 12 runs of configs/sweeps/cell-radius.yaml...
12 runs: 11 already done, 1 to run, 1 at a time
[   … min] 1/1 cell_radius_m=400/s4: ok in … s
1 run in … min, … per hour with 1 at a time: 1 ok, 0 failed.
The table: deltasim collect runs/rehearsal/cell-radius
```

A sweep can run for hours. To leave it running without a terminal (over ssh,
say), start it in the background with a name, and stop it by that name:

```text
nohup docker compose -f docker/compose.yaml run --rm -T --name cell-radius deltasim \
    deltasim sweep configs/sweeps/cell-radius.yaml > sweep.log 2>&1 &
docker stop cell-radius
```

Without a terminal, Ctrl-C ends only `docker compose`, and the sweep goes on in
its container: `docker stop` is the way to stop it.

If the sweep file, or the experiment it names, changes after some runs ended,
the sweep refuses to start and lists those runs: the table would mix two
configurations. Give the sweep another `name` (or `--output-root`) to keep
both, or delete the folders it lists to run them again.

## 6. Make the table

```bash
ds collect runs/sweeps/cell-radius
```

```text
12 runs: 12 ok, 0 failed, 0 not run; wrote runs/sweeps/cell-radius/results.csv
```

`results.csv` has one row per run: its point, a column per factor, its seed,
the columns of `summary.csv` and where the run came from. The mean task
latency at each radius:

```bash
awk -F, 'NR == 1 {for (i = 1; i <= NF; i++) col[$i] = i; next}
  {r = $col["scenario.params.cell_radius_m"]; sum[r] += $col["latency_mean_ms"]; n[r]++}
  END {for (r in sum) printf "%s m: %.1f ms over %d seeds\n", r, sum[r] / n[r], n[r]}' \
  runs/sweeps/cell-radius/results.csv | sort -n
```

```text
100 m: 361.4 ms over 4 seeds
200 m: 538.3 ms over 4 seeds
400 m: 1053.9 ms over 4 seeds
```

The larger the square, the farther the UEs walk from the gNB and the
longer their uploads take. The `run_dir` column names the folder of each run's episode, with its
`tasks.csv` and the other files of the [outputs reference](../reference/outputs.md).
`collect` exits with 1 while some runs are not ok, and says how many.

## Tips

- Runs that ask an LLM (`--llm-cache record`) may record at once into the
  same cache: when two ask the same question, the answer stored first is the
  one both use. With one LLM server, the runs wait for it in turn, so a few
  jobs are enough.
- A sweep of the replay backend needs no ns-3: each run takes a fraction of a
  second, handy for trying an agent over many parameter values.
- Each run of this sweep leaves about 3 MB in `runs/`. To keep `runs/` on
  another disk, make it a link to a folder there before the first run:
  `ln -s /mnt/data/deltasim-runs runs`.
