# Configuration reference

`deltasim config-schema` prints the JSON Schema of experiment files; point your
editor's YAML extension at it for completion. Every model rejects unknown
fields. Source of truth: `src/deltasim/config/schema.py`.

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
