| model | t_0 (ms) | r_p (tokens/s) | r_d (tokens/s) | profile vs wall time, median and largest error | decode ms/token at the shortest and longest input | largest spread of a cell's repetitions | rApp call (420 in, 55 out) | device call (285 in, 11 out) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-1.7b | 2 | 208.2 | 24.84 | 9%, 17% | 34 at 128, 48 at 2048 | 6% | 4.2 s | 1.8 s |
| qwen3-8b | 2 | 47.0 | 6.51 | 5%, 9% | 141 at 128, 168 at 2048 | 1% | 17.4 s | 7.8 s |
