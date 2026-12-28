# Prompts (reference)

A prompt is what an [LLM agent](agents.md#llm-agents) sends its model: a
file `configs/prompts/<name>.yaml`, named by the agent's `params.prompt`.
Source of truth: `src/deltasim/config/prompt.py` and the agents in
`src/deltasim/agents/`. The loader checks every prompt when the experiment
loads, so `deltasim validate` reports a field the agent does not fill.

## The file

```yaml
schema_version: 1
name: rapp-split          # the file's name, without .yaml
description: >-
  What the prompt is for, and where its text comes from.
system: >-
  The system message: the agent's role and what it answers.
user: |-
  Time: {t_ms} ms. ...
  {ue_table}
  Return the LTE fraction of every UE, in the order of the table.
max_tokens: 512           # 1 to 32768; an answer cut by it is invalid (length)
sampling:                 # all optional; the server's defaults otherwise
  temperature: 0.7        # ≥ 0
  top_p: 0.8              # above 0, up to 1
  top_k: 20               # ≥ 0
  min_p: 0.0              # 0 to 1
```

| Field | Meaning |
| --- | --- |
| `system`, `user` | Templates of the two messages. `{name}` is replaced by the agent's field `name`; `{{` and `}}` write a brace. Only the agent's fields may appear, with no format (`{t_ms:.1f}`) or conversion (`{t_ms!r}`): the agent formats each value. |
| `max_tokens` | The answer's token limit. With 6 UEs, the split rApp's answers took 29 to 53 tokens from Qwen3-1.7B and Qwen3-8B in the tests of PR 6. |
| `sampling` | Sent as is in every request. The repository's prompts use the values Qwen suggests for the non-thinking mode, in the Best Practices of the model cards of Qwen3-1.7B and Qwen3-8B. The agents turn thinking off in every request, whatever the prompt. |

The resolved configuration holds each agent's prompt (its text, the
SHA-256 of its file's bytes and its values), and `manifest.json` names it
by name and SHA-256: any edit of the file, a comment included, changes the
run's `config_sha256`. An edit of its messages or values also changes every
request, and so its cache key: the answers must be recorded again.

## Fields of each agent

Numbers are written with a fixed number of decimals; an unknown value is an
empty cell in a table.

### `llm-rapp` with `action: split`

| Field | Holds |
| --- | --- |
| `t_ms` | The observation's instant, in ms. |
| `ue_table` | CSV, one row per UE in IMSI order: `imsi,nr_sinr_db,nr_buffer_bytes,pdcp_mbps,pdcp_delay_ms,lte_packets,nr_packets,lte_fraction`. The radio over the last period ([observation](observation.md)) and the LTE fraction in force: the last one the agent sent, 0.5 before. The LTE SINR is left out: this build of ns-O-RAN never measures it. |

The answer is `{"lte_fraction": [...]}`, one number from 0 to 1 per row, in
the order of the table.

### `llm-rapp` with `action: placement`

| Field | Holds |
| --- | --- |
| `t_ms` | The observation's instant, in ms. |
| `ue_table` | CSV, one row per UE in IMSI order: `imsi,node,nr_sinr_db,pdcp_mbps,target`, with the UE's node (`ue-<imsi>`) and the target in force (`edge.initial_target` before the first). The LTE SINR is left out, as in the split's table. |
| `node_table` | CSV, one row per node of the edge, the UEs first: `node,slots,busy,queued,wait_ms`, then `exec_ms_<class>` for each task class (the execution time of a task of that class on the node), `soc` (the battery's state of charge, empty without one) and `available` (`yes` or `no`). |

The answer is `{"target": [...]}`, one of `device` and the hosts per row.

### `llm-device`

| Field | Holds |
| --- | --- |
| `t_ms` | The task's arrival, in ms. |
| `task_id`, `task_class` | The task. |
| `d_in_bytes`, `d_out_bytes` | The sizes of its input and result. |
| `deadline` | `<ms> ms`, or `none`. |
| `nr_sinr_db`, `pdcp_mbps` | The UE's radio over the last period; `unknown` before its first report. There is no LTE SINR: this build of ns-O-RAN never measures it. |
| `node_table` | CSV, `node,slots,busy,queued,wait_ms,exec_ms`: the UE's own node as `device`, then each host, with the execution time of this task's class. |

The answer is `{"target": ...}`, `device` or a host.

## The repository's prompts

| File | Agent | Text |
| --- | --- | --- |
| `rapp-split.yaml` | `llm-rapp-split` | The F3 spike's (`studies/f3-spike`), where it took 358 to 426 tokens with 6 UEs. Its goal: the highest downlink throughput of every UE with the lowest PDCP delay. |
| `rapp-placement.yaml` | `llm-rapp-placement` | Written for PR 6, after the split's. Its goal: the lowest latency of every task, from its arrival to its result. |
| `device.yaml` | `llm-device` | The F3 spike's, where it took 279 to 285 tokens. Its goal: the same as the placement rApp's. |

Each system message has stated the agent's goal since PR 8 (gate G3), and
none has the LTE SINR: before, the answers looked arbitrary, and a column
that is always empty only costs tokens. The goal is one sentence, so a study
can change it in a copy of the file.

To try another text, copy a file under a new name and point the agent at
it with `--set agents.0.params.prompt=<name>`; `deltasim validate` with the
same `--set` checks its fields. A new prompt has no answers in the cache
yet: record them ([record LLM answers](../how-to/record-llm-answers.md)).
