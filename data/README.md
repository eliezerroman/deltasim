# Data

Large files are not kept in git. Each is listed in `registry.toml`, keyed by
its path under this folder, with a URL that names a fixed revision, its size
and its SHA-256. `deltasim data fetch` downloads them here and checks them:

```bash
uv run deltasim data fetch                     # list the entries
uv run deltasim data fetch models/Qwen3-1.7B-Q4_K_M.gguf
uv run deltasim data fetch --experiment configs/experiments/<x>.yaml
```

An interrupted download resumes from its `.part` file; a file with the wrong
size or SHA-256 is deleted. Downloaded files stay out of git (`.gitignore`).

- `models/`: the LLM models of F3, in GGUF, for the llama.cpp servers of
  `docker/compose.yaml` (Qwen3-1.7B, 1.3 GB, and Qwen3-8B, 5.0 GB; Apache
  2.0). A replay of the LLM cache does not need them.
- `cache/`: LLM response caches. A run records into the file its experiment
  names (`llm.cache`) ([how-to](../docs/how-to/record-llm-answers.md)). The
  caches of gate G3 are on Zenodo, listed in the registry as
  `cache/llm/<experiment>.jsonl.gz`, and downloaded here by `deltasim data
  fetch` ([how-to](../docs/how-to/reproduce-scenario-b-from-the-cache.md)).
  `cache/tutorial/` is kept in git: the five answers that
  [tutorial 04](../docs/tutorials/04-scenario-b-from-the-cache.md) replays
  (15 kB), listed in the registry with their SHA-256.

One more exception: [recordings/](recordings/README.md) keeps a small recorded
run (under 300 KB) in git, so that the replay backend, its tutorial and the CI
test work offline and without ns-3. The DNN replay tables once planned for F2
are no longer part of the plan
([ADR-0002](../docs/adr/0002-edge-and-offloading.md)).

Data in this folder and in the registry is licensed CC-BY-4.0
(https://creativecommons.org/licenses/by/4.0/), unless an entry says otherwise
(the models have their own license, in their entries).
