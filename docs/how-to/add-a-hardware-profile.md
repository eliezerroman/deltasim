# Add a hardware profile

<!-- docs-test: image -->

A hardware profile says how fast a device runs each task and how much power
it draws: a YAML file in `configs/profiles/`, chosen by its name. This guide
writes a profile for a board of your own, validates it, reads the errors the
validator gives, and runs an experiment on it. The fields are in the
[configuration reference](../reference/configuration.md#device-profile--configsprofilesnameyaml), the
models and the library of profiles in [edge models](../reference/edge-models.md).

Validating needs no ns-3; running the experiment at the end does. The
commands run DeltaSim in the container of
[tutorial 01](../tutorials/01-first-experiment.md):

```bash
ds() { docker compose -f docker/compose.yaml run --rm deltasim deltasim "$@"; }
```

Without Docker, `ds() { uv run deltasim "$@"; }` validates as well, and runs
experiments with ns-3 built from source ([how-to](build-from-source.md)).

## 1. Write the profile

A profile has one of two modes. A **measured** profile gives, for each task
class, the time of one task and the energy or average power of the device
while it runs; a **theoretical** one gives cores, clock and a power model, and
the time follows from the task's work
([`example-theoretical.yaml`](../../configs/profiles/example-theoretical.yaml)
is one to copy). This one is measured, for the MobileNetV2 task class
(`configs/task-classes/mobilenetv2-224.yaml`):

```bash
cat > configs/profiles/my-board.yaml <<'EOF'
schema_version: 1
name: my-board
type: device
mode: measured
description: A board of my own, before measuring it; every value is a hypothesis.
slots: 1
idle_power_w:
  value: 2.0
  source: {hypothesis: "the board idle, from the vendor's page; to be measured"}
task_classes:
  mobilenetv2-224:
    exec_time_ms:
      value: 120
      source: {hypothesis: "a guess between the Raspberry Pi 4 and the Jetson Nano"}
    power_w:
      value: 5.0
      source: {hypothesis: "the board under load, from the vendor's page"}
EOF
```

Every number is written `{value, source}`, with its unit in the key. The
source is a paper (`doi` and `where`), a datasheet (`datasheet` and
`where`), a `hypothesis` saying why you chose the value, `derived` with the
computation, or a `study` of the repository and the place of the value in
its JSON file (`where`, a JSON pointer). A value with no source is refused. A profile made only of
hypotheses is valid: the hypotheses stay in the file, and in the
`config.resolved.yaml` of every run that uses it. When you measure the board,
replace each value and its source. A `doi` must also be in
`docs/references.bib`.

## 2. Validate it

```bash
ds validate configs/profiles/my-board.yaml
```

```text
configs/profiles/my-board.yaml: ok (measured device profile, 1 task class(es), 1 slot(s), fingerprint 26eb19601e63)
  DOIs not checked: there is no docs/references.bib above this file
```

The second line comes from the container, which has no `docs/`: there,
DOIs are not checked against `docs/references.bib`. With `uv run deltasim`
in the repository they are. The fingerprint is a hash of the content: the
same for any key order or number spelling, so it changes only when a value
or a source does. The `manifest.json` of every run records it, in
`edge.fingerprints`.

## 3. Read the errors

The validator names the file and, for each problem, the field and what to
do. Break the profile in three places, a value without its source, a negative
time and a misspelled key, keeping a copy of the file:

```bash
cp configs/profiles/my-board.yaml my-board.yaml.orig
sed -i -e '/the board idle/d' -e 's/value: 120/value: -120/' -e 's/^slots: 1/slot: 1/' configs/profiles/my-board.yaml
```

<!-- docs-test: fails -->
```bash
ds validate configs/profiles/my-board.yaml
```

```text
configuration error in configs/profiles/my-board.yaml:
  - idle_power_w has no source: add {doi, where}, {datasheet, where}, {hypothesis}, {derived} or {study, where}
  - task_classes.mobilenetv2-224.exec_time_ms.value: Input should be greater than 0
  - slot: Extra inputs are not permitted; did you mean 'slots'?
```

It exits with status 2, and every problem of the file comes at once. Put the
file back:

```bash
mv my-board.yaml.orig configs/profiles/my-board.yaml
```

Other checks: `name` must be the file's name; the energy of a task (or its
power) must be at least the idle power over the task's time; a task class
the profile names must have its file; a power above `power_ceiling_w`, with
every slot busy, is a warning, not an error.

## 4. Run an experiment on it

Experiments name profiles in their `edge:` section: `ue_profile` for every
UE, and one profile per host. Choose yours from the command line, without
editing the experiment:

