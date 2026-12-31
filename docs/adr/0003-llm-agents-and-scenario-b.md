# ADR-0003: LLM agents, the cost of deciding and scenario B (F3)

- Status: accepted on 2026-12-22. The result of the F3 spike was added to
  the consequences on 2026-12-22, its measurement on the author's machine on
  2026-12-25, what PR 3 settled (the client and the cache) on
  2026-12-26, what PR 4 settled (LLM profiles and Δ from tokens) on
  2026-12-26, what PR 5 settled (the busy agent, with an amendment of
  decision 2's formula) on 2026-12-26, what PR 6 settled (the LLM agents and
  their shadows) on 2026-12-26, what PR 7 settled (scenario B, with an
  amendment of check G3.4) on 2026-12-27, and what PR 8 settled (gate G3,
  the edge's TCP and the published cache) on 2026-12-28.
- Date: 2026-12-22
- Deciders: Eliezer

## Context

In F3, Δ, the time an agent takes to decide, stops being a number fixed in
the experiment. Each decision of an LLM agent costs the time and the energy
of processing its tokens on the hardware where the agent runs, and that cost
goes into simulated time. Facts checked before deciding:

- Today Δ is `decision_ms`, fixed per agent in the experiment, and each
  action takes effect at t_apply = t_dec + agent delay + d_obs + Δ + d_action
  ([time model](../explanation/time-model.md)). `deltasim validate` refuses
  Δ longer than the agent's `period_ms`, because an agent still busy when its
  next observation arrives is not modelled (`src/deltasim/config/loader.py`).
- `Agent.placement` (device, MEC or cloud) is a class attribute that no code
  reads. At most one agent per experiment may decide per task.
- [ADR-0001](0001-structural-decisions.md) (decision 3) already plans the LLM
  cache as a Zenodo file listed in `data/registry.toml` with its SHA-256.
- An LLM server does not promise the same answer twice. The documentation of
  the llama.cpp server
  ([tools/server/README.md](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md),
  read on 2026-12-22) warns that reusing the prompt's prefix (`cache_prompt`,
  on by default) can make results nondeterministic. The same server speaks
  the OpenAI-compatible `POST /v1/chat/completions`, returns the token counts
  in `usage`, takes a JSON schema for the answer in `response_format`, and is
  published as the images `ghcr.io/ggml-org/llama.cpp:server` (CPU) and
  `:server-cuda`.
