# Scenario A calibration (F1)

**Question.** Does scenario A leave room for an agent that adapts each UE's
LTE/NR split? Gate G1 compares an adaptive agent with a fixed split (50/50 in
the roadmap); for the comparison to say something, the agent should also have
room against the best fixed split: if one fixed split is already as good as
any adaptation, beating 50/50 says little. If the defaults leave no room,
which load does?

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
uv run python studies/f1-calibration/sinr.py
```

`sweep.py` runs the grid four runs at a time (one per core is the most that
helps: each ns-3 run uses one core) and can be stopped and started again;
finished points are kept. `--dry-run` lists what is left. `analyze.py` writes
`points.csv`, `per_ue.csv` and `report.md` in `runs/f1-calibration/` and
prints the report. `sinr.py` reads the same runs as an agent would and writes
`sinr.md` there (below, [NR SINR as a signal](#nr-sinr-as-a-signal)). With
Docker, the container needs the `studies/` folder too:

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-calibration/sweep.py --jobs 4
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-calibration/analyze.py
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-calibration/sinr.py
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

Run on 2026-12-14 (105 runs, all ok, 44 minutes with 4 runs at a time on 4
cores). The full tables are in [results/report.md](results/report.md), the
numbers in [results/points.csv](results/points.csv) and
[results/per_ue.csv](results/per_ue.csv). The same seeds give the same numbers
on any machine (gate G0).

1. **NR is the weaker and the more variable layer.** LTE alone carries about
   70 Mb/s with every seed (69.5 to 70.3); NR alone carries 31 to 56 Mb/s
   depending on the seed, that is on where the UEs walk and whether they see
   the gNB. Both have 20 MHz; NR is at 3.5 GHz, in a street-canyon channel, with
   single-element antennas.
2. **At the default load (61 Mb/s) there is little to adapt.** LTE alone
   delivers 99.6% of the packets, and sending everything over LTE is the best
   fixed split with every seed. Room: +0.3% of packets with a split per UE,
   +2.2% with a split per UE and period, about 1 ms of delay out of 16 ms
   (10 ms of which is the fixed link to the remote host).
3. **Between 77 and 108 Mb/s no fixed split delivers 99%**, and the best one
   changes with the seed (LTE share 0.4 to 0.75; throughput is flat between
   0.6 and 0.75). Room grows with the load: +0.7% to +2.1% with a split per UE,
   +2.3% to +4.9% per UE and period, where 13% to 32% of the UE-periods have a
   clearly better split than the best fixed one.
4. **At 123 Mb/s**, above the about 116 Mb/s that LTE and NR carry together,
   the room is largest (+3.0% per UE, +6.0% per UE and period), but every split
   loses at least 15% of the packets.
5. **Seeds differ more than splits.** At 92 Mb/s the best fixed split delivers
   83.6 to 89.2 Mb/s depending on the seed, a wider range than the room
   itself. Gate G1 must compare an agent with the baseline on the same seeds
   (paired), with more than three of them.

The room figures are upper bounds: they combine runs in which the other UEs
had other splits.

## NR SINR as a signal

Can an agent tell, from what it observes, when a UE's NR link is about to
lose packets? `sinr.py` pairs every report of a UE with what the UE received
in the next 100 ms, the period a decision on that report would act on. The
tables are in [results/sinr.md](results/sinr.md); at the default load and the
50/50 split:

| NR SINR | reports | received next period (mean) | periods below 90% |
| --- | --- | --- | --- |
| below 0 dB | 96 | 42.2% | 97% |
| 0 to 5 dB | 165 | 59.9% | 96% |
| 5 to 10 dB | 147 | 88.0% | 49% |
| 10 to 15 dB | 226 | 97.6% | 5% |
| 15 dB and above | 1148 | 98.2% to 99.2% | 2% |

1. **The NR SINR predicts the losses well.** Above about 10 dB a UE on the
   50/50 split receives practically everything; between 5 and 10 dB it loses
   packets in half of the periods, and below 5 dB in almost all. This is the signal of the built-in `sinr-threshold` agent,
   whose defaults (NR weak below 10 dB, good again above 14 dB) come from
   this table.
2. **Where the losses start depends on how much traffic NR carries.** With
   everything over NR (default load) they start around 25 dB; with 25% over
   LTE, around 15 dB; with 75% over LTE, only below about 5 dB. At 92 Mb/s
   and 50/50, around 15 to 20 dB. A threshold is right for one load and one
   normal split, so it must be chosen again when either changes.
3. It is the only radio signal there is: this ns-O-RAN build never reports
   the LTE SINR (`docs/reference/observation.md`).

## What this means for gate G1

With the current defaults, an adaptive agent has almost nothing to win over
the best fixed split, so G1 would say little. The options, for the decision
with the advisor:

- **Raise the load** to 92 or 108 Mb/s (`udp_interval_us` 667 or 571), with
  delivered traffic as the G1 metric. The smallest change, but the room is
  a few percent at best.
- **Make NR the capacity layer**, as in 5G deployments at 3.5 GHz (wider NR
  carrier, antenna arrays), and calibrate again. This likely gives more room
  and a more realistic trade-off (NR fast but fragile, LTE slower but steady),
  at the cost of changing scenario A further.
- **Keep the defaults and judge by delay**: about 1 ms of room. Not
  recommended.

Changing a default of scenario A changes the reference hashes of F0
(`docs/explanation/performance.md`); adding a parameter whose default keeps
today's value does not.

Gate G1 was then run at the default load as a functional check, against the
50/50 split of the roadmap and with all-LTE alongside
([studies/f1-gate](../f1-gate/README.md)). The options above stay open for
the experiments.
