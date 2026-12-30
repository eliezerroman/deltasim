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

**The rApp is a decision loop, not an O-RAN deployment.** "rApp" names the
agent's loop (longer than 1 s, at the cloud or the MEC host); its actions
reach ns-3 and the edge model directly, with no A1 policy and no xApp in
between ([what "rApp" means here](../../docs/reference/agents.md#llm-agents)).
G3 checks the cost of that loop, not how an rApp acts in O-RAN.

**The criterion, fixed before the runs** (on 2026-12-28, from the four checks
of ADR-0003, decision 9):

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

Recording writes `data/cache/llm/<experiment>.jsonl`, never a `.gz`. To
replay the published caches instead, download them (no model is needed) and
replay: the experiments name them in `llm.cache`
(`data/cache/llm/<experiment>.jsonl.gz`). Then check and draw:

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
`report.md`, prints the verdicts, and exits with status 1 if a check fails.
With a recording under `runs/f3-gate/record/` it writes them in `results/`.
With a replay alone it writes them in `runs/f3-gate/analysis/`, leaves G3.1
and G3.2 unchecked, as they need the recording, and adds a check, **as
published**: each run's KPM hash and counts, each decision and each task's
wait at the MEC are those of [results/](results/), which holds only with
the clone and the image of release v0.4.0
(`DELTASIM_IMAGE=ghcr.io/eliezerroman/deltasim:0.4.0`). The
[how-to](../../docs/how-to/reproduce-scenario-b-from-the-cache.md) walks
through it for the figure.

## Results

Recorded on 2026-12-28 in a Linux container with 4 vCPUs and no GPU, in the
image built from commit `9afc3f2`, against llama.cpp's server b13597 on CPU
(two servers, 2 threads each), with `gate.py record --jobs 3` (81 min); then
replayed with the servers down (`gate.py replay --jobs 3`, 76 min). The full
report is in
[results/report.md](results/report.md), the numbers in
[results/runs.csv](results/runs.csv) and
[results/decisions.csv](results/decisions.csv). The answers are published
on Zenodo ([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)).
On 2026-12-29 the figure's two runs (`f3-b-rapp-mec` and `f3-b-rapp-cloud`,
seed 1) were replayed again from the files downloaded from that record, in
the same image, in 25.7 min: G3.3, G3.4 and *as published* pass. On
2026-12-30 the author ran the how-to on their own machine (Ryzen 5 5500, no
GPU), in an image built from commit `a453568`: the two runs took 17.7 min,
G3.3, G3.4 and *as published* pass, and the figure is the published one.

A first recording, in the image of commit `248123c`, stopped in
`f3-b-rapp-cloud`, seed 1: at 41.05 s the MEC's TCP connection to UE 2 gave
up after ns-3's 6 retransmission timeouts, during a radio outage, and a lost
connection stops the run. Commit `9afc3f2` gives the edge's sockets Linux's
15 ([edge protocol](../../docs/reference/edge-protocol.md#tcp)). Recorded
again in that image, the other 11 runs are identical to the first
recording's, compared as G3.2 compares a replay (wall times and cache
counts left out), except for the commit in `manifest.json`; they reused
its answers: only `f3-b-rapp-cloud`, seed 1, asked the servers again, 12 answers
after 41 s. In that run the result held at 41.05 s arrived at 41.06 s, and
the connection also lived through a second, longer outage of UE 2 (uploads
of 23 to 31 s, from 43 to 78 s).

| Experiment | Decisions per run (and steps skipped while busy) | Δ of a decision | Tasks finished | Agreement: observation / model shadow | What the agent did |
| --- | --- | --- | --- | --- | --- |
| `f3-llm-rapp-split` | 15 (15) | 3.26 to 3.93 s, mean 3.70 s | no tasks | 1.0 / 1.0 | 0.5 for every UE, every time: no change |
| `f3-b-rapp-cloud` | 7 (53) | 17.19 to 17.48 s, mean 17.40 s | 614, 623, 669 of 705, 733, 729 | 1.0, 0.67, 1.0 / 1.0, 0.86, 1.0 | `mec` for every UE in 18 of 21 decisions; on seed 2, UE 1 to `device` at 72.1, 90.1 and 108.1 s: one action, applied at 89.46 s |
| `f3-b-rapp-mec` | 7 (53) | 17.19 to 17.54 s, mean 17.41 s | 700, 659, 674 of 705, 733, 729 | 1.0 / 1.0 | `mec` for every UE, always: no action |
| `f3-b-device` | 36 (none; tasks wait) | 20.35 to 20.74 s, mean 20.65 s | 29, 28, 30 of 705, 733, 729 | 0.87, 0.77, 0.87 / 0.72, 0.69, 0.72 | `mec` 90 times and `cloud` 18 times, never `device` |

Every check passed:

1. **G3.1:** the 12 runs ended `ok`.
2. **G3.2:** the 12 replays asked no server, missed no answer, and each
   of their files is the recording's outside the closed list (0
   differences in 12 runs).
3. **G3.3:** 0 problems in 558 decisions, the skipped steps included.
   `--self-check` found exactly the two planted errors.
4. **G3.4:** the tasks that reached the MEC during an inference of the rApp
   waited 0.93, 1.31 and 1.06 ms on average with the rApp at the MEC
   (680, 681 and 664 tasks, seeds 1 to 3), and 0.015, 0.022 and 0.025 ms
   with it in the cloud (658, 635 and 678). Each of the 62, 73 and 69 jobs
   that waited at the MEC with the rApp there has its cause in the node's
   log.

![Each task's wait at the MEC, seed 1](results/figure-g3-4.png)

What else the runs show, reported and not tuned:

1. **The placement rApp keeps the UEs where they start.** Scenario B puts
   every UE's tasks on the MEC (`edge.initial_target`), and the rApp
   confirms it. Its table has each UE's position, radio and queue, but no
   uplink rate and no feedback from the tasks, so it cannot see an upload
   that stalls. Both were left for F4 when the prompts were reviewed
   before the recording, and this is that limitation, as foreseen.
2. **A decision of the rApp outlives 8 of its periods.** With Δ of about
   17.4 s and a period of 2 s, the rApp skips 53 of its 60 steps.
3. **The device agent is saturated, as ADR-0003 foresaw.** One decision
   per task at about 20.6 s each and 1 task/s per UE: 36 decisions per run
   and 28 to 30 tasks finished of more than 700.
4. **Where the shadows disagree.** For the rApp, only at the `device`
   answers of rApp-cloud seed 2 (twice for the observation shadow, once
   for the model shadow). For the device agent, the observation shadow
   disagrees at 15 of the agent's `cloud` answers; the model shadow
   (Qwen3-8B) at all 18 `cloud` answers, and at 13 `mec` answers where it
   keeps the task on the UE.

