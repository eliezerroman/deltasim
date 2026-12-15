# Studies

Each study answers one question with DeltaSim and keeps everything needed to
answer it again: the scripts, a README with the question, how to run it and
how to read it, and the results it gave. Runs go to `runs/<study>/` (not
versioned); the tables and numbers the README quotes are in its `results/`.

| Study | Question | Phase |
| --- | --- | --- |
| [f1-calibration](f1-calibration/README.md) | Does scenario A leave room for an agent that adapts each UE's LTE/NR split, and does the NR SINR tell when a UE's NR link fails? | F1 |
| [f1-gate](f1-gate/README.md) | Gate G1, part 2: does the heuristic xApp beat a fixed 50/50 split, and does its advantage shrink as its observations degrade? A functional check, not an experiment. | F1 |
| [dissertation](dissertation/README.md) | The dissertation's figures, regenerated from published logs. | F4–F5 |

The same seed gives the same numbers on any machine (gate G0), so a study's
results can be checked by running its scripts again.
