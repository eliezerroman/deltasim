# Scenario A calibration (F1)

**Question.** Does scenario A leave room for an agent that adapts each UE's
LTE/NR split? Gate G1 asks an adaptive agent to beat the best fixed split; if
one fixed split is already as good as any adaptation, G1 cannot be passed or
failed in a meaningful way. If the defaults leave no room, which load does?

**What it runs.** The built-in `fixed-split` agent (every UE with the same LTE
share, set once) over a grid of offered load × LTE share × seed, with the
outcome measured at the UEs (`outcome.csv`, `summary.csv`).

| Factor | Values |
| --- | --- |
| UEs | 6 (scenario A default) |
| Packet interval per UE | 1000 µs (default), 800, 667, 571, 500: 61 to 123 Mb/s offered in all |
| LTE share | 0, 0.25, 0.4, 0.5, 0.6, 0.75, 1 |
| Seeds | 1, 2, 3 |
| Simulated time | 10 s |

105 runs, about 50 minutes with 4 runs at a time. The loads come from a pilot
(seed 1, 5 s, shares 0, 0.5 and 1, intervals 1000, 500 and 333 µs): LTE alone
carried at most about 69 Mb/s and NR alone about 47 Mb/s, whatever the load.
Below about 69 Mb/s LTE alone carries everything; above about 116 Mb/s no
split can. The grid covers the range in between, with finer shares around the
split that balances the two (about 0.6).

## Running it

```bash
uv run python studies/f1-calibration/sweep.py --jobs 4
uv run python studies/f1-calibration/analyze.py
```

`sweep.py` runs the grid four runs at a time (one per core is the most that
helps: each ns-3 run uses one core) and can be stopped and started again;
finished points are kept. `--dry-run` lists what is left. `analyze.py` writes
`points.csv`, `per_ue.csv` and `report.md` in `runs/f1-calibration/` and
prints the report. With Docker, the container needs the `studies/` folder too:

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-calibration/sweep.py --jobs 4
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-calibration/analyze.py
```

## How to read the report

- **Table 1** gives every fixed split per load: throughput, delay (one-way, at
  the application) and delivery, averaged over seeds.
- **Table 2** estimates the room to adapt for each load and seed. *Best fixed*
  is the split with the lowest delay among those that deliver at least 99% of
  the packets. *Per UE* lets each UE keep its own best fixed split; *per UE and
  period* lets every UE take the best split in every 100 ms period.
  *Switches* is how often that best split changes from one period to the next.
  Both combine runs in which the other UEs had other splits, so they are
  indicators of room, not results an agent could reach exactly.

## Results

Filled in when the study has run.
