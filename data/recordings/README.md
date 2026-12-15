# Recordings for the replay backend

A recording is a run directory written by `deltasim run` with the ns3
backend. The replay backend delivers its KPM files again, step by step, as
ns-3 delivered them (see `docs/tutorials/02-agent-without-ns3.md`).

## scenario-a-noop

The reference run of gate G0: `configs/experiments/f0-noop.yaml`, seed 1,
10 s, recorded at commit 7ea05a8 with a clean tree (`manifest.json`). Its KPM
hash is `b1c7e667…`, the reference in `docs/explanation/performance.md`, and
`tests/unit/test_replay.py` checks that the files still give it.

It holds the run's own files (`config.resolved.yaml`, `manifest.json`,
`summary.csv`, and per seed `episode.json`, `steps.csv`, `actions.csv`,
`outcome.csv`) and, of ns-3's working directory, only the five KPM files the
replay reads; the other trace files were left out. Absolute paths in
`episode.json` and `manifest.json` are those of the machine that recorded it.

To make your own recording, run any experiment with the ns3 backend and point
`replay.run` at its run directory, for example `runs/f0-noop/<run>`.

License: CC-BY-4.0, like the rest of `data/`.
