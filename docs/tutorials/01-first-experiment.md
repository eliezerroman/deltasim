# Tutorial 01 · Your first experiment

<!-- docs-test: image -->

You will run scenario A with an agent that does nothing, read what DeltaSim
wrote, and check that the same seed gives the same network. About 20 minutes
plus the image download.

You need: Linux x86-64, Docker with Compose, 8 GB of RAM, a terminal.

## 1. Get DeltaSim

```bash
git clone https://github.com/eliezerroman/deltasim.git
cd deltasim
docker compose -f docker/compose.yaml pull
```

## 2. Check the experiment before running it

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim validate configs/experiments/f0-noop.yaml
```

Expected: `configs/experiments/f0-noop.yaml: ok (2 seed(s), 99 control steps each)`.
Ten simulated seconds at one step every 100 ms are 100 periods; ns-3 stops at
the end of the last one before reporting it, so the agent acts 99 times.
Now break it on purpose, with a typo:

<!-- docs-test: fails -->
```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim validate configs/experiments/f0-noop.yaml --set scenario.params.uess=3
```

DeltaSim stops before starting ns-3 and says
`scenario.params.uess: not a parameter of scenario 'scenario-a'; did you mean 'ues'?`.

## 3. Run it

Two seeds of 10 simulated seconds each: about half a minute per seed on a
6-core desktop (3 wall seconds per simulated second); see
[performance](../explanation/performance.md).

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f0-noop.yaml
```

The last line prints the run directory, for example
`runs/f0-noop/20270108T142233Z-3f9c2a1: ok`.

## 4. Read the results

```text
runs/f0-noop/20270108T142233Z-3f9c2a1/
├── manifest.json          versions, hashes, seeds, status
├── config.resolved.yaml   the full configuration that ran
├── summary.csv            one row per seed
└── seed-0001/
    ├── episode.json       ns-3 command line, KPM file hashes
    ├── steps.csv          one row per 100 ms control step
    ├── observations.csv   what the agents received at each step, next to the truth
    ├── outcome.csv        throughput and delay per UE and period, measured at the UEs
    ├── actions.csv        what the agents asked for and when ns-3 applied it
    ├── decisions.csv      every decision of every agent and its Δ
    └── ns3/<id>/          raw ns-O-RAN output (du-cell-2.txt, cu-up-cell-1.txt, ...)
```

Every column is described in the [output reference](../reference/outputs.md).
Open `summary.csv`: `wall_per_sim_s` tells how many wall seconds one simulated
second costs on your machine, and `dl_throughput_mbps`, `dl_delay_ms` and
`dl_delivery` tell how the network did. The noop agent changes nothing, so
`actions.csv` has only its header.

## 5. Same seed, same network

```bash
docker compose -f docker/compose.yaml run --rm deltasim \
    deltasim run configs/experiments/f0-noop.yaml --set 'seeds=[1]'
```

Compare `kpm_sha256` for seed 1 in both `summary.csv` files: they are equal.
Change the seed and they differ. This is gate G0, also automated in
`tests/regression/test_determinism.py`.

Your hashes should also match ours: seed 1 starts with `b1c7e667` and seed 2
with `b4dfce29`, on the machines and builds we tried. The
[reference table](../explanation/performance.md#reference-kpm-hashes) has the
full values.

## Next

- Change `scenario.params.ues` or `sim_time_s` and rerun.
- Read the [architecture](../explanation/architecture.md) to see what happened
  at each step.
- Write an agent of your own on a recorded run, then measure it in ns-3:
  [tutorial 02](02-agent-without-ns3.md).
