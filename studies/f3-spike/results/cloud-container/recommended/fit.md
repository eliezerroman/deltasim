| model | t_0 (ms) | r_p (tokens/s) | r_d (tokens/s) | profile vs wall time, median and largest error | decode ms/token at the shortest and longest input | largest spread of a cell's repetitions | rApp call (420 in, 55 out) | device call (285 in, 11 out) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-1.7b | 3 | 171.6 | 14.38 | 11%, 39% | 59 at 128, 84 at 2048 | 36% | 6.3 s | 2.4 s |
| qwen3-8b | 3 | 40.9 | 3.97 | 8%, 28% | 226 at 128, 276 at 2048 | 32% | 24.1 s | 9.7 s |
