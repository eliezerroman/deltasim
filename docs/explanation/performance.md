# Performance and wall time

Measured numbers only; each row says where and how. Gate G0 requires the wall
time of a 60 s episode of scenario A, measured **in the container**
(release build): **about 6 minutes** (354–384 s) on a 6-core desktop, that is
5.9–6.4 wall seconds per simulated second.

| Date | Where | Build profile | Episode | Wall time | Wall s per simulated s |
| --- | --- | --- | --- | --- | --- |
| 2026-12-13 | desktop, AMD Ryzen 5 5500 (6 cores, 12 threads), 15 GB, Ubuntu 22.04, DeltaSim image via `docker compose` | release | **scenario A, 60 s, lockstep, T = 100 ms, seeds 1, 2, 3 (G0)** | **383.7, 372.8, 354.5 s** (mean 370.4 s) | **6.41, 6.22, 5.92** (mean 6.18) |
| 2026-12-13 | same | release | scenario A, 10 s, lockstep, seeds 1, 2 (Quick start) | 60.3, 61.0 s | 6.09, 6.16 |
| 2026-12-13 | cloud VM, 4 vCPU Xeon 2.1 GHz | default (debug) | scenario A, 6 UEs, 2 s, lockstep, T = 100 ms | 16.1–20.0 s | 8.5–10.5 |
| 2026-12-13 | same | default (debug) | scenario A, 2 s, offline (no Python) | 15.8–18.0 s | – |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, non-root | optimized (`-march=native`, since replaced) | scenario A, 1 s, lockstep, seed 1 (includes start-up) | 6.4 s | 7.1 |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, non-root | release | scenario A, 1 s, lockstep, seed 1 (includes start-up) | 6.0 s | 6.7 |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, root (G0 test) | release | scenario A, 2 s, lockstep, seeds 1, 1, 2 | 10.3–11.7 s | 5.4–6.2 |

Wall time is the `wall_time_s` column of `summary.csv`: the episode from
ns-3's start to its end, Python included. A simulated episode of
`sim_time_s` runs `sim_time_s / T − 1` steps, so 59.9 s for 60 s at 100 ms.

What follows from the 60 s row:

- One episode of 60 s costs about 6.2 min, so 100 episodes cost about 10.3 h
  one after another. The cost per simulated second is the same at 10 s and
  at 60 s: start-up is negligible, and the time is ns-3's own work.
- T stays at 100 ms. Lockstep with Python adds little on top of ns-3 alone:
  for the same 2 s in the debug build, 16.1–20.0 s against 15.8–18.0 s.
- ns-3 uses one core per episode. Running seeds in parallel (planned for
  `deltasim sweep`, F4) is the way to shorten a campaign; how far it scales on
  a given machine is not measured yet.
- The whole three-seed command took 18 min 31.8 s by `time`, 0.7 s more than
  the sum of the three episodes.

Other measured facts:

- Seed 1, 1 s of scenario A gave the same `kpm_sha256` (`29d825f2…`) with the
  `optimized` (`-march=native`) and the `release` builds.

- Full ns-O-RAN build with examples and tests, default profile, `-j3` on
  4 vCPU: about 22 min. Build tree: 1.5 GB in `build/`, 3.4 GB in `cmake-cache/`.
- Incremental build of one scenario file: 23 s.
- Shallow fetch of the three pinned upstream repositories: 6 s, 198 MB.
- Container images on a GitHub Actions `ubuntu-24.04` runner: ns-3 base image
  (fetch, e2sim, build without examples and tests) 12 min with `optimized`,
  9 min 35 s with `release`; DeltaSim image on top of it, with its test
  episode, 2–4 min. Pulling the DeltaSim
  image downloads 0.64 GB (compressed, 18 layers).
- nsoran 0.0.2 waits 10 s per poll; without the adapter's override every
  episode ended with a 10 s idle tail (31 s instead of 18 s for 2 s simulated).
