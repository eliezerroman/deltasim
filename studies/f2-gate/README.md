# Gate G2: offloading latency, energy and node load in the logs (F2)

**Question.** Gate G2 asks that every task have its latency by component,
its energy and the load of its node recorded, and that the latency of
offloading rise when the SINR falls, with no rule written for it. This study
checks both on runs of ns-3. It is a **functional check, not an
experiment**: one load, five seeds, three cell sizes, and links to the hosts
that are test values without a source (`configs/scenarios/scenario-a.yaml`).
Realistic settings belong to the campaign (F4–F5).

**What it runs.** `configs/experiments/f2-fixed-placement.yaml`, changed by
`--set` only, the same seeds at every radius:

| Item | Value |
| --- | --- |
| Scenario | A, 10 s, 6 UEs walking at 2 to 4 m/s, the default downlink UDP flow per UE (10 Mb/s each, 61 Mb/s offered) |
| Agent | `fixed-placement`, every UE's tasks to the MEC host. It reads only which UEs there are (`obs.ues`), never a radio value. |
| Tasks | `mobilenetv2-224` (150 528 B up, 4000 B down), Poisson at 0.5 Hz per UE from 1000 ms |
| Cell radius | `cell_radius_m` 100, 200 (scenario A's default) and 400 m: the half side of the square where the UEs walk, so the larger it is, the farther they get from the gNB and the lower their SINR |
| Seeds | 1 to 5 |

15 runs. The load is a quarter of the example's (2 Hz), so that an upload
measures the radio rather than the queue of the UE's earlier uploads.

**The criterion, fixed before the runs** (in the plan of gate G2, 2026-12-21):

1. **Every task recorded.** Zero problems in every run: task ids 0 to N−1,
   each with its row; in every finished task, the latency equal to the sum
   of its parts (decision, upload, queue, execution, download) and to its
   result minus its arrival, each part equal to the difference of its
   instants; the UE's energy of every task that left before the end, equal
   to the sum of its five parts, positive for a finished task, and the
   host's energy of every finished remote task; one row of `edge_state.csv`
   per node and step; and Little's law on every node, the area under
   `in_system_mean` equal to the time the tasks spent there (`tasks.csv`).
2. **Within the runs.** Each upload paired with the NR SINR of its UE at
   the last report before the task left. Spearman's ρ between that SINR and
   `upload_ms` below 0 on every seed, the tasks of the seed's three runs
   together.
3. **Between the radii.** The median SINR at the uploads falls, and the
   median `upload_ms` rises, from radius to radius, the tasks of every seed
   together.
4. **No rule written for it.** No line of the edge model (the installed
   `deltasim.edge`) mentions the SINR, and the agent is `fixed-placement`.

The upload is the part of the latency that the radio carries: the queue and
the execution on the host do not depend on it, and the result is 4000 B.
`download_ms` and `latency_ms` are in the report for information. The SINR is
the NR SINR of the downlink (`nr.sinr_db` in `observations.csv`, the true
value): ns-O-RAN's KPMs have no SINR of the uplink, and the path loss is the
same both ways.

## Running it

```bash
uv run python studies/f2-gate/sweep.py --jobs 4
```

```bash
uv run python studies/f2-gate/analyze.py
```

`sweep.py` can be stopped and started again; finished points are kept.
Every choice above is an option (`--help`): `--seeds`, `--radii`,
`--rate-hz`, `--target` and `--sim-time`. Use a separate `--out` for other
choices. `analyze.py` writes `points.csv`, `pairs.csv` and `report.md` in
`runs/f2-gate/`, prints the report, and exits with status 2 if a check
fails. With Docker, the container needs the `studies/` folder too:

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" deltasim python studies/f2-gate/sweep.py --jobs 4
```

```bash
docker compose -f docker/compose.yaml run --rm -v "$PWD/studies:/work/studies:ro" deltasim python studies/f2-gate/analyze.py
```

The 15 runs took 5.1 minutes with 4 at a time on 4 cores, 52 to 88 s each.
The same seed gives the same files on any machine (gate G0), so the report
should match [results/report.md](results/report.md) line for line.

## How to read the report

- **Section 1** gives, per run, the tasks, how many finished, and the
  problems found; the first ten of each run are listed under the table.
- **Section 2** gives the uploads by cell radius and by SINR, and Spearman's
  ρ per seed (the criterion) and per run (for information). *Not finished*:
  uploads still under way at the end of the run; they have no upload time
  and are left out. *Uplink on LTE*: uploads during which the UE sent bytes
  over LTE: scenario A's uplink goes over NR, and over LTE only while the RRC
  has the UE on LTE (ADR-0002).
- **Section 3** gives each check of the criterion, PASS or FAIL, and the
  gate.

`pairs.csv` has one row per paired upload (radius, seed, task, UE, the
report's instant and SINR, the upload and its radios), the data behind the
tables.

## Results

Run on 2026-12-21 with DeltaSim 0.3.0.dev0, in the image built from commit
`fe8cf70` (15 runs, all ok), and analysed with the `analyze.py` of this
folder. A point run again (seed 5 at 400 m, alone) gave the same
`tasks.csv`, `edge_state.csv`, `observations.csv` and KPMs. The full report is in
[results/report.md](results/report.md), the numbers in
[results/points.csv](results/points.csv) and
[results/pairs.csv](results/pairs.csv).

| Cell radius | Uploads | Not finished | NR SINR at the uploads, median | Upload, median | Upload, p90 | Uplink on LTE |
| --- | --- | --- | --- | --- | --- | --- |
| 100 m | 116 | 20 | 40.5 dB | 174.6 ms | 277.2 ms | 0 |
| 200 m | 110 | 26 | 22.5 dB | 237.3 ms | 460.1 ms | 2 |
| 400 m | 104 | 32 | 11.4 dB | 476.8 ms | 3519.1 ms | 23 |

Every check passed:

1. Every task recorded: 0 problems in 15 runs, 408 tasks.
2. Within the runs: ρ = −0.75, −0.74, −0.76, −0.76 and −0.52 on seeds 1 to 5.
3. Between the radii: the median SINR at the uploads falls (40.5, 22.5,
   11.4 dB) and the median upload rises (174.6, 237.3, 476.8 ms).
4. No line of `deltasim.edge` mentions the SINR; the agent is
   `fixed-placement`.

What else the runs show:

1. **The upload stops depending on the SINR at the top.** At 100 m most
   reports are above 30 dB, and ρ within a run is close to 0 on two seeds
   (0.07 and 0.11). Below 10 dB the median upload passes 1.3 s.
2. **The slowest uploads are left out.** 20, 26 and 32 uploads, by radius,
   had not finished at the end; at 200 and 400 m most had left below 15 dB
   (20 of 26 and 27 of 32). Leaving them out can only weaken the relation
   the gate checks.
3. **Some uploads stall for seconds.** On seed 2 at 100 m, the first upload
   of UE 6 (left at 1864 ms) never finished. Its NR SINR was 12 dB then,
   fell to 5 dB in the next half second and stayed between 5 and 28 dB to
   the end: the radius bounds the square, but a UE's own walk decides how
   far it gets. From 2.2 s on, ns-O-RAN's uplink PDCP trace
   (`UlE2PdcpStats.txt`) shows that UE's packets arriving one or two at a
   time (1454 B each), about every 200 ms. At 400 m the same UE sent its
   first uploads over LTE, in 420 to 800 ms each, until it went back to NR.
   This fits TCP at its smallest window with its ACKs waiting behind the
   scenario's downlink UDP flow, but the cause was not isolated. Most of the
   11 to 15 unfinished tasks of seed 2, at every radius, are at UEs 1 and
   6.
4. **One check was too strict.** The first analysis found one problem: an
   unfinished task with 0 J. It had left 22 ms before the end, behind earlier
   uploads on the same connection, and had sent nothing yet, so 0 J is right.
   The check now asks a positive energy of finished tasks only; this changed
   no other result.

## What this means for gate G2

Gate G2 passes, as a functional check: every task is recorded, and the
upload time of offloading rises as the SINR falls, from the radio and TCP of
ns-3, with no rule in DeltaSim. It passed at one load, with the scenario's
downlink flow, and with links to the hosts that have no source; the stalls of
item 3 above go into the review of scenario A with the advisor, with its
load. The usability criterion of F2 (a new hardware profile is a YAML file,
validated with clear errors) is checked later by the author, as decided on
2026-12-16; the how-to it will use is
[add a hardware profile](../../docs/how-to/add-a-hardware-profile.md).
