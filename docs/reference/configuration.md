# Configuration reference

`deltasim config-schema` prints the JSON Schema of experiment files; point your
editor's YAML extension at it for completion. Every model rejects unknown
fields. Source of truth: `src/deltasim/config/schema.py`, `src/deltasim/config/llm.py`
for the [LLM section](#llm), and `src/deltasim/edge/` for the
[edge files](#edge-files).

## Experiment · `configs/experiments/<name>.yaml`

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `schema_version` | `1` | required | Config format version. |
| `name` | slug | required | Names the folder under `output.root`. |
| `description` | text | `""` | Free text, copied to the manifest. |
| `backend` | `ns3` \| `replay` | `ns3` | `ns3` runs the simulation; `replay` delivers a recorded run again, without ns-3 (open loop, see below). |
| `replay.run` | path | required with `replay` | Run directory written by `deltasim run` with the ns3 backend, relative to the working directory, e.g. `data/recordings/scenario-a-noop`. Only with `backend: replay`. |
| `scenario.ref` | slug | required | File `configs/scenarios/<ref>.yaml`. |
| `scenario.params` | mapping | `{}` | Overrides of the scenario's parameters, checked against its limits. |
| `episode.control_period_ms` | int, 1–10000 | `100` | T. Passed to ns-3 as the E2 period. |
| `agents` | list of `{ref, params, period_ms, decision_ms, llm_profile, runs_on}` | required | Files `configs/agents/<ref>.yaml`; `params` override theirs. The other fields say when the agent decides, how long it takes and where it runs; see [Agent timing](#agent-timing). |
| `degradations` | list of `{ref, params, name, labels}` | `[]` | Files `configs/degradations/<ref>.yaml`; `params` override theirs, `labels` are merged over theirs, `name` replaces the file's name. See [Degradations](#degradations). |
| `edge` | mapping | none | Tasks at the UEs and the hosts they can run on (F2); see [Edge](#edge). Without it the edge is off. Only with `backend: ns3`. |
| `llm` | mapping | none | The LLM models agents ask and the file of their answers (F3); see [LLM](#llm). |
| `seeds` | list of unique ints ≥ 1 | required | One episode per seed; ns-3 gets `--RngRun=<seed>`. |
| `output.root` | path | `runs` | Where run folders are created. |

Override any field from the command line: `--set scenario.params.ues=3`,
`--set 'seeds=[1,2,3]'`. Values are parsed as YAML. Quote values with brackets
or braces: zsh refuses an unquoted `[1,2,3]`, and bash may expand it as a file
pattern. A number picks an item of a list, counting from 0:
`--set agents.0.params.lte_fraction=0.7` changes the first agent's parameter.

### Replay

`backend: replay` delivers the KPM files of the run in `replay.run` again,
step by step, as ns-3 delivered them; seed s is replayed from
`replay.run/seed-<s>`. Any ns-3 experiment can be replayed from the command
line: `--set backend=replay --set replay.run=<run directory>`. The
experiment must describe the recorded network, or `deltasim validate` says
what differs:

- the same scenario, scenario parameters and `episode.control_period_ms`;
- `sim_time_s` at most the recording's;
- only seeds the recording ran;
- a recording made by ns-3, not by another replay.

The replay is open loop: agents' actions are logged but cannot change a
recorded network. It is for developing and testing agents, not for comparing
them ([tutorial 02](../tutorials/02-agent-without-ns3.md)).

### Agent timing

Each agent entry can say how often the agent decides and how long it takes
([time model](../explanation/time-model.md)):

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `period_ms` | int, a multiple of `episode.control_period_ms` | the control period | The agent decides on the first observation and then every `period_ms`. |
| `decision_ms` | number ≥ 0, or `profile` | `profile` for an [LLM agent](agents.md#llm-agents), `0` otherwise | Δ, the decision time in simulated ms: every action the agent returns takes effect that much later. With `profile`, Δ of each decision is the time of its LLM calls on `llm_profile`, plus the wait in its node's queue. Δ may be longer than `period_ms`: the agent is busy while it decides, and skips the steps that come meanwhile ([a busy agent](../explanation/time-model.md#a-busy-agent)). |
| `llm_profile` | name of a file `configs/profiles/<name>.yaml` of `type: llm` | none | With `decision_ms: profile` only, and then required. Its model must be the file of an entry of `llm.models`; for an LLM agent, the file of the model it asks (`params.model`). |
| `runs_on` | `device` or a host of `edge.hosts` | none | With `decision_ms: profile` only: the node whose queue the agent's inferences join. Its device profile must be the LLM profile's device. `device` needs an agent that decides per task, and runs an instance of it on each UE. Without `runs_on`, the inference waits for no node. |
| `shadows` | list of `{use, model}` | none | LLM agents only: questions asked again, never acted on ([shadows](agents.md#shadows)). `use: observation` asks the agent's model on the true observation when the decision takes effect (no `model`); `use: model` asks `model`, another name of `llm.models`, the agent's own question. At most one of each use. |

```yaml
agents:
  - ref: fixed-split
    period_ms: 200     # decides at 100, 300, 500 ms, ...
    decision_ms: 20    # its actions take effect 20 ms later
```

From the command line: `--set agents.0.decision_ms=20`. `deltasim validate`
prints when each agent decides if either field is set. With the defaults the
config hash is the same as without them.

An LLM agent takes the time of its calls by default, so it needs an
`llm_profile`; without one the experiment is refused, with the way to the
ideal agent, `decision_ms: 0`, which decides in no time. `deltasim validate`
prints its prompt (name and SHA-256) and its shadows.

For an agent that decides per task ([agents](agents.md#deciding-per-task)),
`decision_ms` is the time to decide one task: each task waits that long on
its UE, plus the delays, before it leaves. The agent decides one task at a
time, so a task that reaches it while it decides another also waits for it
(`agent_wait_ms`). At most one such agent per experiment, and only with an
`edge` section.

An agent that decides per step on a host (`runs_on`, not `device`) must see
its observations within its period: `deltasim validate` refuses an
`obs-delay` of `period_ms` or more, because the agent's next step would come
before its decision had entered the host's queue, and whether it is busy then
is not modelled. A custom degradation that delays the observations that long
stops the episode with the same reason.

An agent that takes its decision time from an LLM profile of the author's
machine, on no node (with `runs_on: mec`, `edge.hosts.mec` would have to be
the profile's device, `ryzen-5-5500`), with its two shadows:

```yaml
agents:
  - ref: llm-rapp-split
    period_ms: 5000
    decision_ms: profile             # the default of an LLM agent
    llm_profile: qwen3-1-7b-ryzen-5-5500
    shadows:
      - {use: observation}
      - {use: model, model: qwen3-8b}
llm:
  models:
    - {name: qwen3-1.7b, file: models/Qwen3-1.7B-Q4_K_M.gguf, url: "http://llm-agent:8080"}
    - {name: qwen3-8b, file: models/Qwen3-8B-Q4_K_M.gguf, url: "http://llm-shadow:8080"}
  cache: data/cache/llm/my-experiment.jsonl
```

`deltasim validate` checks the profile, its device and its model, and prints
how long a call of 400 tokens in and 50 out takes on it. How Δ follows from
the tokens, and what `runs_on` changes, is in the
[time model](../explanation/time-model.md#the-time-of-an-llm-decision).

### Degradations

Each entry changes what the agents receive or what happens to their actions;
the [degradations reference](degradations.md) lists the built-in ones. They act
in a fixed order, measure, then encode, then transport, then action, whatever
their order in the file; `deltasim validate` prints it. Names must be unique within an
experiment, because each degradation's random draws are seeded by the episode
seed and its name: to use one file twice, give the second entry a `name`.

```yaml
degradations:
  - ref: obs-noise                       # configs/degradations/obs-noise.yaml
    params: {field: nr.sinr_db, sigma: 2.0}
  - ref: obs-noise
    name: delay-noise                    # the same file, a second time
    params: {field: pdcp.delay_ms, sigma: 1.0}
  - ref: obs-loss
    params: {probability: 0.2}
    labels: {cause: congested-backhaul}  # free-form, copied to the manifest
  - ref: action-delay
    params: {delay_ms: 30}               # every action takes effect 30 ms later
```

From the command line: `--set degradations.2.params.probability=0.5`, or a
whole list, `--set 'degradations=[{ref: obs-loss}]'`. With at least one
observation degradation, agents get typed reports only: `obs.kpm` and
`ue.raw` are empty, so the true value of a degraded field cannot be read from
the raw rows.

### Edge

The `edge:` section turns the edge on: every UE generates tasks, and an agent
decides where they run, on the UE itself or on a host, with `SetPlacement`
([tutorial 03](../tutorials/03-edge-offloading.md),
[how-to](../how-to/configure-the-edge.md)). The hosts and their links belong to
the scenario ([its `edge` block](#scenario--configsscenariosnameyaml)); the
experiment picks which hosts to build and what device each one is.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `ue_profile` | slug | required | Device profile of every UE: `configs/profiles/<name>.yaml`. |
| `radio.nr`, `radio.lte` | slug | required | Radio profile of each radio of the UE. |
| `hosts` | mapping host → slug | required | Hosts of the scenario to build, each with its device profile. A host the scenario declares but the experiment leaves out is not built. |
| `start_ms` | int ≥ 0 | required | Tasks arrive from here on: at least the scenario's `connect_at_ms`, and before the end of the episode. |
| `initial_target` | `device` or a host of `hosts` | `device` | Where a UE's tasks run until an action places them (`SetPlacement` or `PlaceTask`). Scenario B's rApp variants start at `mec`. |
| `tasks` | list of `{task_class, arrival, ues}` | required | One stream of tasks per entry and UE. |
| `tasks.N.task_class` | slug | required | `configs/task-classes/<name>.yaml`. |
| `tasks.N.arrival` | `{kind: periodic, rate_hz, offset_ms}` or `{kind: poisson, rate_hz}` | required | Arrival process ([edge models](edge-models.md#arrivals)); `offset_ms` defaults to 0. |
| `tasks.N.ues` | `all` or a list of IMSIs | `all` | The UEs that generate these tasks. |

```yaml
edge:
  ue_profile: jetson-nano-tensorrt
  radio: {nr: nr-mmwave-narayanan2021, lte: lte-huang2012}
  hosts: {mec: xeon-e5645, cloud: xeon-e5645}
  start_ms: 1000
  tasks:
    - task_class: mobilenetv2-224
      arrival: {kind: poisson, rate_hz: 2}
      ues: all
```

`deltasim validate` checks, with a message naming the field: that every
profile and task class exists and validates, and is of the right kind (device
or radio); that each host is one of the scenario's; that each profile can run
each task class (a measured profile needs a time for it); that `start_ms` is
between `connect_at_ms` and the end of the episode; that `initial_target` is
`device` or one of `hosts`; that the IMSIs exist; that
no UE has the same task class twice; and that the backend is `ns3` (a replay
has no network to carry tasks). It then prints the hosts, the task streams and
the fingerprint of every file used.

The run keeps a copy of every profile and task class it uses in
`config.resolved.yaml`, so the config hash changes when one of them does, and
editing a file during a run changes nothing. Profiles change only by name:
`--set edge.ue_profile=jetson-nano-cpu`, `--set edge.hosts.mec=xeon-e5430`.
A different value needs a new profile file, with its source.

### LLM

The `llm:` section gives agents LLM servers, through a cache of their answers
([how-to](../how-to/record-llm-answers.md)). Agents reach them as `self.llm`
([agent reference](agents.md#llm-servers)). An [LLM agent](agents.md#llm-agents)
needs it, and asks a model of its `models`.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `models` | list of `{name, file, url}` | required | The models agents may ask, at least one; names are unique. |
| `models.N.name` | text: letters, digits, `.`, `_`, `:`, `/`, `-` | required | What agents ask for. Sent as the request's `model`, so it is part of the cache key. |
| `models.N.file` | entry of `data/registry.toml` | required | The model's file, e.g. `models/Qwen3-1.7B-Q4_K_M.gguf`. Its SHA-256 is copied from the registry. |
| `models.N.url` | `http(s)://host[:port]` | required | The OpenAI-compatible server that runs it, without `/v1`. In the compose network: `http://llm-agent:8080`, `http://llm-shadow:8080`; from the host: `http://127.0.0.1:8081`, `:8082`. |
| `cache` | path | required | JSONL file of the answers, relative to the working directory, e.g. `data/cache/llm/<experiment>.jsonl`. A replay also reads a `.jsonl.gz`. |
| `timeout_s` | number > 0 | `600` | How long the client waits for one answer when recording. |

```yaml
llm:
  models:
    - {name: qwen3-1.7b, file: models/Qwen3-1.7B-Q4_K_M.gguf, url: "http://llm-agent:8080"}
    - {name: qwen3-8b, file: models/Qwen3-8B-Q4_K_M.gguf, url: "http://llm-shadow:8080"}
  cache: data/cache/llm/scenario-b.jsonl
```

Whether a run asks the servers is not configuration: `deltasim run
--llm-cache record` asks them for the answers the cache lacks, and `replay`,
the default, only reads the cache and stops an episode at a request it does
not have. The mode goes to the manifest, so a recording and its replay have
the same `config.resolved.yaml` and `config_sha256`. The resolved config holds
each model's `sha256`; changing a model, a URL or the cache path changes the
hash. Outside the container, point the URLs at the host:
`--set llm.models.0.url=http://127.0.0.1:8081`.

`deltasim validate` checks that each file is an entry of the registry (the
registry is found next to `configs/`, in `data/registry.toml`) and prints the
models and the state of the cache. A replay does not need the models
themselves, only the cache.

## Scenario · `configs/scenarios/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `program` | ns-3 program name, e.g. `deltasim-scenario-a`. |
| `period_arg` | ns-3 argument that receives `control_period_ms / 1000`. |
| `params.<name>` | `{ns3, type, default, min, max, unit, description}`: what experiments may set. |
| `fixed` | ns-3 arguments DeltaSim always sets (semaphores, control file, file logging). |
| `edge` | Optional: the hosts experiments with an `edge:` section can use (below). |

Every scenario must declare `sim_time_s` and `ues` (nsoran reads `ues`).

The `edge` block describes the hosts as part of the network
([edge protocol](edge-protocol.md)):

| Field | Default | Meaning |
| --- | --- | --- |
| `connect_at_ms` | `500` | When every UE opens its TCP connection to every host; no task leaves before it. |
| `tcp_min_rto_ms` | `200` | Minimum retransmission timeout of the edge's TCP sockets (Linux's value). |
| `hosts.<name>.rate_mbps` | required | Rate of the link between the core network (PGW) and the host, Mb/s. |
| `hosts.<name>.delay_ms` | required | One-way delay of that link, ms. |

Host names are lowercase, start with a letter and have at most 32 characters
(letters, digits, `_`, `-`). `device` is reserved for tasks that run on their
own UE, and names starting with `ue-` for the UEs' own nodes in
`edge_state.csv`. The hosts of `scenario-a.yaml` are test values without a
source.

## Agent · `configs/agents/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `kind` | Registered plugin name (`deltasim plugins`; the built-in agents are in the [agents reference](agents.md)) or `module.path:ClassName`. |
| `params` | Passed to the agent's constructor, after the experiment's `params` and `--set` overrides. Checked when the configuration is loaded (the agent's `check_params`), so `deltasim validate` reports bad values. |

## Prompt · `configs/prompts/<name>.yaml`

The messages an [LLM agent](agents.md#llm-agents) sends its model, named by
its `params.prompt`: `system` and `user` templates of the agent's fields,
`max_tokens` and `sampling`. Checked when the experiment loads. The format
and the fields of each agent are in the [prompts reference](prompts.md).

## Degradation · `configs/degradations/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `kind` | Registered plugin name (`deltasim plugins`) or `module.path:ClassName`. |
| `params` | Passed to the degradation, after the experiment's `params` and `--set` overrides; checked when the configuration is loaded (`check_params`). |
| `labels` | Free-form tags (text or numbers), merged with the experiment's and copied to `manifest.json`, to group results in the analysis, e.g. `{cause: sensor-error, level: 2}`. DeltaSim does not interpret them. |

## Edge files

Profiles and task classes of the edge model (F2), and LLM profiles (F3).
`deltasim validate <file>` checks one, by its folder: `configs/profiles/` or
`configs/task-classes/`. It also checks, inside the repository, that every
DOI is in `docs/references.bib`, that every study value is the number at its
pointer (within 0.1%), that every task class a measured profile names has
its file, and that an LLM profile's device and model exist. It prints a
fingerprint of the file's content: the same for any key order or number
spelling. A power above the ceiling is a warning, not an
error. The models behind each field, and the library of profiles, are in the
[edge models reference](edge-models.md). Experiments name them in their
[`edge:` section](#edge).

Every number is written `{value, source}`, with the unit in the key name:

```yaml
idle_power_w:
  value: 1.391
  source: {doi: 10.1109/IC2E52221.2021.00016, where: "Table III, idle power with LAN"}
```

| Source | Fields |
| --- | --- |
| Paper | `doi` (as `10.xxxx/...`, without `https://doi.org/`), `where`, optional `note` |
| Specification | `datasheet` (URL or title), `where`, optional `note` |
| Hypothesis | `hypothesis`: why this value |
| Derived | `derived`: the computation |
| Study | `study` (a JSON file of the repository, from its root), `where` (a JSON pointer such as `/qwen3-1.7b/r_p`), optional `note` |

Every file has `schema_version: 1`, `name` (a slug, equal to the file name)
and an optional `description`.

### Task class · `configs/task-classes/<name>.yaml`

| Field | Value | Meaning |
| --- | --- | --- |
| `d_in_bytes` | int > 0 | D_in, bytes sent from the UE to the node. |
| `d_out_bytes` | int > 0 | D_out, bytes of the result. |
| `work` | number > 0, with `unit`: `cycles`, `flop` or `mac` | W, the work of one task. |
| `memory_bytes` | number ≥ 0 | M, memory the task needs. |
| `deadline_ms` | number > 0, optional | t_max, from the task's arrival. |

### Device profile · `configs/profiles/<name>.yaml`

Fields of both modes:

| Field | Value | Meaning |
| --- | --- | --- |
| `type` | `device` | |
| `mode` | `measured` \| `theoretical` | |
| `slots` | int ≥ 1, default 1 | c, tasks that run at once; the rest wait in FIFO order. A modelling choice, so a plain number. |
| `idle_power_w` | number ≥ 0 | P_idle, the whole device idle. |
| `power_ceiling_w` | number > 0, optional | Above it, with every slot busy, `deltasim validate` warns. |
| `battery` | optional: `capacity_wh` (> 0), `initial_soc` and `min_soc` (0 to 1, `min_soc` below `initial_soc`) | A linear battery; the device takes no new task once SoC ≤ `min_soc`. |

Measured mode:

| Field | Value | Meaning |
| --- | --- | --- |
| `task_classes.<name>.exec_time_ms` | number > 0 | t_exec of one task of that class. |
| `task_classes.<name>.energy_j` or `.power_w` | number > 0, one of the two | Energy of the whole device during one task, or its average power then. It must be at least the idle power times t_exec. |

Theoretical mode:

| Field | Value | Meaning |
| --- | --- | --- |
| `cores` | int > 0 | n. `slots` must divide it: each task gets n / c cores. |
| `freq_hz` | number > 0 | f. |
| `ops_per_cycle.flop`, `.mac` | number > 0, optional | k per core, for task classes whose work is in FLOP or MAC. |
| `kappa` or `max_power_w` | number > 0, one of the two | CMOS model: one busy core draws κ·f³ (κ in J·s²/cycle). Linear model: the device draws `max_power_w` with every slot busy (at least `idle_power_w`). |

### LLM profile · `configs/profiles/<name>.yaml`

The time and power of LLM calls of one model on one device
([edge models](edge-models.md#llm-profiles)). Fields of both modes:

| Field | Value | Meaning |
| --- | --- | --- |
| `type` | `llm` | |
| `mode` | `measured` \| `theoretical` | |
| `model.file` | entry of `data/registry.toml` | The model's file, e.g. `models/Qwen3-1.7B-Q4_K_M.gguf`. |
| `model.params` | number > 0 | P, the parameters outside the embeddings (the model card's non-embedding count). Required in the theoretical mode. |
| `model.bytes` | int > 0, optional | S, the bytes of the weights; the registry's size of the file by default. |
| `device` | name of a device profile | The device it runs on, for its power and slots. |
| `power_w` | number > 0 | A measured device's average power during an inference, at least its `idle_power_w`. Required on a measured device, refused on a theoretical one, whose power model gives it. |

Measured mode:

| Field | Value | Meaning |
| --- | --- | --- |
| `t0_ms` | number ≥ 0 | t_0, the fixed time of one call. |
| `prefill_tokens_per_s` | number > 0 | r_p. |
| `decode_tokens_per_s` | number > 0 | r_d. |
| `fitted_n_in`, `fitted_n_out` | `[lowest, highest]`, optional | The token ranges r_p and r_d were fitted on. A plain pair, like `slots`. |

Theoretical mode:

| Field | Value | Meaning |
| --- | --- | --- |
| `peak_flops` | number > 0 | F, the device's peak compute, in FLOP/s. |
| `memory_bandwidth_bytes_per_s` | number > 0 | B. |
| `efficiency_flops`, `efficiency_bandwidth` | number in (0, 1] | η_F and η_B, the shares of F and B the inference reaches. |

### Radio profile · `configs/profiles/<name>.yaml`

`type: radio`, and every field a number ≥ 0:

| Field | Meaning |
| --- | --- |
| `alpha_up_mw_per_mbps`, `alpha_down_mw_per_mbps` | α_u, α_d: power per Mbit/s of upload and download. |
| `beta_up_mw`, `beta_down_mw` | β while only uploads, or only downloads, are active; with both, the larger. |
| `promotion_power_mw`, `promotion_ms` | Promotion before a burst that starts from idle. |
| `tail_power_mw`, `tail_ms` | Tail after each burst, cut short by the next transfer. |
