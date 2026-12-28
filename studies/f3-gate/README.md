# Gate G3: LLM agents with Δ, recorded once and replayed without a server (F3)

**Question.** Gate G3 asks that the LLM agents of F3 run end to end in ns-3,
that their runs be repeated from the recorded answers alone, with no LLM
server, that every decision's Δ and instants follow the time model to the
nanosecond, and that the node's queue show in Δ, with no rule written for it
([ADR-0003](../../docs/adr/0003-llm-agents-and-scenario-b.md), decision 9,
with the amendment of G3.4 in what PR 7 settled). It is a **functional check
of the instrument, not an experiment**: three seeds, the scenario's
provisional defaults and theoretical LLM profiles. What the agents decide is
reported, not tuned.

**What it runs.** The four experiments with LLM agents, changed by `--set`
only:

| Experiment | Scenario | Agent | Its LLM profile | Simulated time |
| --- | --- | --- | --- | --- |
| `f3-llm-rapp-split` | A | `llm-rapp` (`SetLteSplit`) every 2 s, on no node | `qwen3-1-7b-ryzen-5-5500`, measured | 60 s (`--set scenario.params.sim_time_s=60`) |
| `f3-b-rapp-cloud` | B | `llm-rapp` (`SetPlacement`) every 2 s, at the cloud host | `qwen3-1-7b-xeon-e5645`, theoretical | 120 s |
| `f3-b-rapp-mec` | B | the same, at the MEC host | `qwen3-1-7b-xeon-e5645`, theoretical | 120 s |
| `f3-b-device` | B | `llm-device` on every UE, one decision per task | `qwen3-1-7b-raspberry-pi-4`, theoretical | 120 s |

Every agent asks Qwen3-1.7B and has both shadows: the observation shadow
(Qwen3-1.7B on the true observation when the decision takes effect) and the
model shadow (Qwen3-8B on the agent's own observation). Seeds 1, 2 and 3:
12 runs.

**The criterion, fixed before the runs** (in the plan of PR 8, 2026-12-28):

1. **G3.1 End to end.** The 12 runs, recorded against the two llama.cpp
   servers of `docker/compose.yaml`, all end `ok`.
2. **G3.2 Reproduction without the server.** The same 12 runs replayed from
   the caches with the servers down: zero cache misses, and every file of
   each run, the ns-3 traces included, byte-identical to its recording's,
   except a closed list of fields (in the report): the wall times, where each
   answer came from, the run's folder and nsoran's run id, and in
   `manifest.json` the times, the cache's mode and state and the model ids
   the servers listed.
3. **G3.3 Every decision is consistent.** Each decision is worked out again
   from the YAML of its profiles, the registry's size of the model, the
   cache's tokens and the formulas of the
   [time model](../../docs/explanation/time-model.md), with no code of
   DeltaSim: its calls and tokens, t_0, prefill, decode and Δ to the
   nanosecond, its instants, an agent that never starts while busy, the
   energy of the inference, the fallback of an invalid answer, the t_apply of
   its actions, and the model and observation each shadow asked on. Zero
   problems. Before trusting it, `--self-check` plants two errors in a copy
   of a recorded run (one Δ off by 1 ns, one t_apply off by 1 ms) and fails
   unless exactly those two decisions are found.
4. **G3.4 The node's queue shows in Δ.** In each seed, the tasks that reach
   the MEC while the rApp's inference holds one of its two slots wait longer
   on average with the rApp at the MEC than the tasks of the same windows
   with the rApp in the cloud; and every wait of a job at the MEC has its
   cause in the node's log: both slots were busy when it arrived, and it
   started when a job ended.

The agreement with each shadow is reported, with no threshold.

## Running it

From the repository's root, with Docker and uv. To record, download the two
models (6.3 GB) and start the servers; `gate.py` runs each experiment through
the `deltasim` service of `docker/compose.yaml`:

```bash
uv run deltasim data fetch models/Qwen3-1.7B-Q4_K_M.gguf models/Qwen3-8B-Q4_K_M.gguf
```

```bash
docker compose -f docker/compose.yaml --profile llm up -d --wait llm-agent llm-shadow
```

```bash
uv run python studies/f3-gate/gate.py record --jobs 3
```

```bash
docker compose -f docker/compose.yaml --profile llm down
```

Recording writes `data/cache/llm/<experiment>.jsonl`. To replay the
published caches instead, download them (no model is needed) and replay;
then check and draw:

```bash
uv run deltasim data fetch cache/llm/f3-llm-rapp-split.jsonl.gz cache/llm/f3-b-rapp-cloud.jsonl.gz cache/llm/f3-b-rapp-mec.jsonl.gz cache/llm/f3-b-device.jsonl.gz
```

```bash
uv run python studies/f3-gate/gate.py replay --jobs 3
```

```bash
uv run python studies/f3-gate/analyze.py --self-check
```

```bash
uv run python studies/f3-gate/analyze.py
```

```bash
uv run --group plots python studies/f3-gate/figure.py
```

`gate.py` can be stopped and started again; a run that ended `ok` is kept.
`--seeds`, `--experiments`, `--sim-time`, `--out` and `--cache-dir` change
what it runs (`--help`); set `DELTASIM_IMAGE=deltasim:local` to use an image
built from your tree. `analyze.py` reads `runs/f3-gate/`, writes
`runs.csv`, `decisions.csv`, `mec_tasks.csv`, `inferences.csv` and
`report.md` in `results/`, prints the verdicts, and exits with status 1 if a
check fails. A replay alone (no recording under `runs/f3-gate/record/`)
fails G3.1 and G3.2 by construction; G3.3 and G3.4 hold on it, and its files
should match the recording's that the Zenodo record and
[results/](results/) describe.

@@RESULTS@@
