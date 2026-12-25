# F3 spike: what the LLM agents need from a real inference server (F3)

**Question.** Before the inference client, the response cache and the LLM
agents are written ([ADR-0003](../../docs/adr/0003-llm-agents-and-scenario-b.md)),
four questions, as the ADR states them:

1. Does the reference server, in compose and on CPU only, answer within the
   JSON schema and report `usage`?
2. How much wall time and memory do the candidate models for the agent and
   for the model shadow cost on the author's machine, loaded at the same
   time? Does each license allow publishing the answers?
3. How many tokens does the prompt of an observation with 6 UEs have?
4. Does recording and then replaying through the cache give the same run?

This is a **throwaway spike and a functional check, not an experiment**. The
code stays here for the record. PR 3 of F3 writes the real client and cache
in `src/deltasim` from what it shows, and PR 6 moves the prompts to
`configs/prompts/`. No ns-3 is needed: question 4 uses the replay backend,
and the other questions use observations of the scenario A recording
(`data/recordings/scenario-a-noop`, 6 UEs).

## What it is

- [`compose.yaml`](compose.yaml): two llama.cpp servers on CPU, one per
  model, the agent's on port 8081 and the model shadow's on port 8082.
  - The image is llama.cpp build b13597, pinned by digest.
  - Each server answers one request at a time (`-np 1`), with a context of
    4096 tokens.
  - `--cache-ram 0` turns off the server's cache of past prompts in RAM
    ([what it found](#what-it-changes)).
- [`models.yaml`](models.yaml): the five candidate models.
  - Each has its repository, a fixed commit and its license, and the size
    and SHA-256 of each file, as the Hugging Face API gave them on
    2026-12-22.
  - All are Apache 2.0, and none asks you to accept terms before the
    download.
  - All are Q4_K_M quantizations.
- [`spike.py`](spike.py): one subcommand per step.
  - `fetch` downloads and checks the models.
  - `server`, `prompt`, `cache` and `measure` answer questions 1, 3, 4 and 2.
  - `fit` fits the measured mode of the LLM profile to the measurements.
- [`spike_agent.py`](spike_agent.py): the prompts, the JSON schemas, a
  response cache and an LLM rApp. The rApp sets every UE's LTE/NR split and
  asks the model shadow at every decision. DeltaSim loads it as
  `spike_agent:LlmSplitAgent`, so nothing in `src/` changes.

Requests follow ADR-0003:
- **Sampling:** the values Qwen suggests for the non-thinking mode
  (temperature 0.7, top-p 0.8, top-k 20, min-p 0).
- **Thinking:** off in every request (`chat_template_kwargs:
  {enable_thinking: false}`).
- **Seed:** a fixed seed in each request. The rApp derives it from the
  run's seed and the decision's number.
- **Cache key:** the SHA-256 of the canonical JSON of the model's SHA-256
  and the request.

## Running it

From the repository's root, with Docker and uv. Download the recommended
pair (6.3 GB), or `all` for the five models (14.6 GB):

```bash
uv run python studies/f3-spike/spike.py fetch
```

Start the two servers, then run the questions:

```bash
docker compose -f studies/f3-spike/compose.yaml up -d --wait
```

```bash
uv run python studies/f3-spike/spike.py server
```

```bash
uv run python studies/f3-spike/spike.py prompt
```

```bash
uv run python studies/f3-spike/spike.py cache
```

```bash
uv run python studies/f3-spike/spike.py measure --out studies/f3-spike/results/my-machine
```

```bash
uv run python studies/f3-spike/spike.py fit studies/f3-spike/results/my-machine
```

```bash
uv run python studies/f3-spike/spike.py fit studies/f3-spike/results/my-machine --n-in 128 512
```

```bash
docker compose -f studies/f3-spike/compose.yaml down
```

`compose.yaml` explains how to start another pair. In this container, with
the recommended pair, `server` took about 25 minutes, `prompt` 1 minute,
`cache` 3 minutes and `measure` 30 minutes (23 minutes on the author's
machine). The second `fit` uses only the calls with 128 and 512 tokens in,
about the size of F3's prompts. `measure` needs the machine
otherwise idle, because it measures wall time. `fetch` resumes a download
that was cut, and checks the SHA-256 of every file it downloads.

## Results

The results come from DeltaSim at commit 6befdec plus this study, and from
llama.cpp build b13597, on 2026-12-22 and 2026-12-25. Two machines ran them:
- **This cloud container** (`results/` and `results/cloud-container/`): 4
  vCPUs of an Intel Xeon at 2.10 GHz, 16.9 GB of memory, no GPU, with its
  CPU shared with other machines. It ran questions 1, 3 and 4, and a
  preview of question 2.
- **The author's machine** ([`results/author-machine/`](results/author-machine/)):
  an AMD Ryzen 5 5500 with 6 cores and 12 threads, 16.6 GB of memory, no
  GPU, Linux 6.8 and Docker 29.10. It ran question 2 for the recommended
  pair.

### 1. The server answers within the schema and reports `usage`: yes

Every answer was valid, and every answer carried `usage` and `timings`.
The rApp requests used observations spread over the recording; the device
requests used a test task. In [`results/server.csv`](results/server.csv),
with the fallback pair and Qwen3-4B in their own folders:

| Model | Role | Request | Valid | `usage` and `timings` | Output tokens, mean (max) | Wall time here, mean |
| --- | --- | --- | --- | --- | --- | --- |
| qwen3-1.7b | agent | rApp | 50/50 | 50/50 | 46 (55) | 3.9 s |
| qwen3-1.7b | agent | device | 10/10 | 10/10 | 11 (11) | 1.8 s |
| qwen3-8b | shadow | rApp | 50/50 | 50/50 | 33 (40) | 12.6 s |
| qwen3-8b | shadow | device | 10/10 | 10/10 | 11 (11) | 7.3 s |
| qwen2.5-1.5b-instruct | agent | rApp | 20/20 | 20/20 | 54 (59) | 4.1 s |
| qwen2.5-1.5b-instruct | agent | device | 5/5 | 5/5 | 14 (14) | 1.8 s |
| qwen2.5-7b-instruct | shadow | rApp | 20/20 | 20/20 | 35 (57) | 16.3 s |
| qwen2.5-7b-instruct | shadow | device | 5/5 | 5/5 | 15 (15) | 7.2 s |
| qwen3-4b | shadow | rApp | 20/20 | 20/20 | 40 (43) | 7.4 s |
| qwen3-4b | shadow | device | 5/5 | 5/5 | 11 (11) | 3.5 s |

- **Thinking must be off.** With the chat template's default, Qwen3 thinks
  before it answers: 315 and 316 output tokens on average, instead of 46
  and 33, and 5.1 and 5.6 times the wall time (3 requests each). In a first
  try, the 8B spent all of its 512 tokens thinking and gave no answer.
  `chat_template_kwargs: {enable_thinking: false}` in each request left no
  `<think>` in any answer.
- **The answer is a list.** With one `{imsi, lte_fraction}` object per UE,
  the answers took 122 and 92 tokens on average (3 requests each). With a
  list of the fractions in the order of the table, they took 46 and 33. The
  server indents JSON objects, and output tokens are the expensive ones on
  a CPU.

### 3. A prompt with 6 UEs has about 280 to 430 tokens

The counts include the system message and the chat template; see
[`results/prompt.csv`](results/prompt.csv) and the prompts in
[`results/prompts/`](results/prompts/).

| Prompt | Qwen3 (1.7B and 8B) | Qwen2.5 (1.5B and 7B) | Of which the observation |
| --- | --- | --- | --- |
| rApp, 6 UEs, three instants of the run | 362, 412, 420 | 358, 408, 416 | 256 to 314 |
| device agent, one task and three nodes | 283 to 285 | 279 to 281 | 185 to 187 |

- The rApp's prompt grows with the digits in its table, and the first
  report, with no traffic yet, is the shortest. In question 1, the
  observations gave up to 426 tokens.
- In each pair, both models give the same tokens for the same text. A
  decision and its model shadow therefore have the same n_in.

### 4. Recording and replaying give the same run: yes

The LLM rApp decides every 1 s over 5 s of the recording: 5 decisions, each
with an answer of the agent and one of the model shadow. The run is recorded
twice, each time with an empty cache (`record-a`, `record-b`). Then
`record-a` is replayed with no server reachable (`replay-a`); see
[`results/cache.csv`](results/cache.csv).

| File | `replay-a` vs `record-a` | `record-b` vs `record-a` |
| --- | --- | --- |
| `actions.csv`, `observations.csv` | identical | identical |
| the agent's log of decisions | identical | identical |
| `steps.csv`, `episode.json`, `summary.csv` | identical but for wall time | identical but for wall time |
| `manifest.json` | identical but for the times and the hashes of the three files above | differs: the cache's path is in the configuration |
| `config.resolved.yaml` | identical | differs: the cache's path |

- The replay took 0.1 s, against 86 s for the recording. It found all 10
  answers in the cache and called no server.
- The two recordings gave the same answers. In a first try, though, their
  `usage.prompt_tokens_details.cached_tokens` differed (6 and 100). That
  field counts the tokens of the prompt that the server's slot reused from
  the previous request, so it depends on the server's state, not on the
  request.
- Both models answered 0.5 for every UE at every decision, so their
  agreement is trivially total. The spike does not judge the decisions.

### 2. Wall time and memory

Each pair was loaded at the same time, and Qwen3-4B next to Qwen3-1.7B.
Each server was called on a grid of exact token counts: 128, 512, 1024 and
2048 tokens in, and 16, 64 and 128 out, three times each in a shuffled
order, with the server's prompt reuse off. `fit` fits the measured mode of
the LLM profile, Δ_inf = t_0 + n_in / r_p + n_out / r_d, to each model:
- **r_p and r_d** come from the server's own timings of each phase.
- **t_0** is what the wall time adds to the two phases: 2 to 3 ms of HTTP.
- **A regression on the wall time alone** gives a negative t_0 (−1.0 s and
  −2.9 s for the 1.7B and the 8B), because decoding slows down as the input
  grows.

The table gives the profile's time for the largest calls of questions 1 and
3, with no prompt reuse. Preview in this container
([`results/cloud-container/`](results/cloud-container/)):

| Model | r_p (tokens/s) | r_d (tokens/s) | Profile vs wall time: median, largest error | Decode ms/token at 128, 512 and 2048 tokens in | rApp call (420 in, 55 out) | Device call (285 in, 11 out) | Server's own memory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-1.7b | 172 | 14.4 | 11%, 39% | 59, 66, 84 | 6.3 s | 2.4 s | 1.71 GB |
| qwen3-8b | 41 | 4.0 | 8%, 28% | 226, 243, 276 | 24.1 s | 9.7 s | 5.54 GB |
| qwen2.5-1.5b-instruct | 221 | 20.1 | 10%, 24% | 46, 46, 52 | 4.6 s | 1.8 s | 1.27 GB |
| qwen2.5-7b-instruct | 53 | 5.0 | 7%, 22% | 188, 188, 203 | 18.9 s | 7.6 s | 4.93 GB |
| qwen3-4b | 77 | 6.8 | 11%, 43% | 120, 129, 177 | 13.5 s | 5.3 s | 3.31 GB |

- **The profile is close to the wall time.** The median error is 7 to 11%.
  The largest error is about the spread between the three repetitions of
  the same call, 23 to 36%, because this container's CPU is shared.
- **Decoding slows down as the input grows.** This is the term in n_in ×
  n_out of Wilkins et al., which the profile leaves out (ADR-0003, decision
  5). From 128 to 512 tokens in, about the size of F3's prompts, a decode
  token costs at most 12% more (the 1.7B). At 2048 tokens in, it costs 8 to
  47% more.
- **Memory:** with the recommended pair loaded, 9.08 GB of the 16.9 GB were
  available, and 8.94 GB after the grid. With the fallback pair, 10.07 GB;
  with Qwen3-1.7B and Qwen3-4B, 11.29 GB.
  - The table gives each server's own memory (`RssAnon`).
  - `docker stats` showed 2.75 GB and 10.04 GB for the recommended pair. It
    adds the pages of the mapped GGUF files (1.04 GB and 4.50 GB), which
    the kernel can drop when memory runs short.
  - The server repacks the weights for the CPU and keeps the file mapped.
    With `--no-repack`, the 8B had 5.71 GB resident, all of it file pages.
- **The fallback pair is faster here.** Qwen2.5 decodes 1.3 to 1.4 times as
  fast, and its decode slows down less with the input. It also takes 1 GB
  less memory, but its rApp answers are longer (54 output tokens against 46).

On the author's machine, with the recommended pair and the same grid
([`results/author-machine/`](results/author-machine/)), the two fits are:

| Model | Calls fitted | r_p (tokens/s) | r_d (tokens/s) | Profile vs wall time: median, largest error | Decode ms/token at 128, 512 and 2048 tokens in | rApp call (420 in, 55 out) | Device call (285 in, 11 out) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3-1.7b | all | 208 | 24.8 | 9%, 17% | 34, 36, 48 | 4.2 s | 1.8 s |
| qwen3-1.7b | 128 and 512 in | 224 | 27.8 | 1%, 6% | 34, 36 | 3.9 s | 1.7 s |
| qwen3-8b | all | 47 | 6.5 | 5%, 9% | 141, 143, 168 | 17.4 s | 7.8 s |
| qwen3-8b | 128 and 512 in | 49 | 6.9 | 1%, 3% | 141, 143 | 16.4 s | 7.4 s |

- **The 8B fits next to the 1.7B.** With both loaded, 9.37 GB of the
  16.6 GB were available, and 9.25 GB after the grid. The servers' own
  memory was 1.27 GB and 4.14 GB, and the pages of the mapped GGUF files
  1.29 GB and 5.02 GB.
- **The machine was quiet.** The three repetitions of a call differ by at
  most 6% (the 1.7B) and 1% (the 8B), against 23 to 36% in this container.
- **The profile fits best on the sizes the agents use.** Fitted to the
  whole grid, it overestimates every call with 128 or 512 tokens in, by 5
  to 17%, and underestimates the calls with 2048 tokens in. This is the
  slowdown of decoding as the input grows (39% and 19% at 2048 tokens).
  Fitted to the calls with 128 and 512 tokens in, about the size of F3's
  prompts, it is within 6% of every one of them.
- **The author's machine is faster than this container:** it decodes 1.6 to
  1.7 times as fast, and prefills 15 to 21% faster.

**Licenses:** all five models are Apache 2.0, on each repository and in
Qwen's README. Apache 2.0 has no clause about the answers a model gives, so
the cache can be published.

### The wall time of recording G3

G3 records 12 runs (ADR-0003, decision 9). Their number of calls depends on
the rApp's period and the task rate, which are YAML defaults still open, and
on the simulated time. With an rApp every 1 s and 2 tasks/s per UE (the
rate of the F2 examples), one simulated second costs:
- each of the 9 rApp runs, at most 3 calls: the agent, the observation
  shadow (the agent's model) and the model shadow;
- each of the 3 device runs, 12 tasks with 2 calls each, plus 12 calls of
  the model shadow if it joins.

On the author's machine, the profile fitted to 128 and 512 tokens in
gives the wall time of a call with the mean tokens of question 1. An rApp
call (415 tokens in) takes 3.5 s on the 1.7B (46 tokens out) and 13.2 s on
the 8B (33 out). A device call (285 in, 11 out) takes 1.7 s and 7.4 s. ns-3
takes up to 9 s of wall time per simulated second: 52 to 88 s for 10 s in
[f2-gate](../f2-gate/README.md), 4 runs at a time on this container's 4
cores. Then:

| | Wall time per simulated second | G3, per simulated second | Simulated time that fits 8 hours |
| --- | --- | --- | --- |
| rApp run | 9 + 2 × 3.5 + 13.2 ≈ 29 s | | |
| device run, without the model shadow | 9 + 12 × 2 × 1.7 ≈ 49 s | 9 × 29 + 3 × 49 ≈ 410 s | 70 s |
| device run, with the model shadow | 49 + 12 × 7.4 ≈ 137 s | 9 × 29 + 3 × 137 ≈ 674 s | 43 s |

These are upper bounds:
- A busy agent skips rApp decisions, and the device agent's queued tasks
  wait for it (ADR-0003, decision 2), so a run makes at most these calls.
- The server reuses the part of a prompt it shares with the previous
  request, such as the system message, and the profile counts the whole
  prompt.

In this container, with the wall times of question 1, the same estimate
gives 68 s and 42 s.

So the model shadow can join the device variant (ADR-0003, decision 9) if
G3's simulated time is about 40 s or less. The simulated time is a YAML
default still to be closed with the advisor (decision 8).

## What it changes

For the next PRs of F3:

- **PR 3, client and cache:**
  - Thinking goes off in each request, so it is part of the cache key.
  - `--cache-ram 0` goes into `docker/compose.yaml`.
  - The answer keeps `timings`, which give each phase.
  - The test of G3.2 compares the manifest's hashes of files that hold wall
    time as it compares those files: without the wall-time fields.
- **PR 4, LLM profiles and Δ:**
  - n_in is `prompt_tokens`, never less the `cached_tokens`, which depend on
    the server's state.
  - The measured mode takes r_p and r_d from the server's timings of each
    phase, not from a regression on the wall time.
  - The first measured profile is the author's machine, fitted to the
    input sizes of F3's prompts. The profile records the range it was
    fitted on.
- **PR 6, prompts:** the rApp answers with a list in the order of its table,
  and the observation enters as compact CSV with units.
- **Memory:** a device profile that someday checks whether a model fits must
  count the server's own memory, not what `docker stats` shows.
- **Models:** Qwen3-1.7B for the agents and Qwen3-8B for the model shadow,
  which fit together on the author's machine. PR 3 lists their GGUF files in
  `data/registry.toml`, from [`models.yaml`](models.yaml).