- Inference has two phases. Prefill processes the whole prompt at once;
  decode generates one token at a time. In a roofline analysis of
  Llama-2-7b, most prefill layers are compute-bound and every decode layer is
  memory-bound ([Yuan et al., 2024](https://doi.org/10.48550/arXiv.2402.16363),
  Section 2.2, Table 1). The phases also draw power differently: the prompt
  phase's power rises with the batch size and the token phase's does not
  ([Patel et al., 2024](https://doi.org/10.1109/ISCA59077.2024.00019),
  Section III-F, Figure 8, Insights V and VI).
- A forward pass of a Transformer costs about 2N operations per token, with
  N the parameters outside the embeddings, plus a term that grows with the
  context ([Kaplan et al., 2020](https://doi.org/10.48550/arXiv.2001.08361),
  Section 2.1, Equation 2.2 and Table 1).
- Prefill and generation throughput, in tokens per second, and the energy
  per token have been measured on phones
  ([Laskaridis et al., 2024](https://doi.org/10.1145/3636534.3690668),
  Section 5.2.2, Figures 3 and 4) and on Jetson boards in several power modes
  (Section 5.5, Figure 11). Energy per token and per response has been
  measured on V100 and A100 server GPUs
  ([Samsi et al., 2023](https://doi.org/10.1109/HPEC58863.2023.10363447),
  Section IV). Models of energy and runtime fitted to input and output tokens
  need an interaction term, input × output
  ([Wilkins et al., 2024](https://doi.org/10.1145/3727200.3727217),
  Section 6.2, Equations 6 and 7).
- In O-RAN, the non-RT RIC runs rApps in control loops longer than 1 s; the
  near-RT RIC runs xApps in loops between 10 ms and 1 s
  ([Polese et al., 2023](https://doi.org/10.1109/COMST.2023.3239220),
  Sections II-B and IV-A).
- Pazzaglia et al. compare two common ways of handling a job of a periodic
  control task that misses its deadline: killing it, or letting it finish,
  with pending jobs served in FIFO order
  ([Pazzaglia et al., 2018](https://doi.org/10.4230/LIPIcs.ECRTS.2018.10),
  Section 5.1). In their case study, a Furuta pendulum, killing gave a worse
  performance and some unstable configurations (Figures 7 and 8); letting
  jobs continue can raise the number of misses, which they call
  self-pushing (Section 5.1.2).
- The roadmap names the shadow agent, the device agent and scenario B, and
  never cuts the shadow agent, but the repository does not define them.
- The author's machine has no GPU and 16 GB of RAM. A server with a GPU may
  be used once there is a stable version.
- Meeting with the advisor on 2026-12-16: the gates up to F3 are functional
  checks, not experiments.

## Decisions

1. **The shadow agent is a measuring instrument with two uses.** A shadow
   asks an agent's question again, logs the answer and never applies it. It
   costs no simulated time, occupies no node and needs no LLM profile. An
   agent may have one or more shadows, and each shadow chooses a model and an
   observation:

   | Shadow | Model | Observation | What it measures |
   | --- | --- | --- | --- |
   | observation | the agent's | the newest true observation at t_apply (t_leave per task), with no degradation and no delay | how much the degradations and the decision's delay change the answer |
   | model | another, usually larger (8B in place of 1B, for example) | the one the agent saw at t_dec | how much the model changes the answer, as on a device that holds only the smaller model |
   | combined (optional) | another | the newest true observation at t_apply | the distance to an ideal agent: larger model, perfect and fresh information |

   The validator refuses the agent's model with the agent's observation: the
   cache key would be the same, and so the answer. Each shadow logs whether it
   agrees with the agent. The shadows do not change the network, so one run
   measures both uses on the same trajectory; what the other decision would
   have done to the network is measured by runs with the same seed, one with
   `decision_ms: 0` (the effect of Δ) and one with the larger model as the
   agent (the effect of the model). On hardware that cannot hold that model,
   its Δ comes from the theoretical mode of decision 5, marked as a
   hypothesis. Rejected: a copy of the agent with Δ = 0 deciding at the same
   instant on the same observation (with no degradation it gives the same
   answers); another agent, such as `greedy-latency`, logged alongside.
2. **A busy agent skips in the policy mode and queues in the per-task
   mode.** An agent decides one thing at a time, and a decision in progress
   always finishes. In the policy mode, the steps that arrive while the agent
   is busy are skipped and logged with the reason `busy`; when free, the
   agent decides on the newest observation. In the per-task mode, tasks wait
   for the agent in FIFO order, and

   ```text
   t_leave = max(t_arrival, t_free) + agent delay + d_obs + Δ + d_action
   ```

   with t_free the end of the agent's previous decision (PR 5 amended this
   formula: see what PR 5 settled, under Consequences); the wait goes to a
   new column `agent_wait_ms` of `tasks.csv`. The rule Δ ≤ `period_ms` leaves
   the validator. In the terms of Pazzaglia et al., the per-task mode is "job
   continued"; the policy mode lets the decision in progress continue too,
   but skips the steps released meanwhile instead of queueing them, so no
   backlog builds up. Killing the decision in progress ("job killed") and a
   limit on a task's wait are designed extensions, with no code. Rejected: a
   queue in both modes (in the policy mode it grows without bound whenever
   the mean Δ exceeds the period); skipping in both (a task would run on its
   device with no answer).
3. **Inference occupies the node where the agent runs.** It is a job in that
   node's FIFO queue (ADR-0002, decision 7), competing with tasks for the c
   slots, and its wait t_queue is part of Δ. A busy MEC slows the rApp down,
   and the rApp slows the MEC's tasks down, with no rule written for either.
   Rejected: a processor of the agent's own (t_queue = 0), which stays as the
   fallback of F3's cut list.
4. **Where an agent runs is a field of the experiment, `runs_on`:** `device`
   or the name of a host in `edge.hosts`. It chooses the hardware of the LLM
   profile and the node whose queue the inference joins. With `device`, the
   agent has one instance per UE, deciding that UE's tasks, and its energy
   comes from the UE's battery; the rule of at most one per-task agent becomes
   at most one per-task agent entry. Without `runs_on`, an agent keeps
   today's behaviour: a fixed `decision_ms`, outside any node. The class
   attribute `placement`, which no code reads, is removed. Rejected: keeping
   the class attribute (the same class could not run in the cloud in one
   experiment and at the MEC in another).
5. **The LLM profile has two modes, measured and theoretical.** It is a new
   YAML kind, `llm`, that ties a model (name, SHA-256 of the GGUF file,
   parameters P, bytes of the weights S) to a device profile of F2, which
   gives the power and the slots. The measured mode has a prefill rate r_p
   and a decode rate r_d, in tokens per second, and a fixed time t_0; the
   theoretical mode is a roofline, with F and B the device's peak compute and
   memory bandwidth and η_F, η_B their efficiencies:

   ```text
   measured:     Δ_inf = t_0 + n_in / r_p + n_out / r_d
   theoretical:  Δ_inf = 2 · P · n_in / (η_F · F) + n_out · S / (η_B · B)
   Δ = t_queue + Δ_inf
   ```

   n_in and n_out are the `usage` of the cached answer, so Δ is the same on
   any machine; the times the server measures are logged and never used.
   Energy is, by default, the node's power model of F2 (linear or CMOS) times
   the inference time; a profile may give joules per token of prefill and of
   decode instead. Every value has a source or is marked as a hypothesis, and
   the validator checks that the agent and the profile name the same model
   file. `decision_ms` takes a number, as today, or `profile`; LLM agents
   default to `profile`, and with `decision_ms: 0` the same agent is the ideal
   agent. Simplifications, documented: the whole prompt is processed at every
   decision (reusing the KV cache across decisions is an extension); and the
   terms that grow with the context, Kaplan et al.'s attention term and
   Wilkins et al.'s interaction term, are left out, so a decode token costs
   the same whatever the prompt's length (an interaction coefficient is a
   designed extension). Rejected: the measured mode only.
6. **Client, reference server, models and response cache.** The client
   speaks the OpenAI-compatible `POST /v1/chat/completions`, with Python's
   standard library and no new dependency. The reference server is
   llama.cpp's, one service per model in `docker/compose.yaml`, with the
   image pinned by digest and CPU only; the CUDA image is in a compose
   profile, for a later test on a GPU server. The experiment declares its
   models in `llm.models` (name, SHA-256 of the GGUF file, URL of the
   server), and agents and shadows name a model. F3 uses two small open
   models: one for the agents and a larger one for the model shadow, chosen
   in the spike by wall time, by memory (both on the author's machine at
   once) and by a license that allows publishing their answers; each file is
   listed in `data/registry.toml` with its SHA-256. The cache key is the
   SHA-256 of the request in canonical JSON: the model and its file's
   SHA-256, the messages, the temperature, the seed, the token limit and the
   answer's schema, and nothing of the run. The cache is an append-only JSONL
   file, written under a file lock, in two modes:

   | Mode | On a hit | On a miss |
   | --- | --- | --- |
   | `record` | uses the stored answer | calls the server and stores the answer |
   | `replay` | uses the stored answer | stops the episode with an error that names the agent, the step and the key |

   CI runs no LLM: tests use a fake OpenAI-compatible server and a small
   cache in the repository. Rejected: Ollama; a commercial API (paid, needs a
   key, closed model).
7. **An invalid answer falls back, with no retry.** Broken JSON, a target
   that does not exist and an answer cut by the token limit are invalid. The
   agent falls back to a default (rApp: no action, the previous policy holds;
   per task: the task runs on its device), Δ counts because the time was
   spent, and each case is logged with its reason. A retry is a designed
   extension. Rejected: one retry, counted in Δ.
8. **Scenario B is scenario A's ns-3 program with its own YAML.**
   `configs/scenarios/scenario-b.yaml` points to `deltasim-scenario-a` (no
   new C++), with the edge on, a MEC and a cloud whose links have sourced
   values, and MobileNetV2 tasks with Poisson arrivals on every UE. Its
   variants: the LLM rApp in the cloud and at the MEC (`SetPlacement` per UE),
   the device agent (per task), and the baselines `fixed-placement` and
   `greedy-latency` with Δ = 0 and with a fixed Δ. The agents of the three LLM
   variants use the same small model, so only the hardware and the node's
   queue change Δ between them; the shadows measure the rest. The number of
   UEs, the radius, the task rate and the simulated time are YAML defaults,
   closed after the review of scenario A with the advisor. Pairs of models
   for the campaign belong to F4. Rejected: a new ns-3 program (more cells,
   handover), with more C++ and a G0 of its own.
9. **Gate G3 is four functional checks**, in the format of G2:

   | Check | What it checks | Passes if |
   | --- | --- | --- |
   | G3.1 End to end | scenario A with the LLM rApp on `SetLteSplit`; scenario B's rApp-cloud, rApp-MEC and device variants; 3 seeds each, in `record` | all 12 runs end `ok` |
   | G3.2 Reproduction without the server | the same 12 runs in `replay`, with no LLM server reachable | zero cache misses, and every file byte-identical except the wall-time columns and the fields that say whether an answer came from the cache |
   | G3.3 Every decision is consistent | Δ = wait + t_0 + prefill + decode, in ns; n_in and n_out equal the cache's; every t_apply follows the formula; no decision starts while its agent is busy; the energy matches the profile; every invalid answer fell back and was logged; every shadow used the model and the observation of its use | zero problems |
   | G3.4 The node's queue shows in Δ | in rApp-MEC, decisions that find tasks queued wait, and tasks that find an inference wait longer (PR 7 amended this check: see what PR 7 settled) | both waits show in the data, with no rule written for them |

   The agreement with each shadow is reported, with no threshold. Both
   shadows run in the rApp variants; in the device variant, which calls the
   LLM at every task, the model shadow joins if the spike's wall time allows.
   Rejected: G3.1 and G3.2 only, the text of the roadmap.

### Outputs and reproducibility

| File | New or changed | What it holds |
| --- | --- | --- |
| `decisions.csv` | new | one row per decision of any agent: the agent, the step or task, the instants (observation, start, end), the queue wait, prefill, decode, t_0, Δ, n_in, n_out, energy, node, the observation's age when the action is applied, cache hit or miss, the status (`ok`, `invalid`, `busy`) with its reason, and wall time; and one row per shadow and followed decision, with the shadow's name and use, model, observation, answer and agreement (PR 6 moved these rows to a file of their own, `shadows.csv`: see what PR 6 settled, under Consequences) |
| `llm_calls.jsonl` | new | one record per call: cache key, messages, answer, `usage` and the model the server reported (JSONL because it is nested, ADR-0001, decision 7) |
| `tasks.csv` | changed | `agent_wait_ms` |
| `actions.csv` | changed | `decision_id`, linking each action to its decision; `decision_ms` varies per decision |
| `edge_state.csv` | changed | the busy time and energy of inferences per node, apart from tasks' |
| `summary.csv` | changed | per seed: decisions, skipped steps, invalid answers, cache hits and misses, mean Δ and the agreement with each shadow |
| `manifest.json` | changed | an `llm` section: cache mode, each model with its file's SHA-256 and server URL, the shadows of each agent, the hash of each LLM profile and prompt, and the cache's path and SHA-256 at the start and at the end (PR 3 writes all but the shadows, profiles and prompts, which come with them; PR 6 names the shadows and the prompt of each agent in the manifest's `agents`) |

Prompts are YAML templates in `configs/prompts/` (system and user messages),
and the observation enters them as compact text with typed fields and their
units. In `replay`, with the same configuration, seed and cache, every file
is byte-identical except the wall-time columns (`wall_ms` and the times of
`episode.json`); a new test checks this on every file of a run, where the
determinism test of today compares the KPMs only. The manifest keeps the
server's URL and the model's name and never a credential; a commercial API
reads its key from an environment variable.

### Notation

Pazzaglia et al. use Δ for the update freshness: the age, in control
periods, of the state an output was computed from (their Definition 3). In
DeltaSim, Δ is the cost of deciding, and the freshness is the observation's
age when the action is applied, in milliseconds, a column of
`decisions.csv`. They also apply every output at a fixed instant, the
deadline (the Logical Execution Time paradigm, their Section 3.1); DeltaSim
applies an action when its decision ends, at t_apply.

## Amendments

- **ADR-0001, decision 5:** LLM profiles and prompt templates join the
  validated YAML.
- **ADR-0002, decision 3:** in the per-task mode, a task's decision can wait
  for its agent (decision 2 above).
- **ADR-0002, decision 4:** a third profile kind, `llm`, ties a model to a
  device profile.
- **ADR-0002, decision 7:** inference jobs share the FIFO queue with tasks.

## Consequences

- Easier: Δ follows from each answer and from hardware with a source, the
  same on any machine; a run with LLM agents can be repeated without a server
  or a GPU; the cloud vs edge comparison and the cost of a smaller model come
  from the same runs.
- Harder: recording the cache on a CPU takes wall time, the more so with the
  device agent (one call per task) and a model shadow (one more call per
  decision); outputs grow; the agent interface gains an optional hook for
  the LLM cost, while `decide(obs)` and a numeric `decision_ms` keep working.
- The spike (`studies/f3-spike`) answers four questions before the code:
  1. Does the reference server, in compose and on CPU only, answer within the
     JSON schema and report `usage`?
  2. How much wall time and memory do the candidate models for the agent and
     for the model shadow cost on the author's machine, loaded at the same
     time? Does each license allow publishing the answers?
  3. How many tokens does the prompt of an observation with 6 UEs have?
  4. Does recording and then replaying through the cache give the same run?
     The spike uses the replay backend, which needs no ns-3.
- Spike result ([studies/f3-spike](../../studies/f3-spike/README.md),
  2026-12-22 and 2026-12-25): the decisions stand. Functional checks with
  llama.cpp build b13597 and five models of the Qwen3 and Qwen2.5 families,
  all Apache 2.0, in Q4_K_M. Questions 1, 3 and 4 ran in a cloud container
  with 4 vCPUs and no GPU; question 2 ran there and on the author's machine
  (a Ryzen 5 5500 with 6 cores, 16 GB and no GPU).
  - Every answer kept to the JSON schema and reported `usage` and
    `timings`, CPU only: 50 rApp and 10 device requests per model of the
    recommended pair, and 20 and 5 per model of the others.
  - The prompt of an observation with 6 UEs has 358 to 426 tokens for the
    rApp and 279 to 285 for the device agent, with the system message and
    the chat template. In each pair, both models count the same tokens.
  - Recording and then replaying through the cache gives the same run, with
    no server reachable, and two recordings from an empty cache give the
    same answers.
  - The models of decision 6 are Qwen3-1.7B for the agents and Qwen3-8B for
    the model shadow. On the author's machine, with both loaded, 9.25 GB of
    16.6 GB stayed available. The Qwen2.5 pair (1.5B and 7B) and Qwen3-4B
    passed the same checks in the container, and stay as alternatives.
  - Decoding slows down as the input grows. On the author's machine, a
    decode token costs 2 to 5% more at 512 tokens in than at 128, about the
    size of F3's prompts, and 19 to 39% more at 2048. Decision 5 leaves this
    term out. Fitted to the calls with 128 and 512 tokens in, the measured
    mode is within 6% of each of them. Fitted to the whole grid, up to 2048
    tokens in, it overestimates those calls by 5 to 17%.
  - With the author's profile, an rApp call takes about 3.5 s on the 1.7B
    and 13 s on the 8B, and a device call 1.7 s and 7.4 s. Recording G3
    (decision 9) then takes at most about 410 s of wall time per simulated
    second, or 674 s with the model shadow in the device variant. 8 hours
    hold 70 s and 43 s of simulated time. The model shadow joins the device
    variant if the simulated time closed with the advisor (decision 8) is
    about 40 s or less.
- What PRs 3 to 6 must do because of the spike:
  - Turn thinking off in every request (`chat_template_kwargs:
    {enable_thinking: false}`), as part of the cached request. With the
    chat template's default, Qwen3 thinks before it answers: 7 to 10 times
    the output tokens, and an answer can run out of tokens before its JSON.
  - Run each server with `--cache-ram 0`. By default, llama.cpp's server
    keeps up to 8 GiB of past prompts in RAM, so the caches of two servers
    alone could take all of a 16 GB machine. The slot still reuses the
    prefix it shares with the last request, unless the request turns that
    off, as PR 3 does (below).
  - Take n_in from `usage.prompt_tokens`, never less `cached_tokens`: that
    field counts the prompt tokens the server reused from its previous
    request, so it depends on the server's state, and two recordings of the
    same run differed in it.
  - Fit r_p and r_d of the measured mode to the server's timings of each
    phase, on calls with the input sizes of the agents' prompts, and record
    that range in the profile. A regression on the wall time alone gives a
    negative t_0.
  - Have the rApp answer with a list of fractions in the order of its
    table: 46 output tokens on average, against 122 with one object per UE.
  - Count a server's own memory (`RssAnon`), not what `docker stats` shows,
    which adds the pages of the mapped GGUF file.
- What PR 3 settled, with the client and the cache (`deltasim.llm`):
  - The cache mode is a command-line option, `deltasim run --llm-cache
    record|replay`, `replay` by default, recorded in the manifest and not in
    the configuration. A recording and its replay then have the same
    `config.resolved.yaml` and `config_sha256`.
  - `llm.models` names each model's file by its entry in
    `data/registry.toml`, and the loader copies its SHA-256; no experiment
    repeats a hash. The server URLs default to the compose service names
    (`http://llm-agent:8080`), because recordings with ns-3 run in the
    container; outside it, `--set` points them at 127.0.0.1.
  - Where an answer came from (`cache` in `llm_calls.jsonl`, and the counts
    of hits and misses) differs between a recording and its replay, like the
    wall times, and is left out of G3.2's comparison.
  - A server that fails while recording stops the episode, with no retry;
    what was recorded stays in the cache, and running again resumes from
    it. Before the first episode, `record` asks each server which file it
    runs (`GET /v1/models`) and stops if it is not the model's.
  - The cache key covers a key version, the model file's SHA-256 and the
    request body as sent, including the model's name. A test fixes the key of
    a sample request, so a change of the key cannot go unnoticed.
  - A recording of scenario A with ns-3 and an agent asking Qwen3-1.7B, and
    its replay with the servers stopped, gave the same files and the same
    `kpm_sha256`: the same answers gave the same actions and the same network.
  - In llama.cpp's `timings`, `prompt_n` leaves out the tokens the slot
    reused (`cache_n`), while `usage.prompt_tokens` counts them all: one
    more reason for n_in to come from `usage.prompt_tokens`.
  - Every request sends `cache_prompt: false`, as part of the cached
    request. With the default, the slot reuses the prefix the prompt shares
    with the previous request, and the logits are then not guaranteed to be
    bit for bit the same
    ([the server's README at build b13597](https://github.com/ggml-org/llama.cpp/blob/b13597/tools/server/README.md),
    `cache_prompt`). On the author's machine, two recordings of the same run
    gave the first request the same text but 19 and 18 output tokens, and
    n_out goes into Δ (decision 5). Without the reuse, the same request got
    the same tokens and logprobs after three different requests. Each
    request then processes its whole prompt, which is what the spike's fit
    measured and what Δ charges.
- What PR 4 settled, with LLM profiles and Δ from tokens
  (`deltasim.decisions`):
  - An agent with `decision_ms: profile` and no `runs_on` runs on no node:
    t_queue = 0, and the energy of its inferences is only in
    `decisions.csv`, not in any node's. Its profile still names a device,
    for the power.
  - The inference of an agent on a node enters the node's queue at
    t_enter = t_dec + d_obs, when the observation reaches the agent, not at
    t_dec. With d_obs > 0, ns-3 is woken at t_enter, the job is queued there,
    and the decision's actions are sent from that pause with the same
    t_apply as before. A task that reaches the node between t_dec and
    t_enter is ahead of the inference in the queue. A `SetLteSplit` decided
    this way stops the episode: the `ControlBridge` takes the actions of a
    step only at that step's pause, and taking them later needs a change in
    ns-3's C++ (a designed extension).
  - A decision is one job, however many calls it makes: Δ_inf sums the
    calls, with t_0 counted once per call. A decision with no call takes no
    time and queues no job.
  - The measured mode has profiles of Qwen3-1.7B and Qwen3-8B on the
    author's machine, fitted by the spike; the theoretical mode has an
    example on a made-up device, every device value a hypothesis. The
    profiles of scenario B come with it (PR 7).
  - A fifth kind of source, `{study, where}`: a value copied from a JSON
    file of a study in the repository, at a JSON pointer. `deltasim
    validate` checks that the value is within 0.1% of the file's, so a
    profile cannot drift from the study that measured it.
  - The power of an inference above idle is the theoretical device's power
    model with one slot busy, or, for a measured device, whose power is
    given per task class, the profile's `power_w`. Joules per token, which
    decision 5 allowed, is a designed extension.
  - `runs_on: device` gives each UE with tasks its own instance of the
    per-task agent, with its own queue (its UE) and a seed derived from the
    episode's seed and the instance's name (`<agent>/ue-<imsi>`).
  - Until the busy agent (PR 5), an agent still deciding when its next
    decision starts stops the episode, with the agent, the two decisions and
    the instants in the message.
  - `decisions.csv` is written for every run, with a row per decision of
    any agent, a fixed `decision_ms` included. Its statuses are `ok`,
    `invalid` and `episode_ended` (an observation that reaches the agent at
    or after the end). Its `obs_age_ms` is the observation's age when the
    decision ends, end − t_obs: the age at t_apply for actions without an
    agent or action delay. A decision can send several actions with
    different delays, so the age at each action's t_apply is its
    `t_apply_ms` in `actions.csv` less the decision's `t_obs_ms`.
  - A measured profile records the token ranges it was fitted on. A call
    outside them is marked in `decisions.csv` (`outside_fit`), counted in
    `episode.json`, and warned about once per agent and episode: its Δ is
    an extrapolation.
- What PR 5 settled, with the busy agent (`deltasim.decisions`):
  - **Amendment of decision 2's formula.** A task reaches its agent at
    t_arrival + d_obs, with the newest observation at its arrival and the
    edge as it was then, and the agent takes it at
    t_take = max(t_arrival + d_obs, t_free), so

    ```text
    t_leave = max(t_arrival + d_obs, t_free) + agent delay + Δ + d_action
    agent_wait = t_take − (t_arrival + d_obs)
    ```

    The formula of decision 2 added d_obs after the wait: a task that
    found its agent busy would have waited for its observation once more,
    after the agent was free. With the amendment, an agent with Δ = 0 never
    makes a task wait, and t_leave = t_arrival + agent delay + d_obs +
    agent_wait + Δ + d_action.
  - Every agent can be busy, a fixed `decision_ms` included: a decision
    keeps the agent busy from t_take to its end. The validator no longer
    bounds Δ.
  - In the policy mode, an agent is free at a step if its previous decision
    ended at or before the step's t_enter = t_dec + d_obs. It then decides
    on that step's observation; ns-3 is not paused for an agent that becomes
    free between steps, so "the newest observation" of decision 2 is the
    one of its next step. A skipped step is a row of `decisions.csv` with
    status `busy` and a reason naming the decision under way; `summary.csv`
    counts `skipped_steps` (and `invalid_answers`), and the first skipped
    step of each agent and episode is a warning on stderr.
  - In the per-task mode, `decide_task` is called at t_take, not at the
    arrival. A task still waiting at the end of the episode is never
    decided: no LLM call, no row in `decisions.csv`, and `unfinished` in
    `tasks.csv` with an empty `agent_wait_ms`. With `runs_on: device`, each
    UE's instance has its own queue.
  - `agent_wait_ms` is a column of `decisions.csv`, `actions.csv` (where
    `delay_ms` sums it with the four delays) and `tasks.csv` (where
    `decision_ms` = t_leave − t_arrival − `agent_wait_ms`), so each table
    keeps its sums.
  - A per-task agent's `decide(obs)` at a step is a decision only if it
    returns actions or asks an LLM; otherwise it takes no time and leaves no
    row, and it is not called at the steps while the agent is busy with a
    task. `greedy-latency` learns from each observation and returns nothing,
    which would otherwise have filled `decisions.csv` with empty rows.
  - An agent that decides per step on a host must see its observations
    within its period, d_obs < `period_ms`: otherwise its next step comes
    before its decision has entered the host's queue, and whether it is busy
    then is not known. The validator refuses an `obs-delay` that long, and
    a custom degradation that delays the observations that long stops the
    episode. Not modelled.
- What PR 6 settled, with the LLM agents and their shadows
  (`deltasim.agents.llm`, `deltasim.shadows`):
  - **Amendment of the outputs table.** The rows of the shadows are a file
    of their own, `shadows.csv`, not rows of `decisions.csv`: a shadow has
    a use, a model, two outcomes, an agreement and a distance, which a
    decision has not, and `decisions.csv` keeps one row per decision. The
    manifest's agents name each prompt by its name and SHA-256, with their
    shadows.
  - One class, `llm-rapp`, decides the split or the placement of every UE
    (`params.action`), and `llm-device` places each task. Each asks one
    question per decision: the agent's prompt, filled with the observation,
    and a JSON schema of one value per UE, in the order of its table, or
    one target per task.
  - Prompts are files of `configs/prompts/`, with the system and user
    templates, `max_tokens` and the sampling. Each agent has a closed set of
    fields, and a template that uses another is refused when the experiment
    loads; the tables of UEs and nodes are CSV written by the agent. The
    resolved config holds each prompt with the SHA-256 of its file. The
    sampling is the one Qwen suggests for the non-thinking mode, in the
    model cards of Qwen3-1.7B and Qwen3-8B (temperature 0.7, top-p 0.8,
    top-k 20, min-p 0).
  - The seed of each question is derived from the episode's seed and
    `<agent>/k-<step>` or `<agent>/task-<id>`, below 2^31: the same question
    gets the same seed in any run, whatever was asked before it. A shadow
    asks with the seed of the agent's question.
  - The agent checks an answer a second time, for what the schema cannot
    say (one value per UE, a fraction from 0 to 1, a target that exists).
    The check is a function given to the LLM service's `chat` (`check=`), so
    its reason is the answer's `invalid` in `llm_calls.jsonl`, written once,
    beside `length` and `json`. An invalid answer falls back (decision 7):
    the rApp to the values in force, `llm-device` to the device.
  - The rApp sends only the values that change from those in force, which
    start at ns-3's 50/50 split and at `device` (at `edge.initial_target`
    since PR 7).
  - An LLM agent decides with `decision_ms: profile` by default. Without an
    `llm_profile` the experiment is refused, and the message names
    `decision_ms: 0` for the ideal agent; the profile must be of the model
    the agent asks.
  - Shadows are listed on the agent's entry, `{use: observation}` and
    `{use: model, model: <name>}`, each named `<agent>/<use>`. The validator
    refuses a shadow on an agent that asks no LLM, a second shadow of the
    same use, `use: model` with the agent's own model, `use: observation`
    with another model, and `use: combined`, a designed extension with no
    code.
  - The observation shadow asks on the grid at step ⌊(t_apply − 5 ms) / T⌋,
    with t_apply = the decision's end + d_action, and per task at t_leave,
    at a pause ns-3 is woken for; with t_apply at or after the end of the
    episode it asks nothing (`episode_ended`). The model shadow asks at once,
    logged under the agent's step. The extra pauses change nothing in the
    network: in ns-3, a run with shadows has the same KPM, actions and tasks
    as one without.
  - The distance between two outcomes is the mean absolute difference of
    the splits, or the share of UEs (or the task) whose target differs; two
    outcomes agree at distance 0. `summary.csv` gives the share of
    agreement of each use.
  - The test against the real servers replays 7 s, not the 3 s first
    planned: the rApp's first decision takes about 3.1 s on the author's
    profile, so only a longer run has a decision whose observation shadow
    asks and one that ends after the episode.
- What PR 7 settled, with scenario B (`configs/scenarios/scenario-b.yaml`
  and the five `configs/experiments/f3-b-*.yaml`):
  - **Amendment of check G3.4.** A decision waits in the queue only if both
    of the MEC's slots are busy when it starts. With 20.8 ms tasks and
    6 tasks/s at the MEC, that happens to about 0.7 % of the decisions
    (Erlang C with two servers); with about 7 decisions a run and 3 seeds,
    the chance of seeing one is about 14 %. Filling the MEC would take about
    10 tasks/s per UE, some 12 Mb/s of uplink each, far beyond G2. So the 12
    runs check the half that a realistic load shows: tasks that find an
    inference at the MEC wait longer (rApp-MEC against rApp-cloud, with the
    same seed), and each wait has its cause in the node's log. The other
    half, a decision that finds its node full waits, is an ns-3 test with the
    fake server and a load set with `--set`
    (`tests/integration/test_scenario_b_ns3.py`: the MEC as a Raspberry Pi 4,
    one slot, under 4 tasks/s per UE). Rejected: a higher load in the gate's
    runs, far from any realistic scenario and into the TCP stalls seen in
    G2.
  - `edge.initial_target` says where a UE's tasks run until an action places
    them: `device` by default, as before (left out of the canonical config,
    so older runs keep their hash), or a host of `edge.hosts`. The rApp
    variants start at `mec`: in a short run, the rApp with Qwen3-1.7B kept
    every UE where it was, and with no task at the MEC, G3.4 would have
    nothing to measure. The rApp's values in force start there.
  - The MEC and the cloud are the same `xeon-e5645`, so between rApp-cloud
    and rApp-MEC, Δ changes only through the node's queue and the links. The
    UE is `raspberry-pi-4-fp32`: MobileNetV2 takes 193 ms on it and 20.8 ms
    on the Xeon, plus the upload, so where to run is a real choice.
  - Each link's delay is half the RTT past the first three hops of a 5G
    path, from the crowd-sourced medians of `xu2021cloud` (Section 3.1:
    11.7 ms to the nearest edge, 1.35 times that to the nearest cloud, and
    2.1 % and 17.8 % of each past the first three hops, Table 3): 0.123 ms to
    the MEC and 1.406 ms to the cloud. The rate stays 10 Gb/s, a hypothesis
    far above the radio's. A check with 1 Gb/s (`f3-b-fixed-placement`, all
    tasks to one host, 10 s, seed 1) did not give the same uploads, as
    planned: the median upload changed little (208 to 221 ms to the MEC, 321
    to 380 ms to the cloud), but to the MEC, UEs 5 and 6 finished 3 and 1 of
    their 10 uploads at 10 Gb/s and 9 and 10 at 1 Gb/s. Which uploads stall
    for seconds (the stalls of G2, `studies/f2-gate`) moves with small
    changes of timing; it goes into the review of scenario A with the
    advisor, with the stalls.
  - The LLM profiles of scenario B are theoretical, with η_F and η_B from
    the author's measurement of Qwen3-1.7B on the Ryzen 5 5500; the same η
    predicts the measured Qwen3-8B within 9 % (prefill) and 2 % (decode)
    ([edge models](../reference/edge-models.md#llm-profiles-1)). A
    Cortex-A72 does 8 FP32 FLOP per cycle (Arm's optimization guide), not
    the 16 first assumed, so a decision of the device agent takes about
    19.5 s, not about 10 s. On the Xeon, a decision of the rApp takes about
    17.2 s. Both are lower bounds: llama.cpp's kernels for those cores are
    slower than for the Ryzen's. (PR 8 took η_B from the author's DDR4-2400:
    20.6 and 17.4 s in gate G3; see what PR 8 settled.)
  - The defaults are provisional, marked so in the YAML and closed with the
    advisor: 6 UEs, a radius of 200 m, scenario A's speeds and downlink
    flow, tasks at 1 Hz per UE from 1000 ms, and 120 s. The rApp asks every
    2000 ms, not the 1000 ms first planned: a loop longer than 1 s, as for a
    non-RT rApp (`polese2023understanding`, Section IV-A), and the period of
    the example `f3-llm-rapp-split`.
  - Every variant has the same task rate, so that they compare. The device
    agent, at about 19.5 s a task and 1 task/s, is saturated (ρ = λΔ ≈ 19;
    20.6 in gate G3):
    its queue grows for the whole run and most tasks are never decided. That
    is reported, not tuned away.
  - Both shadows run in every LLM variant, the device's included: with a Δ
    this long there are few decisions: the calls of a 120 s run of the
    device variant take an estimated 12 min on the author's machine.
  - One experiment file per variant, `f3-b-rapp-cloud`, `f3-b-rapp-mec`,
    `f3-b-device`, `f3-b-fixed-placement` and `f3-b-greedy-latency`. The
    baselines decide with Δ = 0; each header gives the `--set` for a fixed
    Δ (17180 ms, the rApp's; 19450 ms, the device agent's; PR 8 set them to
    gate G3's means, 17404 and 20645 ms) and for the other targets.
  - Tutorial 04 replays 30 s of rApp-MEC from a cache of five answers kept
    in git (`data/cache/tutorial/`, listed in `data/registry.toml` with its
    SHA-256 at the commit that added it). The cache of G3 is published with
    PR 8.
- What PR 8 settled, with gate G3 (`studies/f3-gate`):
  - **G3 passed.** The 12 runs of decision 9 were recorded on 2026-12-28 in
    a Linux container with 4 vCPUs and no GPU, against the two llama.cpp
    servers on CPU, and replayed with the servers down. All 12 ended ok
    (G3.1), and each replay is its recording, byte for byte outside a
    closed list of wall times and cache counts (G3.2).
    `analyze.py` works every decision out again from the profiles, the
    cache and the time model, with no code of `deltasim`: 0 problems in
    558 decisions, the skipped steps included, and `--self-check` finds
    the two errors it plants. G3.4 as amended by PR 7: tasks that reach the
    MEC during an inference wait 0.9 to 1.3 ms on average with the rApp
    there, and 0.015 to 0.025 ms with it in the cloud, each wait with its
    cause in the node's log.
  - **Δ, as measured.** The theoretical profiles take η_B = 0.929 from the
    author's two DDR4-2400 modules in dual channel (38.4 GB/s): a decision
    of the rApp takes 17.2 to 17.5 s on the Xeon (mean 17.4 s, 577 to 588
    tokens in, 39 to 42 out), one of the device agent 20.4 to 20.7 s on the
    Raspberry Pi 4 (mean 20.6 s, 298 to 304 in, 10 or 11 out). Both are
    still lower bounds. The rApp skips 53 of its 60 steps; the device
    agent, at ρ ≈ 20.6, decides 36 tasks a run and 28 to 30 finish.
  - **The prompts state a goal** in one sentence and leave out the LTE
    SINR, which this build of ns-O-RAN never measures; both were settled
    when the prompts were reviewed before the recording. Uplink rates and
    feedback from the tasks wait for F4: the placement rApp, which sees
    neither, kept every UE at the MEC in 39 of its 42 decisions, and the
    split rApp answered 0.5 for every UE in all 45 of its own; the gate
    reports both.
  - **The edge's TCP gives up after Linux's 15 retransmission timeouts.** A
    first recording stopped when the MEC's connection to a UE gave up after
    ns-3's 6, during a radio outage of scenario B, 9.2 s after its last new
    ACK. 6 is not Linux's 15 (`tcp_retries2`), and ns-3's backoff is not
    Linux's: `TcpSocketBase::SendEmptyPacket` sets the RTO back to its
    estimate whenever the socket sends an empty segment, as the MEC did to
    acknowledge the UE's uploads, so the timeouts came 0.4 to 3.5 s apart.
    The edge's sockets now take 15
    (`ns3::deltasim::EdgeOffload::TcpDataRetries`, in DeltaSim's own
    module; nothing in ns-3 or ns-O-RAN changed). It gives more room, not
    Linux's 924.6 s; a lost connection still stops the run, naming the UE
    and the instant. The 11 other runs came out as before (compared as
    G3.2 compares a replay), and the run that had stopped lived through
    that outage and a longer one. ns-3's backoff goes to the review of
    scenario A with the advisor, with the stalls of G2.
  - **What "rApp" means in DeltaSim.** The name gives the agent's loop
    (longer than 1 s, as in the non-RT RIC) and where it runs (the cloud or
    the MEC), not its interfaces: its actions reach ns-3 and the edge model
    directly, at t_apply. In O-RAN, an rApp would state a policy over A1,
    an xApp in the near-RT RIC would enforce it over E2, and where a UE's
    tasks run would be a decision of the edge's orchestration, outside the
    RAN. Those steps are left out, as the real RIC with A1 is (below):
    an xApp in between would be a second agent with a Δ of its own, and G3
    measures one. Their delay can be given as the action's `delay_ms`; what
    is lost is the xApp's translation of the policy into control. The rApp
    variants measure the cost of a slow decision loop, not an O-RAN
    deployment. Whether the dissertation keeps the name, and whether an xApp
    between the rApp and the network comes in a later phase, go to the
    advisor.
  - **The cache is published.** The four caches are on Zenodo
    ([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)),
    CC-BY-4.0, as `.jsonl.gz` written with `gzip -n -9`, listed in
    `data/registry.toml`, which `deltasim data fetch` downloads and checks.
    A replay reads them as they are; recording reads and appends to a plain
    `.jsonl`, so recording again takes `--set llm.cache=<file>.jsonl`.
    Release 0.4.0, the first with gate G3, replays them as published
    ([10.5281/zenodo.25839037](https://doi.org/10.5281/zenodo.25839037)).
- Left out of F3: negotiation between agents, scenario C, `deltasim sweep`
  and `deltasim collect` (F4); reusing the KV cache across decisions; retries
  after an invalid answer; delays that vary (jitter); tasks in the replay
  backend; the real RIC with A1; a memory limit in device profiles that would
  refuse a model too large for the device; killing a busy decision.
- Revisit if: the spike finds that the server does not report `usage` with a
  JSON schema; replaying is not byte-identical; recording G3 on a CPU takes
  too long even with a short simulated time.
