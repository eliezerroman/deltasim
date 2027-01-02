# Studies

Each study answers one question with DeltaSim and keeps everything needed to
answer it again: the scripts, a README with the question, how to run it and
how to read it, and the results it gave. Runs go to `runs/<study>/` (not
versioned); the tables and numbers the README quotes are in its `results/`.

| Study | Question | Phase |
| --- | --- | --- |
| [f1-calibration](f1-calibration/README.md) | Does scenario A leave room for an agent that adapts each UE's LTE/NR split, and does the NR SINR tell when a UE's NR link fails? | F1 |
| [f1-gate](f1-gate/README.md) | Gate G1, part 2: does the heuristic xApp beat a fixed 50/50 split, and does its advantage shrink as its observations degrade? A functional check, not an experiment. | F1 |
| [f2-spike](f2-spike/README.md) | Can ns-O-RAN and the lockstep do what the edge model of F2 needs: tasks over TCP, pauses when an upload ends, two hosts at once, the uplink path, the cost of a pause, KPMs unchanged with the edge off? A throwaway spike, not an experiment. | F2 |
| [f2-gate](f2-gate/README.md) | Gate G2: does every task have its latency by component, energy and node load recorded, and does the upload time of offloading rise when the SINR falls, with no rule written for it? A functional check, not an experiment. | F2 |
| [f3-spike](f3-spike/README.md) | What do the LLM agents of F3 need from a real inference server on CPU: answers within a JSON schema with `usage`, the size of a prompt, the same run when replayed from the cache, and the wall time and memory of the candidate models? A throwaway spike, not an experiment; its wall times depend on the machine. | F3 |
| [dissertation](dissertation/README.md) | The dissertation's figures, regenerated from published logs. | F4–F5 |

The same seed gives the same numbers on any machine (gate G0), so a study's
results can be checked by running its scripts again.

The `sweep.py` scripts of the studies above came before `deltasim sweep`
(F4) and stay as they are, since their results came from them. A new study
puts its grid in a sweep file and its analysis on the `results.csv` of
`deltasim collect` ([how-to](../docs/how-to/run-a-sweep.md)).
