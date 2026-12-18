# Configuration reference

`deltasim config-schema` prints the JSON Schema of experiment files; point your
editor's YAML extension at it for completion. Every model rejects unknown
fields. Source of truth: `src/deltasim/config/schema.py`, and `src/deltasim/edge/` for
the [edge files](#edge-files).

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
| `agents` | list of `{ref, params, period_ms, decision_ms}` | required | Files `configs/agents/<ref>.yaml`; `params` override theirs. `period_ms` and `decision_ms` say when the agent decides; see [Agent timing](#agent-timing). |
| `degradations` | list of `{ref, params, name, labels}` | `[]` | Files `configs/degradations/<ref>.yaml`; `params` override theirs, `labels` are merged over theirs, `name` replaces the file's name. See [Degradations](#degradations). |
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
| `decision_ms` | number ≥ 0, at most `period_ms` | `0` | Δ, the decision time in simulated ms: every action the agent returns takes effect that much later. |

```yaml
agents:
  - ref: fixed-split
    period_ms: 200     # decides at 100, 300, 500 ms, ...
    decision_ms: 20    # its actions take effect 20 ms later
```

From the command line: `--set agents.0.decision_ms=20`. `deltasim validate`
prints when each agent decides if either field is set. With the defaults the
config hash is the same as without them.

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

## Scenario · `configs/scenarios/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `program` | ns-3 program name, e.g. `deltasim-scenario-a`. |
| `period_arg` | ns-3 argument that receives `control_period_ms / 1000`. |
| `params.<name>` | `{ns3, type, default, min, max, unit, description}`: what experiments may set. |
| `fixed` | ns-3 arguments DeltaSim always sets (semaphores, control file, file logging). |

Every scenario must declare `sim_time_s` and `ues` (nsoran reads `ues`).

## Agent · `configs/agents/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `kind` | Registered plugin name (`deltasim plugins`; the built-in agents are in the [agents reference](agents.md)) or `module.path:ClassName`. |
| `params` | Passed to the agent's constructor, after the experiment's `params` and `--set` overrides. Checked when the configuration is loaded (the agent's `check_params`), so `deltasim validate` reports bad values. |

## Degradation · `configs/degradations/<name>.yaml`

| Field | Meaning |
| --- | --- |
| `kind` | Registered plugin name (`deltasim plugins`) or `module.path:ClassName`. |
| `params` | Passed to the degradation, after the experiment's `params` and `--set` overrides; checked when the configuration is loaded (`check_params`). |
| `labels` | Free-form tags (text or numbers), merged with the experiment's and copied to `manifest.json`, to group results in the analysis, e.g. `{cause: sensor-error, level: 2}`. DeltaSim does not interpret them. |

## Edge files

Profiles and task classes of the edge model (F2). `deltasim validate <file>`
checks one, by its folder: `configs/profiles/` or `configs/task-classes/`. It
also checks, inside the repository, that every DOI is in
`docs/references.bib`, and that every task class a measured profile names has
its file. It prints a fingerprint of the file's content: the same for any key
order or number spelling. A power above the ceiling is a warning, not an
error. The models behind each field, and the library of profiles, are in the
[edge models reference](edge-models.md). Experiments use them from the next
step of F2 (the `edge:` section, with `--set` on profiles).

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

### Radio profile · `configs/profiles/<name>.yaml`

`type: radio`, and every field a number ≥ 0:

| Field | Meaning |
| --- | --- |
| `alpha_up_mw_per_mbps`, `alpha_down_mw_per_mbps` | α_u, α_d: power per Mbit/s of upload and download. |
| `beta_up_mw`, `beta_down_mw` | β while only uploads, or only downloads, are active; with both, the larger. |
| `promotion_power_mw`, `promotion_ms` | Promotion before a burst that starts from idle. |
| `tail_power_mw`, `tail_ms` | Tail after each burst, cut short by the next transfer. |
