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
| `backend` | `ns3` \| `replay` | `ns3` | `replay` arrives in F1. |
| `scenario.ref` | slug | required | File `configs/scenarios/<ref>.yaml`. |
| `scenario.params` | mapping | `{}` | Overrides of the scenario's parameters, checked against its limits. |
| `episode.control_period_ms` | int, 1–10000 | `100` | T. Passed to ns-3 as the E2 period. |
| `agents` | list of `{ref, params}` | required | Files `configs/agents/<ref>.yaml`; `params` override theirs. |
| `degradations` | list | `[]` | Must be empty until F1. |
| `seeds` | list of unique ints ≥ 1 | required | One episode per seed; ns-3 gets `--RngRun=<seed>`. |
| `output.root` | path | `runs` | Where run folders are created. |

Override any field from the command line: `--set scenario.params.ues=3`,
`--set 'seeds=[1,2,3]'`. Values are parsed as YAML. Quote values with brackets
or braces: zsh refuses an unquoted `[1,2,3]`, and bash may expand it as a file
pattern. A number picks an item of a list, counting from 0:
`--set agents.0.params.lte_fraction=0.7` changes the first agent's parameter.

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
| `kind` | Registered plugin name (`deltasim plugins`) or `module.path:ClassName`. |
| `params` | Passed to the agent's constructor, after the experiment's `params` and `--set` overrides. Checked when the configuration is loaded (the agent's `check_params`), so `deltasim validate` reports bad values. |
