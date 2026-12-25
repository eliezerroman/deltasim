| model | t_0 (ms) | r_p (tokens/s) | r_d (tokens/s) | profile vs wall time, median and largest error | decode ms/token at the shortest and longest input | largest spread of a cell's repetitions | rApp call (420 in, 55 out) | device call (285 in, 11 out) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-1.5b-instruct | 2 | 220.5 | 20.08 | 10%, 24% | 46 at 128, 52 at 2048 | 24% | 4.6 s | 1.8 s |
| qwen2.5-7b-instruct | 3 | 52.6 | 5.02 | 7%, 22% | 188 at 128, 203 at 2048 | 25% | 18.9 s | 7.6 s |
