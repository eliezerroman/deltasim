# Gate G2: offloading latency, energy and node load in the logs

15 runs: seeds 1, 2, 3, 4, 5 at cell radii 100, 200, 400 m. Every task goes to one host; the
agent reads only which UEs there are, never a radio value.

## 1. Every task recorded

Problems: rows of tasks.csv and edge_state.csv that are missing or that do
not add up (task ids; the instants and parts of each latency; the energy
of each task; one row per node and step; Little's law on every node).

| radius (m) | seed | tasks | ok | unfinished | refused | problems |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 1 | 33 | 32 | 1 | 0 | 0 |
| 100 | 2 | 29 | 16 | 13 | 0 | 0 |
| 100 | 3 | 24 | 23 | 1 | 0 | 0 |
| 100 | 4 | 22 | 21 | 1 | 0 | 0 |
| 100 | 5 | 28 | 22 | 6 | 0 | 0 |
| 200 | 1 | 33 | 30 | 3 | 0 | 0 |
| 200 | 2 | 29 | 14 | 15 | 0 | 0 |
| 200 | 3 | 24 | 24 | 0 | 0 | 0 |
| 200 | 4 | 22 | 19 | 3 | 0 | 0 |
| 200 | 5 | 28 | 23 | 5 | 0 | 0 |
| 400 | 1 | 33 | 29 | 4 | 0 | 0 |
| 400 | 2 | 29 | 18 | 11 | 0 | 0 |
| 400 | 3 | 24 | 20 | 4 | 0 | 0 |
| 400 | 4 | 22 | 12 | 10 | 0 | 0 |
| 400 | 5 | 28 | 12 | 16 | 0 | 0 |

## 2. Upload time and SINR

Each task that reached its host is paired with the NR SINR of its UE at
the last report before the task left (`nr.sinr_db` in observations.csv,
the true value). *Not finished*: uploads still under way at the end, left
out. *Uplink*: the radios that carried bytes of the UE during the upload.

### By cell radius

| radius (m) | uploads | not finished | SINR of every report, median (dB) | SINR at the uploads, median (dB) | upload, median (ms) | upload, p90 (ms) | download, median (ms) | latency, median (ms) | uplink on LTE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 100 | 116 | 20 | 39.7 | 40.5 | 174.6 | 277.2 | 13.2 | 237.9 | 0 of 116 |
| 200 | 110 | 26 | 22.4 | 22.5 | 237.3 | 460.1 | 13.4 | 338.9 | 2 of 110 |
| 400 | 104 | 32 | 9.4 | 11.4 | 476.8 | 3519.1 | 13.2 | 590.3 | 23 of 104 |

### By SINR, every run

| NR SINR at the upload | uploads | upload, median (ms) | upload, p90 (ms) | on NR only |
| --- | --- | --- | --- | --- |
| below 5 dB | 37 | 1766.7 | 3890.5 | 15 |
| 5 to 10 dB | 18 | 1313.8 | 5097.2 | 15 |
| 10 to 15 dB | 30 | 382.1 | 774.4 | 30 |
| 15 to 25 dB | 93 | 239.2 | 439.8 | 93 |
| 25 dB and above | 152 | 178.1 | 283.3 | 152 |

### Spearman's rho between SINR and upload time

Per seed, the tasks of its runs at every radius together (the criterion);
per run, for information.

| seed | uploads | rho, every radius | rho at 100 m | rho at 200 m | rho at 400 m |
| --- | --- | --- | --- | --- | --- |
| 1 | 93 | -0.75 | -0.32 | -0.66 | -0.86 |
| 2 | 49 | -0.74 | -0.31 | -0.55 | -0.35 |
| 3 | 68 | -0.76 | -0.42 | -0.63 | -0.73 |
| 4 | 61 | -0.76 | 0.07 | -0.57 | -0.86 |
| 5 | 59 | -0.52 | 0.11 | 0.09 | -0.67 |

## 3. Check

- PASS: every task recorded: 0 problems in 15 runs (408 tasks).
- PASS: the upload time falls as the SINR rises, on every seed: rho -0.75 (seed 1), -0.74 (seed 2), -0.76 (seed 3), -0.76 (seed 4), -0.52 (seed 5).
- PASS: from radius to radius the median SINR at the uploads falls (40.5 dB, 22.5 dB, 11.4 dB) and the median upload time rises (174.6 ms, 237.3 ms, 476.8 ms).
- PASS: no rule written for it: no line of the edge model (`deltasim.edge`) mentions the SINR; agents: fixed-placement.

Gate G2: PASS.
