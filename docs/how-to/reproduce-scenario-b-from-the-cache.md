# Reproduce a figure of scenario B from the published cache

<!-- docs-test: long -->

Gate G3 ([studies/f3-gate](../../studies/f3-gate/README.md)) ran its LLM
agents once against real LLM servers and published every answer they got
on Zenodo ([10.5281/zenodo.25761608](https://doi.org/10.5281/zenodo.25761608)).
With those answers, anyone can run the same runs again, with no LLM
server, no model and no GPU, and get the same results. This guide does it
for the figure of check G3.4, the wait at the MEC with the rApp there and
in the cloud, and then for all 12 runs of the gate, with release v0.4.0.

## What you need

- Docker, set up as in [tutorial 01](../tutorials/01-first-experiment.md),
  and uv.
- About 100 MB of disk for the two runs of the figure, and 500 MB for the
  12.
- Network access to zenodo.org, for the answers (27 kB for the figure,
  113 kB for the 12 runs).
- About 26 minutes for the figure, its two runs side by side, and about
  76 minutes for the 12, three at a time (25.7 and 75.6 minutes in a
  container with 4 vCPUs, 17.7 minutes for the figure on a Ryzen 5 5500).

## 0. Take release v0.4.0

The runs match the gate's only with its prompts, profiles and experiments,
which are in the clone, and its ns-3 and time model, which are in the
image. Clone the tag and pin its image:

```bash
git clone --branch v0.4.0 https://github.com/eliezerroman/deltasim.git
```

```bash
cd deltasim
```

```bash
export DELTASIM_IMAGE=ghcr.io/eliezerroman/deltasim:0.4.0
```

Every `docker compose` that `gate.py` starts then runs that image, which
the first run downloads. In a new terminal, export it again.

## 1. Download the answers

```bash
uv run deltasim data fetch cache/llm/f3-b-rapp-mec.jsonl.gz cache/llm/f3-b-rapp-cloud.jsonl.gz
```

```text
…
get     cache/llm/f3-b-rapp-mec.jsonl.gz (13.53 kB) from https://zenodo.org/records/25761608/files/f3-b-rapp-mec.jsonl.gz
ok      cache/llm/f3-b-rapp-mec.jsonl.gz (SHA-256 checked)
get     cache/llm/f3-b-rapp-cloud.jsonl.gz (13.54 kB) from https://zenodo.org/records/25761608/files/f3-b-rapp-cloud.jsonl.gz
ok      cache/llm/f3-b-rapp-cloud.jsonl.gz (SHA-256 checked)
```

The first `uv run` in the clone creates its environment, and says so
first. `data/registry.toml` gives each file's URL and SHA-256, and `data fetch`
checks both. The experiments `f3-b-rapp-mec` and `f3-b-rapp-cloud` name
these files in `llm.cache`, and a replay reads them compressed.

## 2. Replay the two runs

The figure compares the rApp at the MEC with the rApp in the cloud, on
seed 1:

```bash
uv run python studies/f3-gate/gate.py replay --experiments f3-b-rapp-mec f3-b-rapp-cloud --seeds 1 --jobs 2
```

```text
2 runs, 0 already done, 2 to run
[  … min] replay f3-b-rapp-…-s1: runs/f3-gate/replay/f3-b-rapp-…-s1/f3-b-rapp-…/…: ok
[  … min] replay f3-b-rapp-…-s1: runs/f3-gate/replay/f3-b-rapp-…-s1/f3-b-rapp-…/…: ok
all 2 runs ok
```

A line comes when its run ends: one for `mec` and one for `cloud`, in
either order, after about 25 minutes, with the run's folder
(`<time>-<hash>`) at the end.

Each run goes through the `deltasim` service of `docker/compose.yaml`,
with `--llm-cache replay`: an answer missing from the cache would stop the
run, naming the agent, the step and the key, and no server is asked. A
stopped `gate.py` can be started again; it skips the runs that ended ok.

## 3. Check them against the published results

```bash
uv run python studies/f3-gate/analyze.py --seeds 1
```

```text
G3.1: not checked (no recording here; the gate's is in results/)
G3.2: not checked (no recording here; the gate's is in results/)
G3.3: pass
G3.4: pass
as published: pass
wrote runs/f3-gate/analysis
```

With no recording of its own, `analyze.py` writes to
`runs/f3-gate/analysis/`, not over the gate's `studies/f3-gate/results/`,
and checks what your replay can show:

- **G3.3:** every decision worked out again from the profiles, the cache
  and the [time model](../explanation/time-model.md), with no code of
  DeltaSim: Δ to the nanosecond, its instants, and the instant each action
  takes effect.
- **G3.4:** the tasks that reach the MEC during an inference of the rApp
  wait longer with the rApp there than with it in the cloud, and every
  wait has its cause.
- **As published:** each run's KPM hash and counts, each decision and each
  task's wait at the MEC are those of the gate's results.

G3.1 and G3.2 need the recording, which only the gate's author has: G3.1
says the 12 recorded runs ended, and G3.2 compares each replay with its
recording. Their verdicts are in
[results/report.md](../../studies/f3-gate/results/report.md).

## 4. Draw the figure

```bash
uv run --group plots python studies/f3-gate/figure.py --out runs/f3-gate/analysis/figure-g3-4.png
```

`--group plots` adds matplotlib for this command only. Open
`runs/f3-gate/analysis/figure-g3-4.png` beside the published
[figure](../../studies/f3-gate/results/figure-g3-4.png): each dot is a
task's wait at the MEC, and the grey bands are the rApp's inferences.

## All 12 runs

The other experiments are the split rApp of scenario A and the agent on
each UE of scenario B:

<!-- docs-test: skip: the 12 runs take about 76 minutes; CI runs the two of the figure -->
```bash
uv run deltasim data fetch cache/llm/f3-llm-rapp-split.jsonl.gz cache/llm/f3-b-device.jsonl.gz
```

<!-- docs-test: skip: the 12 runs take about 76 minutes; CI runs the two of the figure -->
```bash
uv run python studies/f3-gate/gate.py replay --jobs 3
```

<!-- docs-test: skip: the 12 runs take about 76 minutes; CI runs the two of the figure -->
```bash
uv run python studies/f3-gate/analyze.py
```

`--jobs 3` runs three at a time, each on one core with about 200 MB of
RAM; set it to the cores you can spare. The two runs of the figure are
not run again.

## When a check fails

- **A run stops at an answer missing from the cache:** the experiment's
  prompts, models or parameters are not those of the gate. Check that the
  clone is at the tag (`git describe --tags` prints `v0.4.0`) and has no
  changes (`git status`).
- **`f3-b-rapp-cloud`, seed 1, stops at 41 s, the MEC having lost its
  connection to a UE:** the image is older than the gate, whose own fix
  gave the edge's TCP Linux's 15 retransmission timeouts. Check that
  `echo $DELTASIM_IMAGE` prints the image of step 0; without it, compose
  takes `latest`, which can be an old copy, or newer than the gate.
- **`as published` lists a run:** your clone or your image is not
  v0.4.0's. The list names what differs: the KPM hash, a count, or the
  first row of `decisions.csv` or `mec_tasks.csv` that differs.

To record the answers again, with your own servers or models, see
[record and replay LLM answers](record-llm-answers.md).
