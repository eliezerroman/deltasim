# Performance and wall time

Measured numbers only; each row says where and how. Gate G0 requires the wall
time of a 60 s episode of scenario A, measured **in the container**
(optimized build). That row is still missing.

| Date | Where | Build profile | Episode | Wall time | Wall s per simulated s |
| --- | --- | --- | --- | --- | --- |
| 2026-12-13 | cloud VM, 4 vCPU Xeon 2.1 GHz | default (debug) | scenario A, 6 UEs, 2 s, lockstep, T = 100 ms | 16.1–20.0 s | 8.5–10.5 |
| 2026-12-13 | same | default (debug) | scenario A, 2 s, offline (no Python) | 15.8–18.0 s | – |
| to do (F0-07) | container | optimized | scenario A, 60 s, seeds 1–3 | | |

Other measured facts:

- Full ns-O-RAN build with examples and tests, default profile, `-j3` on
  4 vCPU: about 22 min. Build tree: 1.5 GB in `build/`, 3.4 GB in `cmake-cache/`.
- Incremental build of one scenario file: 23 s.
- Shallow fetch of the three pinned upstream repositories: 6 s, 198 MB.
- nsoran 0.0.2 waits 10 s per poll; without the adapter's override every
  episode ended with a 10 s idle tail (31 s instead of 18 s for 2 s simulated).