```bash
ds validate configs/experiments/f2-fixed-placement.yaml --set edge.ue_profile=my-board --set agents.0.params.target=device
```

```text
configs/experiments/f2-fixed-placement.yaml: ok (1 seed(s), 49 control steps each)
edge: tasks from 1000 ms; every UE is my-board
  host mec: xeon-e5645, link 10000 Mb/s, 1 ms
  host cloud: xeon-e5645, link 10000 Mb/s, 20 ms
  tasks mobilenetv2-224: poisson (rate_hz 2) at UEs 1-6
  files used (fingerprints):
    lte-huang2012: 0fe28d088c08
    mobilenetv2-224: 9c29aaf4721d
    my-board: 26eb19601e63
    nr-mmwave-narayanan2021: 4b2c794731d4
    xeon-e5645: 2950169ae004
```

With `target=device`, every task runs on its UE, on your board:

```bash
ds run configs/experiments/f2-fixed-placement.yaml --set edge.ue_profile=my-board --set agents.0.params.target=device
```

```bash
d=$(ls -td runs/f2-fixed-placement/*/ | head -1); tail -n +2 "$d"seed-0001/tasks.csv | cut -d, -f4,6,14 | sort | uniq -c
```

```text
     54 device,ok,120.000000
```

All 54 tasks of the 5 s ran on the UEs, each in the 120 ms of the profile
(`exec_ms`). `summary.csv` gives a mean latency of 139.9 ms, since a task
that arrives while another runs waits for it, and 32.4 J at the UEs: 5.0 W
for 120 ms, 54 times.

A host's profile is chosen the same way, for example
`--set edge.hosts.mec=my-server`; a host needs `type: device` too, since
it runs tasks like one.

## 5. Give it an LLM profile

An agent that asks an LLM can take its decision time from the hardware it
runs on: Δ of each decision follows from the tokens of its calls
([time model](../explanation/time-model.md#the-time-of-an-llm-decision)).
An LLM profile ties a model to a device profile. For Qwen3-1.7B on your
board:

```bash
cat > configs/profiles/qwen3-1-7b-my-board.yaml <<'EOF'
schema_version: 1
name: qwen3-1-7b-my-board
type: llm
mode: measured
description: Qwen3-1.7B on my board, before measuring it; every value is a hypothesis.
model: {file: models/Qwen3-1.7B-Q4_K_M.gguf}
device: my-board
power_w:
  value: 5.0
  source: {hypothesis: "the board under load, as for a task"}
t0_ms:
  value: 5
  source: {hypothesis: "a guess"}
prefill_tokens_per_s:
  value: 40
  source: {hypothesis: "a guess, a fifth of the author's desktop"}
decode_tokens_per_s:
  value: 5
  source: {hypothesis: "a guess, a fifth of the author's desktop"}
EOF
```

```bash
ds validate configs/profiles/qwen3-1-7b-my-board.yaml
```

```text
configs/profiles/qwen3-1-7b-my-board.yaml: ok (measured LLM profile of models/Qwen3-1.7B-Q4_K_M.gguf on my-board: t_0 5 ms, prefill 40 tokens/s, decode 5 tokens/s; a call of 400 tokens in and 50 out takes 20 s at 3 W above idle, fingerprint e6b598a56886)
  DOIs not checked: there is no docs/references.bib above this file
```

A call about the size of an rApp's takes 20 s on these guesses: 10 s for
the 400 tokens in and 10 s for the 50 out, plus t_0, at 3 W above the
board's idle power. `model.file` must be an entry of `data/registry.toml`, and `device` a device
profile of `configs/profiles/`. Your board is a measured device, whose power
is given per task class, so the profile gives the board's power during an
inference, `power_w`; on a theoretical device the power model gives it. The
fields of both modes, measured and theoretical (a roofline), are in the
[configuration reference](../reference/configuration.md#llm-profile--configsprofilesnameyaml).

To measure the board, run the F3 spike's `measure` and `fit` on it
([studies/f3-spike](../../studies/f3-spike/README.md#running-it)), with a
folder of your own, and copy the fitted values. Committed to the
repository, the study's file can be the source of each value, which
`deltasim validate` then checks against the file:

```yaml
prefill_tokens_per_s:
  value: 224.0
  source:
    study: studies/f3-spike/results/author-machine/fit-128-512.json
    where: /qwen3-1.7b/r_p
```

An experiment uses the profile in an agent entry, with `decision_ms:
profile`, `llm_profile: qwen3-1-7b-my-board` and, for the inference to wait
in your board's queue, `runs_on: device` and `edge.ue_profile: my-board`
([configuration](../reference/configuration.md#agent-timing)).
