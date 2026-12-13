# Performance and wall time

Measured numbers only; each row says where and how. Gate G0 requires the wall
time of a 60 s episode of scenario A, measured **in the container**
(release build). That row is still missing.

| Date | Where | Build profile | Episode | Wall time | Wall s per simulated s |
| --- | --- | --- | --- | --- | --- |
| 2026-12-13 | cloud VM, 4 vCPU Xeon 2.1 GHz | default (debug) | scenario A, 6 UEs, 2 s, lockstep, T = 100 ms | 16.1–20.0 s | 8.5–10.5 |
| 2026-12-13 | same | default (debug) | scenario A, 2 s, offline (no Python) | 15.8–18.0 s | – |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, non-root | optimized (`-march=native`, since replaced) | scenario A, 1 s, lockstep, seed 1 (includes start-up) | 6.4 s | 7.1 |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, non-root | release | scenario A, 1 s, lockstep, seed 1 (includes start-up) | 6.0 s | 6.7 |
| 2026-12-13 | GitHub Actions `ubuntu-24.04` runner, DeltaSim image, root (G0 test) | release | scenario A, 2 s, lockstep, seeds 1, 1, 2 | 10.3–11.7 s | 5.4–6.2 |
| to do (F0-07) | container | release | scenario A, 60 s, seeds 1–3 | | |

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
