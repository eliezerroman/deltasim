# DeltaSim gate G3: recorded LLM answers for four experiments

The answers that the LLM agents of DeltaSim's gate G3 received from their
servers, kept so that the 12 runs of the gate can be repeated with no LLM
server, no model and no GPU. A replay sends no request: each of the agents'
requests is looked up by its key, and the recorded answer is used as if the
server had sent it. The gate, its criterion and its results are in
`studies/f3-gate/` of DeltaSim, <https://github.com/eliezerroman/deltasim>.

## Files

| File | Experiment | Answers | Bytes | SHA-256 |
| --- | --- | --- | --- | --- |
| `f3-llm-rapp-split.jsonl.gz` | `f3-llm-rapp-split`: the split rApp, scenario A, 60 s | 134 | 31147 | `308a5174f76fc8ea49fdc63c8b8f724dacfa756c36caaf2dd8c2d46bdec54a05` |
| `f3-b-rapp-cloud.jsonl.gz` | `f3-b-rapp-cloud`: the placement rApp in the cloud, scenario B, 120 s | 60 | 13539 | `40f0b6838152596ce3b5b1e2e9e130bbba65f69fb1e64d43f7159c39e5b002d9` |
| `f3-b-rapp-mec.jsonl.gz` | `f3-b-rapp-mec`: the placement rApp at the MEC, scenario B, 120 s | 60 | 13531 | `f89492f1adf393365e18eba60cccfbea97ef3eec83d15118a9b8029004f3026e` |
| `f3-b-device.jsonl.gz` | `f3-b-device`: an agent on each UE, scenario B, 120 s | 306 | 55078 | `17e94890f4da0cd88238dbd9646e2e17d04c4f833c1836027c1ba3024ed98f89` |

Each file is a gzip-compressed JSON Lines file (written with `gzip -n -9`,
so the same content gives the same bytes), one recorded answer per line:

- `key`: the SHA-256 of the request and of the model's file, the key a
  replay looks up;
- `model` and `model_sha256`: the model's name in the experiment and the
  SHA-256 of its GGUF file;
- `request`: the OpenAI-compatible chat request as DeltaSim sent it (the
  messages, the sampling settings and the JSON schema of the answer);
- `response`: the server's response as received, with its token counts
  (`usage`) and its timings;
- `recorded_utc`, `wall_ms` and `v`: when the answer was recorded, the wall
  time of the request, and the format's version.

The agents and their observation shadows asked Qwen3-1.7B (365 answers),
the model shadows Qwen3-8B (195). Both are Apache 2.0, from `ggml-org`,
Q4_K_M:

| Model | SHA-256 of the GGUF file |
| --- | --- |
| Qwen3-1.7B-Q4_K_M.gguf | `d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5` |
| Qwen3-8B-Q4_K_M.gguf | `d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785` |

## How they were recorded

On 2026-12-28, in a Linux container with 4 vCPUs and no GPU, with
llama.cpp's server, build b13597 (commit cbaade73f), image
`ghcr.io/ggml-org/llama.cpp:server-b13597@sha256:717b514ae769fce39288dcc6eec8f19314d19e8339020881beae7fce03e6928e`,
one server per model, on CPU, 2 threads each, and DeltaSim's image built
from commit `9afc3f2`. Each experiment ran on seeds 1, 2 and 3, and its
three runs recorded into one file. Requests used a temperature of 0.7, top-k 20, top-p
0.8, min-p 0, a seed that DeltaSim sets for each request, at most 512
output tokens, an answer constrained by a JSON schema, no reuse of the
previous request's prompt, and no thinking. A server on another machine, build or
device may answer differently; the replay does not depend on it.

## How to use them

With a clone of DeltaSim whose `data/registry.toml` lists these files
(from the commit that published them on), Docker and uv, from the clone's
root:

```bash
uv run deltasim data fetch cache/llm/f3-llm-rapp-split.jsonl.gz cache/llm/f3-b-rapp-cloud.jsonl.gz cache/llm/f3-b-rapp-mec.jsonl.gz cache/llm/f3-b-device.jsonl.gz
```

```bash
uv run python studies/f3-gate/gate.py replay --jobs 3
```

```bash
uv run python studies/f3-gate/analyze.py
```

`deltasim data fetch` downloads the files from this record and checks their
SHA-256. A replay reads the `.jsonl.gz` as it is. DeltaSim's
`docs/how-to/reproduce-scenario-b-from-the-cache.md` gives the steps, the
time they take, and the output to expect.

## License and citation

The files are under CC-BY-4.0. DeltaSim, which produced them, is
GPL-2.0-or-later, at <https://github.com/eliezerroman/deltasim>: cite it as
its `CITATION.cff` says.

Author: Eliezer Roman, UNICAMP,
[ORCID 0009-0005-7835-6458](https://orcid.org/0009-0005-7835-6458).
