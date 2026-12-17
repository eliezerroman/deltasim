# Gate G1, part 2: the heuristic xApp against fixed splits (F1)

**Question.** Gate G1 asked, in its second part, that the heuristic xApp beat
a fixed 50/50 split and that its advantage shrink as its observations degrade
(its text when this study ran; it was reworded on 2026-12-17, see the
[update](#what-this-means-for-gate-g1) at the end). This study checks that the
pieces of F1 work together to show this: the xApp, the degradations, the time
model and the outcome measured at the UEs. It is a **functional check, not an
experiment**: one load (scenario A's default), five seeds, a few levels of two
degradations. Realistic settings and enough seeds for an effect estimate
belong to the campaign (F4–F5).

**What it runs.** Scenario A, 10 s, the same seeds for every configuration
(paired):

| Configuration | Agent | Degradation | Levels |
| --- | --- | --- | --- |
| Baselines | `fixed-split`, LTE share 0.5 (the gate's) and 1 (all-LTE, the best fixed split at this load, from [the calibration](../f1-calibration/README.md)) | none: a fixed split never reads the observation | – |
| xApp | `sinr-threshold` with its defaults (NR weak below 10 dB, good above 14 dB) | none | – |
| xApp, noisy SINR | same | `obs-noise` on `nr.sinr_db` | sigma 3, 6, 12 dB |
| xApp, late observations | same | `obs-delay` | d_obs 300, 1000, 3000 ms |

Seeds 1 to 5, at 61 Mb/s offered (`udp_interval_us` 1000). 45 runs, about
20 minutes with 4 runs at a time on 4 cores. The noise levels share their
draws (the noise at 6 dB is exactly twice the noise at 3 dB), so levels
differ only in size.

## Running it

```bash
uv run python studies/f1-gate/sweep.py --jobs 4
uv run python studies/f1-gate/analyze.py
```

`sweep.py` can be stopped and started again; finished points are kept.
Every choice above is an option (`--help`): `--seeds`, `--noise`, `--delay`,
`--baselines`, `--interval` for another load, and `--xapp` for the xApp's
parameters (e.g. `--xapp threshold_db=17`). Use a separate `--out` per load.
`analyze.py` writes `points.csv` and `report.md` in `runs/f1-gate/` and
prints the report. With Docker, the container needs the `studies/` folder
too:

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-gate/sweep.py --jobs 4
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" \
    deltasim python studies/f1-gate/analyze.py
```

## How to read the report

- **Table 1** gives every configuration: throughput, delivery (share of the
  packets sent that the UEs received) and one-way delay, averaged over seeds;
  how many actions the agent sent; how many of them the true SINR of that
  report would not have triggered; and the share of the UEs' time on the
  fallback split (all LTE).
- **Section 2** gives, per degradation, the gap between the xApp and the
  50/50 split on the same seed, at each level; level 0 is the xApp without
  degradations.
- **Section 3** checks that the xApp beats the baseline on every seed
  without degradations, and says for each degradation whether the gap at its
  highest level is smaller.
- **Section 4** counts only the packets received once every xApp run has
  applied its first action. Until then a UE keeps the scenario's initial
  split (ns-O-RAN's default, LTE share 0.5, the same as the baseline), so a
  long observation delay narrows the whole-run gap just by starting late;
  this table takes that part out.

## Results

Run on 2026-12-15 with DeltaSim 0.2.0 (commit 0099e9c, clean tree; 45 runs,
all ok, 19 minutes with 4 runs at a time on 4 cores). The full report is in
[results/report.md](results/report.md) and the numbers in
[results/points.csv](results/points.csv). Means over the five seeds; the gap
is to the 50/50 split on the same seed, in percentage points of delivery
(whole run) and in % of the packets received after 3.2 s (section 4).

| Configuration | Delivery | Delay (ms) | Actions | Against the true SINR | Gap, whole run (p.p.) | Seeds ahead | Gap after 3.2 s (%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| fixed 0.5 (baseline) | 0.9398 | 16.89 | 6 | – | – | – | – |
| fixed 1 (all LTE) | 0.9977 | 17.50 | 6 | – | – | – | – |
| xApp | 0.9916 | 16.10 | 15 | 0 | +5.18 | 5 of 5 | +5.44 |
| xApp, noise 3 dB | 0.9954 | 16.12 | 26 | 13 | +5.56 | 4 of 5 | +5.58 |
| xApp, noise 6 dB | 0.9952 | 16.12 | 75 | 45 | +5.54 | 5 of 5 | +5.65 |
| xApp, noise 12 dB | 0.9939 | 16.30 | 144 | 88 | +5.41 | 4 of 5 | +5.44 |
| xApp, d_obs 300 ms | 0.9919 | 16.11 | 15 | 0 | +5.20 | 5 of 5 | +5.73 |
| xApp, d_obs 1000 ms | 0.9890 | 16.31 | 14 | 0 | +4.92 | 4 of 5 | +5.61 |
| xApp, d_obs 3000 ms | 0.9683 | 16.59 | 15 | 0 | +2.85 | 3 of 5 | +4.72 |

1. **Without degradations the xApp beats the 50/50 split on every seed**:
   +5.18 points of delivery on average (+0.14 to +16.57 by seed) and 0.8 ms
   less delay. All LTE delivers a little more (0.9977) with 1.4 ms more delay
   than the xApp: at this load LTE alone carries the traffic.
2. **The degradations reach the agent and change what it does.** Noise
   multiplies the actions (15 per run without it, 144 at 12 dB), and more and
   more of them are wrong by the true SINR (13, 45, 88). The observation
   delay moves every action later by d_obs (`obs_delay_ms` in `actions.csv`);
   the 23 actions that fell due after the end of the run are logged as
   `episode_ended`, not lost.
3. **Noise does not shrink the gap.** Wrong switches to the fallback cost
   nothing here, because the fallback (all LTE) is the best fixed split at
   this load; wrong switches back to 0.5 last one report period.
4. **Delay shrinks the gap only at 3000 ms, and mostly by starting late.**
   The xApp's first action then takes effect at 3.1 s; until then the UEs
   keep the initial 50/50 split, the baseline itself. Counting only the
   packets received after 3.2 s, the gap is +4.72% at 3000 ms against +5.44%
   without delay, and no smaller at 300 or 1000 ms.

## What this means for gate G1

- **Part 1 passed**: an action sent with 500 ms of delay is applied at its
  simulated instant (integration test in ns-3, `pytest -m ns3`).
- **Part 2, as a functional check, shows that the pieces of F1 work
  together**: the xApp acts on typed observations, the degradations change
  what it sees and when it acts, ns-3 applies every action at `t_apply`,
  and the outcome at the UEs shows the difference.
- **The first half of the criterion holds** (the xApp beats the 50/50 split
  on every seed). **The second half does not hold at scenario A's default
  load**: the gap does not shrink with noise, and shrinks with delay only at
  3 s, mostly through the late start. This is the scenario, not the
  degradations (point 2): at 61 Mb/s LTE alone carries the traffic, so the
  fallback the xApp takes when in doubt is also the best fixed choice, and
  seeing the network worse costs little.
- **So scenario A at its default load cannot tell degradations apart.** The
  campaign needs a load where no fixed split delivers everything (77 to 108
  Mb/s in [the calibration](../f1-calibration/README.md)) or a scenario in
  which the fallback has a cost. This goes into the review of scenario A and
  its load with the advisor ([ROADMAP](../../ROADMAP.md)); the check runs
  again on the load chosen there with `--interval`.

**Update, 2026-12-17.** After the meeting with the advisor, G1 was reworded
to what a functional check can show: the xApp beats a fixed 50/50 split
without degradations, and every configured degradation reaches the agent,
changes what it does and is recorded in the log. Points 1 and 2 above show
both, so G1 passed, with a caveat: the check ran at one load only. Whether
the gap shrinks as observations degrade is a question for the campaign
(F4–F5), and scenarios and their loads are evaluated once the simulator can
run complete scenarios ([ROADMAP](../../ROADMAP.md)). The results above are
unchanged.
