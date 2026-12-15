# Gate G1, part 2: the heuristic xApp against fixed splits

Seeds 1, 2, 3, 4, 5; packet interval 1000 µs per UE.
Each cell: mean over seeds (lowest to highest). Delivery is the share of
the packets sent that the UEs received; delay is one-way, at the
application.

## 1. Every configuration

| configuration | throughput (Mb/s) | delivery | delay (ms) | actions | against the true SINR | UE time on fallback |
| --- | --- | --- | --- | --- | --- | --- |
| fixed split, LTE share 0.5 | 56.59 (49.54 to 59.99) | 0.9398 (0.8227 to 0.9963) | 16.89 (15.88 to 19.46) | 6 (6 to 6) | – | – |
| fixed split, LTE share 1 | 60.08 (59.53 to 60.21) | 0.9977 (0.9887 to 1.0000) | 17.50 (17.50 to 17.50) | 6 (6 to 6) | – | – |
| sinr-threshold, no degradation | 59.70 (58.87 to 60.08) | 0.9916 (0.9778 to 0.9977) | 16.10 (15.81 to 16.61) | 15 (8 to 26) | 0 (0 to 0) | 26 (10 to 52)% |
| sinr-threshold, noise on the NR SINR 3 dB | 59.93 (59.79 to 60.06) | 0.9954 (0.9930 to 0.9975) | 16.12 (15.76 to 16.51) | 26 (20 to 38) | 13 (8 to 20) | 27 (7 to 47)% |
| sinr-threshold, noise on the NR SINR 6 dB | 59.92 (59.59 to 60.06) | 0.9952 (0.9896 to 0.9975) | 16.12 (15.87 to 16.53) | 75 (46 to 125) | 45 (25 to 78) | 24 (13 to 40)% |
| sinr-threshold, noise on the NR SINR 12 dB | 59.84 (59.48 to 60.03) | 0.9939 (0.9879 to 0.9970) | 16.30 (16.13 to 16.71) | 144 (108 to 210) | 88 (61 to 137) | 29 (23 to 41)% |
| sinr-threshold, observation delay d_obs 300 ms | 59.72 (58.89 to 60.06) | 0.9919 (0.9781 to 0.9976) | 16.11 (15.94 to 16.61) | 15 (12 to 18) | 0 (0 to 0) | 25 (18 to 46)% |
| sinr-threshold, observation delay d_obs 1000 ms | 59.55 (58.99 to 60.02) | 0.9890 (0.9797 to 0.9968) | 16.31 (16.02 to 17.02) | 14 (11 to 16) | 0 (0 to 0) | 26 (7 to 48)% |
| sinr-threshold, observation delay d_obs 3000 ms | 58.30 (55.64 to 59.74) | 0.9683 (0.9241 to 0.9923) | 16.59 (16.00 to 17.96) | 15 (11 to 22) | 0 (0 to 0) | 26 (7 to 60)% |

*Actions*: every action the agent sent; the xApp sends one per UE at the
first report and then one per switch. *Against the true SINR*: actions
the true SINR of that report would not have triggered (only noise causes
them: a delayed observation is late, not wrong). *UE time on fallback*:
share of the UEs' time on the fallback split (all LTE), from their first
action. Actions not applied by ns-3: 23 (23 episode_ended; `episode_ended` = due after the end of the run).

## 2. Gap to the baseline (LTE share 0.5), paired by seed

xApp minus baseline on the same seed. Delivery in percentage points;
level 0 is the xApp without degradations.

### obs-noise: noise on the NR SINR

| level (dB) | delivery (p.p.) | seeds with more delivery | throughput (Mb/s) | delay (ms) |
| --- | --- | --- | --- | --- |
| 0 | +5.18 (+0.14 to +16.57) | 5 of 5 | +3.12 (+0.09 to +9.98) | -0.79 (-2.85 to +0.10) |
| 3 | +5.56 (-0.33 to +17.18) | 4 of 5 | +3.35 (-0.20 to +10.34) | -0.77 (-2.95 to +0.22) |
| 6 | +5.54 (+0.12 to +17.28) | 5 of 5 | +3.33 (+0.07 to +10.41) | -0.77 (-2.93 to +0.08) |
| 12 | +5.41 (-0.84 to +17.10) | 4 of 5 | +3.26 (-0.51 to +10.29) | -0.60 (-2.74 to +0.35) |

### obs-delay: observation delay d_obs

| level (ms) | delivery (p.p.) | seeds with more delivery | throughput (Mb/s) | delay (ms) |
| --- | --- | --- | --- | --- |
| 0 | +5.18 (+0.14 to +16.57) | 5 of 5 | +3.12 (+0.09 to +9.98) | -0.79 (-2.85 to +0.10) |
| 300 | +5.20 (+0.13 to +16.95) | 5 of 5 | +3.13 (+0.08 to +10.21) | -0.78 (-2.85 to +0.07) |
| 1000 | +4.92 (-0.24 to +15.70) | 4 of 5 | +2.96 (-0.14 to +9.46) | -0.58 (-2.44 to +0.21) |
| 3000 | +2.85 (-0.44 to +10.14) | 3 of 5 | +1.71 (-0.27 to +6.10) | -0.31 (-1.50 to +0.23) |

## 3. Check

- PASS: without degradations, the xApp delivers more than the baseline on 5 of 5 seeds (mean +5.18 p.p.).
- obs-noise: the mean gap at 12 dB (+5.41 p.p.) is not smaller than without it (+5.18 p.p.); by level it does not fall at every step: +5.18, +5.56, +5.54, +5.41 p.p.
- obs-delay: the mean gap at 3000 ms (+2.85 p.p.) is smaller than without it (+5.18 p.p.); by level it does not fall at every step: +5.18, +5.20, +4.92, +2.85 p.p.

## 4. After every xApp has acted

Until its first action takes effect, a UE keeps the scenario's initial
split (ns-O-RAN's default, LTE share 0.5, the same as the baseline). The
latest first action of the xApp runs took effect at 3105 ms, so
this table counts only the packets received after 3200 ms: xApp over
baseline on the same seed, in %. Set against section 2, it separates a
late start from deciding on worse observations.

| configuration | packets received after 3200 ms (%) | seeds with more |
| --- | --- | --- |
| sinr-threshold, no degradation | +5.44 (+0.03 to +18.30) | 5 of 5 |
| sinr-threshold, noise on the NR SINR 3 dB | +5.58 (-0.46 to +17.72) | 4 of 5 |
| sinr-threshold, noise on the NR SINR 6 dB | +5.65 (+0.02 to +17.92) | 5 of 5 |
| sinr-threshold, noise on the NR SINR 12 dB | +5.44 (-1.22 to +17.81) | 4 of 5 |
| sinr-threshold, observation delay d_obs 300 ms | +5.73 (+0.09 to +17.87) | 5 of 5 |
| sinr-threshold, observation delay d_obs 1000 ms | +5.61 (-0.35 to +17.94) | 4 of 5 |
| sinr-threshold, observation delay d_obs 3000 ms | +4.72 (-0.65 to +17.40) | 3 of 5 |
