| model | t_0 (ms) | r_p (tokens/s) | r_d (tokens/s) | profile vs wall time, median and largest error | decode ms/token at the shortest and longest input | largest spread of a cell's repetitions | rApp call (420 in, 55 out) | device call (285 in, 11 out) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-4b | 2 | 77.3 | 6.79 | 11%, 43% | 120 at 128, 177 at 2048 | 23% | 13.5 s | 5.3 s |
