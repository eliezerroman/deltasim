# Record and replay LLM answers

<!-- docs-test: skip: needs the llama.cpp servers and about 7 GB of models; pytest -m llm checks the client by hand -->

An agent that asks an LLM ([LLM agents](../reference/agents.md#llm-agents),
or `self.llm` in your own, [LLM servers](../reference/agents.md#llm-servers))
gets its answers through a cache: one JSON line per answer, keyed by the
request ([ADR-0003](../adr/0003-llm-agents-and-scenario-b.md), decision 6).
You record the answers once, with the LLM servers running; then anyone
replays the same runs from the cache alone, without the servers, the models or
a GPU, and gets the same outputs. This guide shows both sides, with the
example `configs/experiments/f3-llm-rapp-split.yaml`: the LLM rApp of gate
G3.1 on scenario A, with its two shadows. The steps are the same for any
experiment with an `llm:` section.

## What you need

- An experiment with an [`llm:` section](../reference/configuration.md#llm):
  the models its agents ask, and the file of the cache.
- To record: the models (1.3 GB and 5.0 GB) and about 10 GB of free RAM for
  the two reference servers on CPU (measured by the
  [F3 spike](../../studies/f3-spike/README.md)).
- To replay: only the cache file.

## Record

1. Download the models the experiment uses, and check their SHA-256:

   ```bash
   uv run deltasim data fetch --experiment configs/experiments/f3-llm-rapp-split.yaml
   ```

2. Start the two llama.cpp servers of `docker/compose.yaml`. The first start
   loads the models from disk, which can take a minute or two:

   ```bash
   docker compose -f docker/compose.yaml up -d --wait llm-agent llm-shadow
   ```

3. Run the experiment with `--llm-cache record`, into a cache file of your
   own: the example's `llm.cache` names the published answers of gate G3,
   compressed, which a recording does not write. In the container, the
   servers answer to their names (`http://llm-agent:8080`,
   `http://llm-shadow:8080`), and the answers go to `data/cache/`, which the
   container can write:

   ```bash
   docker compose -f docker/compose.yaml run --rm deltasim deltasim run configs/experiments/f3-llm-rapp-split.yaml --set llm.cache=data/cache/llm/my-f3-llm-rapp-split.jsonl --llm-cache record
   ```

   Before the first episode, DeltaSim asks each server which model file it
   runs and stops if it is not the file of `llm.models`, or if a server does
   not answer. An answer already in the cache is not asked again, so running
   the command again after an interruption resumes where it stopped. The
   shadows' questions are recorded with the agent's: in the example, each
   decision of the rApp asks Qwen3-1.7B, its model shadow asks Qwen3-8B the
   same question at once, and its observation shadow asks Qwen3-1.7B again
   when the decision takes effect.

4. Stop the servers when you are done:

   ```bash
   docker compose -f docker/compose.yaml --profile llm down
   ```

Outside the container (the replay backend, for example), point the models at
the ports the servers publish on the host:
`--set llm.models.0.url=http://127.0.0.1:8081 --set llm.models.1.url=http://127.0.0.1:8082`.
Other models of `data/registry.toml` are served the same way, with
`LLM_AGENT_GGUF=<file name>` or `LLM_SHADOW_GGUF=<file name>` before
`docker compose ... up`, and the matching `llm.models` in the experiment.

## Replay

Run the same command without `--llm-cache`: `replay` is the default. No server
is asked:

```bash
docker compose -f docker/compose.yaml run --rm deltasim deltasim run configs/experiments/f3-llm-rapp-split.yaml --set llm.cache=data/cache/llm/my-f3-llm-rapp-split.jsonl
```

Without the `--set`, the run replays the published answers of gate G3
instead, which step 1 downloaded with the models.

A request the cache does not have stops its episode with a `CacheMiss` that
names the agent, the step and the key. That means the run asks something the
recording did not: another seed, more simulated time, a changed prompt or
parameter. Record those answers, or replay what was recorded.

A replay writes the same files as its recording, with the same values,
except the wall times (`wall_*` columns and fields); `cache` in
`llm_calls.jsonl` and the counts of hits and misses, which say where each
answer came from; and what names the run itself (its folder, timestamps and
the ns-O-RAN run id). With the ns3 backend, the network is the same too: the
same answers give the same actions, so `kpm_sha256` matches. Both runs have
the same `config_sha256`: the cache mode is in the manifest
(`llm.cache_mode`), not in the configuration.

Two recordings of the same run, on the same machine and server build, also
get the same answers. Each request tells the server not to reuse the prompt
of the request before it (`cache_prompt: false`): with that reuse,
llama.cpp's answer to a request can depend on what it answered before, even
in the number of tokens. Another machine may still answer differently; the
cache, not the server, is the reference.

## With a GPU

Start the same servers with CUDA instead; they answer to the same names and
ports, so the experiment does not change:

```bash
docker compose -f docker/compose.yaml up -d --wait llm-agent-cuda llm-shadow-cuda
```

They need the NVIDIA Container Toolkit, and have not been tested yet. Stop
them with `docker compose -f docker/compose.yaml --profile cuda down`. A GPU
may answer differently from a CPU, so record and replay a set of runs with the
same servers; the cache, not the server, is the reference.

## The cache file

- Every line holds the key, the model's name and file SHA-256, the request as
  sent, the response as received, and when and how fast it was recorded.
  `llm_calls.jsonl` of each episode has one line per call, with the key
  ([outputs](../reference/outputs.md#llm_callsjsonl--one-line-per-llm-call)).
- Several runs may record into the same file at once, for example seeds in
  parallel: each line is written whole under a file lock, and the first answer
  stored for a key is the one every run uses. Keep the file on a local disk;
  file locks are not reliable on network file systems.
- A line cut by an interrupted run stops the next reading with its number:
  delete that last line, and the answer is asked again when recording.
- To publish a cache, compress it with `gzip -n -9 -k` (`-n` leaves out the
  file's name and time, so the same answers give the same bytes); a replay
  reads the `.jsonl.gz` directly. Recording appends to a plain `.jsonl` and
  refuses a `.gz`, so to record an experiment whose `llm.cache` is a
  published `.jsonl.gz`, give it a file of your own:
  `--set llm.cache=data/cache/llm/<name>.jsonl`.
- The caches of gate G3 are on Zenodo and in `data/registry.toml`:
  `deltasim data fetch cache/llm/<experiment>.jsonl.gz` downloads one, and
  `deltasim data fetch --experiment` downloads it with the models
  ([reproduce a figure of scenario B from the published
  cache](reproduce-scenario-b-from-the-cache.md)).

## Check your setup

With the servers running, these tests record short runs against them,
replay them without the servers and compare the outputs, the example's rApp
and its shadows included (about three minutes in a container with 4 vCPUs
and no GPU):

```bash
uv run pytest -m llm
```
