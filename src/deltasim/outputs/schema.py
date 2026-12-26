# SPDX-License-Identifier: GPL-2.0-or-later
"""Data dictionary: the columns of every table DeltaSim writes, and the fields of
its JSON-lines files.

docs/reference/outputs.md is generated from this module
(``deltasim docs outputs``, see deltasim.outputs.reference), and tests check
real files and the page against it, so the documentation cannot drift from
the code. Text here is Markdown, written for that page. Bump
OUTPUT_SCHEMA_VERSION on any incompatible change and record it in
CHANGELOG.md.
"""

from __future__ import annotations

from dataclasses import dataclass

from deltasim.observation import measured_ue_fields, ue_field

OUTPUT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str  # int | float | str | bool
    unit: str
    description: str


@dataclass(frozen=True)
class TableSchema:
    """One CSV file.

    Attributes:
        file: its name.
        level: ``experiment`` (in the run directory) or ``episode`` (in each
            ``seed-NNNN/``).
        title: what one row is, for the page's heading.
        layout: a few words for the directory tree of the page.
        columns: in file order.
        intro: Markdown before the table on the page.
        notes: Markdown after the table.
    """

    file: str
    level: str
    title: str
    layout: str
    columns: tuple[Column, ...]
    intro: str = ""
    notes: str = ""

    @property
    def header(self) -> list[str]:
        return [c.name for c in self.columns]


SUMMARY = TableSchema(
    file="summary.csv",
    level="experiment",
    title="one row per seed",
    layout="one row per seed",
    columns=(
        Column("seed", "int", "", "Seed, passed to ns-3 as RngRun."),
        Column(
            "status",
            "str",
            "",
            "`ok`, or the first line of the error that stopped the episode; the full "
            "message, with the tail of ns-3's stderr, is in `episode.json` (`error`).",
        ),
        Column("steps", "int", "", "Control steps completed."),
        Column("sim_time_s", "float", "s", "Simulated time covered (last KPM timestamp)."),
        Column("wall_time_s", "float", "s", "Wall time of the whole episode."),
        Column("wall_per_sim_s", "float", "", "Wall seconds per simulated second."),
        Column(
            "kpm_sha256",
            "str",
            "",
            "SHA-256 over the per-file KPM digests: equal hashes, equal network. For a "
            "replay, the recording's.",
        ),
        Column(
            "dl_throughput_mbps",
            "float",
            "Mb/s",
            "Downlink bits received by all UEs, divided by the episode length (periods × T).",
        ),
        Column(
            "dl_delay_ms",
            "float",
            "ms",
            "One-way application delay, server to UE, averaged over every packet received.",
        ),
        Column("dl_delivery", "float", "", "Downlink packets received / sent, all UEs (0–1)."),
        Column("tasks", "int", "", "Tasks that arrived during the episode (`tasks.csv`)."),
        Column("tasks_ok", "int", "", "Of those, tasks whose result came before the end."),
        Column("latency_mean_ms", "float", "ms", "Mean latency of the `ok` tasks."),
        Column(
            "deadline_met_share",
            "float",
            "",
            "Share of the tasks with a known `deadline_met` that met it (0–1).",
        ),
        Column(
            "ue_energy_j",
            "float",
            "J",
            "Energy the UEs spent on tasks: the sum of `ue_total_j` in `tasks.csv`.",
        ),
        Column(
            "decisions",
            "int",
            "",
            "Decisions of every agent (`decisions.csv`, without the skipped steps).",
        ),
        Column(
            "decision_mean_ms",
            "float",
            "ms",
            "Mean Δ of the decisions that started (`decision_ms` of `decisions.csv`).",
        ),
        Column(
            "skipped_steps",
            "int",
            "",
            "Steps skipped by a busy agent (status `busy` in `decisions.csv`).",
        ),
        Column(
            "invalid_answers",
            "int",
            "",
            "Decisions with an invalid answer (status `invalid` in `decisions.csv`).",
        ),
        Column(
            "agreement_observation",
            "float",
            "",
            "Share of the decisions whose shadow of use `observation` agrees with the agent "
            "(`shadows.csv`), 0–1; empty without one.",
        ),
        Column(
            "agreement_model",
            "float",
            "",
            "The same for the shadow of use `model`.",
        ),
        Column(
            "llm_cache_hits",
            "int",
            "",
            "LLM calls answered from the cache; empty without an `llm` section.",
        ),
        Column(
            "llm_cache_misses",
            "int",
            "",
            "LLM calls asked of a server (`--llm-cache record`); empty without an `llm` section.",
        ),
    ),
    notes=(
        "The three `dl_` columns are the outcome of the episode, measured at the UEs\n"
        "(see `outcome.csv`); they are what agents are compared by. They are empty when\n"
        "the scenario has no `OutcomeRecorder`, and for a replay, where they would\n"
        "describe the recorded network, not the agents. The five columns from `tasks`\n"
        "to `ue_energy_j` summarise `tasks.csv` and are empty with the edge off; the\n"
        "next four summarise `decisions.csv`, and the two `agreement_` columns\n"
        "`shadows.csv`."
    ),
)

EDGE_SUMMARY_COLUMNS = ("tasks", "tasks_ok", "latency_mean_ms", "deadline_met_share", "ue_energy_j")
"""The columns of summary.csv that EdgeCoSim.finish fills."""

STEPS = TableSchema(
    file="steps.csv",
    level="episode",
    title="one row per control step",
    layout="one row per control step",
    columns=(
        Column("k", "int", "", "Step index, from 1."),
        Column("t_ms", "int", "ms", "Simulated time of the step, k × T."),
        Column(
            "kpm_t_ms",
            "int",
            "ms",
            "Largest KPM timestamp seen; equals `t_ms` when lockstep is healthy.",
        ),
        Column("kpm_rows", "int", "", "KPM rows received at this step."),
        Column("n_actions", "int", "", "Actions sent at this step."),
        Column(
            "wall_backend_s",
            "float",
            "s",
            "Wall time waiting for ns-3 and the edge model, without the decisions per task.",
        ),
        Column(
            "wall_agents_s",
            "float",
            "s",
            "Wall time inside agents, with the decisions per task made during the step.",
        ),
    ),
    notes=(
        "ns-3 stops at `simTime`, so the last period is never delivered: an episode of\n"
        "`sim_time_s / T` periods has `sim_time_s / T − 1` steps."
    ),
)


def _observation_columns() -> tuple[Column, ...]:
    columns = [
        Column("k", "int", "", "Control step."),
        Column("t_ms", "int", "ms", "Simulated time of the step, k × T."),
        Column("imsi", "int", "", "UE."),
        Column(
            "report_t_ms",
            "int",
            "ms",
            "When ns-3 wrote the UE's newest report (`ue.t_ms` of the true observation).",
        ),
        Column(
            "delivered.report_t_ms",
            "int",
            "ms",
            "When ns-3 wrote the report the agents received: earlier than `report_t_ms` "
            "when newer ones were lost; empty if none has reached them yet.",
        ),
        Column(
            "delivered.age_ms",
            "float",
            "ms",
            "d_obs: how long after `t_ms` the observation reached the agents "
            "(`obs.age_ms`); the same for every UE of a step.",
        ),
    ]
    for name in measured_ue_fields():
        spec = ue_field(name)
        dtype = "int" if spec.integer else "float"
        columns += [
            Column(name, dtype, spec.unit, f"`{name}` in the true observation."),
            Column(f"delivered.{name}", dtype, spec.unit, f"`{name}` as the agents received it."),
        ]
    return tuple(columns)


OBSERVATIONS = TableSchema(
    file="observations.csv",
    level="episode",
    title="one row per control step and UE",
    layout="what the agents received, next to the truth",
    columns=_observation_columns(),
    intro=(
        "What the agents received at each step, next to the truth, for every UE seen so\n"
        "far. The true values are the ones the environment built from the KPM files;\n"
        "the delivered ones went through the experiment's\n"
        "[degradations](degradations.md) and are what every agent deciding at that step\n"
        "received (all agents get the same observation). Without degradations the two\n"
        "are equal. Each UE field of the [observation reference](observation.md) read\n"
        "from a KPM column appears twice: `<field>`, the truth, and\n"
        "`delivered.<field>`. Join with `actions.csv` on `k` and `imsi` to see what an\n"
        "agent knew when it decided."
    ),
    notes=(
        "An empty value means not reported, as `None` in the observation; every\n"
        "`delivered.` value of a UE is empty until one of its reports reaches the\n"
        "agents. Derived fields (`pdcp.lte_share`) are not written: compute them from\n"
        "the packet columns. Cell reports are not written either: no degradation\n"
        "changes them. Values are written with full precision, so\n"
        "`delivered.<field> − <field>` is exactly what the degradations added."
    ),
)

OUTCOME = TableSchema(
    file="outcome.csv",
    level="episode",
    title="one row per UE per period",
    layout="what each UE received, per period",
    columns=(
        Column("t_ms", "int", "ms", "End of the period."),
        Column("imsi", "int", "", "UE."),
        Column("rx_packets", "int", "", "Downlink packets received in the period."),
        Column("rx_mbps", "float", "Mb/s", "Downlink throughput received in the period."),
        Column(
            "delay_mean_ms",
            "float",
            "ms",
            "Mean one-way delay of those packets (server application to UE application); "
            "empty if none was received.",
        ),
        Column("delay_max_ms", "float", "ms", "Largest one-way delay; empty if none."),
    ),
    intro=(
        "Measured at the UEs by ns-3's `OutcomeRecorder`, independent of the KPM files\n"
        "(which agents observe, and which ns-O-RAN resets on its reporting schedule).\n"
        "A row stamped `t_ms` covers packets received in `(t_ms − T, t_ms]`. Every UE\n"
        "has a row in every period. Agents never see it; it is what they are judged by."
    ),
)

ACTIONS = TableSchema(
    file="actions.csv",
    level="episode",
    title="one row per action",
    layout="every action sent and what became of it",
    columns=(
        Column("action_id", "int", "", "1, 2, ... in the order actions were sent."),
        Column(
            "k",
            "int",
            "",
            "Control step at which the agent decided it; for `PlaceTask`, the step of the "
            "newest observation the agent had.",
        ),
        Column("agent", "str", "", "Name of the agent."),
        Column("type", "str", "", "Action type: `SetLteSplit`, `SetPlacement` or `PlaceTask`."),
        Column("imsi", "int", "", "UE the action applies to; empty for `PlaceTask`."),
        Column(
            "lte_fraction",
            "float",
            "",
            "`SetLteSplit`: share of the UE's downlink packets sent over LTE.",
        ),
        Column(
            "delay_ms",
            "float",
            "ms",
            "Time from the decision instant to `t_apply_ms`: the sum of the next four "
            "columns and `agent_wait_ms`.",
        ),
        Column("agent_delay_ms", "float", "ms", "Delay the agent put on the action itself."),
        Column(
            "obs_delay_ms",
            "float",
            "ms",
            "d_obs: how late the observation reached the agent (its `age_ms`).",
        ),
        Column(
            "decision_ms",
            "float",
            "ms",
            "Δ: the time of the decision that returned it (`decision_ms` of `decisions.csv`).",
        ),
        Column(
            "action_delay_ms",
            "float",
            "ms",
            "d_action: time added by the action degradations on the way to the network.",
        ),
        Column(
            "t_obs_ms",
            "int",
            "ms",
            "Newest KPM timestamp the agent had seen; empty for the edge's actions.",
        ),
        Column(
            "t_dec_ms",
            "float",
            "ms",
            "Decision instant, k × T + 5 ms; for `PlaceTask`, the task's arrival.",
        ),
        Column("t_apply_ms", "float", "ms", "Instant the action was due, `t_dec_ms + delay_ms`."),
        Column(
            "t_applied_ms",
            "float",
            "ms",
            "Instant ns-3 (or the edge model, for `SetPlacement` and `PlaceTask`) applied it; "
            "empty if it was not. A `PlaceTask` applies when its task leaves the UE.",
        ),
        Column(
            "status",
            "str",
            "",
            "`applied`, `unknown_ue` (no such UE attached), `episode_ended` (due after the "
            "end), `missing`, or `open_loop` (replay: logged, not applied; the ns-3 columns "
            "stay empty).",
        ),
        Column(
            "target",
            "str",
            "",
            "`SetPlacement` and `PlaceTask`: where the tasks run, `device` or a host of "
            "`edge.hosts`.",
        ),
        Column(
            "task_class",
            "str",
            "",
            "`SetPlacement`: the task class it applies to; empty for all of the UE's tasks.",
        ),
        Column(
            "task_id",
            "int",
            "",
            "`PlaceTask`: the task it places (the `task_id` of `tasks.csv`).",
        ),
        Column(
            "decision_id",
            "int",
            "",
            "The decision that returned it (the `decision_id` of `decisions.csv`).",
        ),
        Column(
            "agent_wait_ms",
            "float",
            "ms",
            "`PlaceTask`: how long its task waited for the agent, busy with earlier "
            "decisions (`agent_wait_ms` of `decisions.csv`); 0 for the other actions.",
        ),
    ),
    intro=(
        "Every action an agent sent, joined with what the `ControlBridge` did with it\n"
        "(`applied.csv`) or, for a `SetPlacement` or `PlaceTask`, with what the edge model\n"
        "did with it. An agent that decides per task has one `PlaceTask` row per task.\n"
        "If an action never reached ns-3 or the edge model, its status is `missing` and\n"
        "the episode fails; so it does if an action was scheduled at another time than\n"
        "`t_dec_ms + delay_ms`. The delay columns are explained in the\n"
        "[time model](../explanation/time-model.md)."
    ),
)


def _ms_col(name: str, description: str) -> Column:
    return Column(name, "float", "ms", description)


def _j_col(name: str, description: str) -> Column:
    return Column(name, "float", "J", description)


TASKS = TableSchema(
    file="tasks.csv",
    level="episode",
    title="one row per task",
    layout="every task, its latency and energy (edge on)",
    columns=(
        Column("task_id", "int", "", "0, 1, ... in the order tasks arrived."),
        Column("imsi", "int", "", "UE where the task arrived."),
        Column("task_class", "str", "", "Its class (`edge.tasks`)."),
        Column(
            "target",
            "str",
            "",
            "Where it ran: `device` (the UE itself) or a host of `edge.hosts`.",
        ),
        Column(
            "action_id",
            "int",
            "",
            "The `SetPlacement` or `PlaceTask` (in `actions.csv`) that chose the target; "
            "empty if no action applied yet, so it ran on the device.",
        ),
        Column(
            "status",
            "str",
            "",
            "`ok`, `unfinished` (no result before the end of the episode) or `refused` "
            "(the UE's battery was at its minimum).",
        ),
        _ms_col("arrival_ms", "When the task arrived at the UE."),
        _ms_col("upload_end_ms", "Remote: when its last byte reached the host."),
        _ms_col("start_ms", "When it started running on its node."),
        _ms_col("end_ms", "When it finished running; the result leaves then."),
        _ms_col("result_ms", "Remote: when the last byte of the result reached the UE."),
        _ms_col("upload_ms", "Remote: `upload_end_ms − leave_ms`."),
        _ms_col(
            "queue_ms",
            "Time waiting for a free slot of the node: `start_ms −` the arrival at the node "
            "(`leave_ms` on the device, `upload_end_ms` on a host).",
        ),
        _ms_col("exec_ms", "`end_ms − start_ms`."),
        _ms_col("download_ms", "Remote: `result_ms − end_ms`."),
        _ms_col(
            "latency_ms",
            "From arrival to result (`ok` only): `agent_wait_ms` and `decision_ms` plus the "
            "four parts before it.",
        ),
        _ms_col("deadline_ms", "The class's deadline, from arrival; empty without one."),
        Column(
            "deadline_met",
            "bool",
            "",
            "`true` if the result came by the deadline. `false` also for a refused task and "
            "for an unfinished one whose deadline passed before the end; empty otherwise.",
        ),
        Column("d_in_bytes", "int", "B", "Bytes of the task (without its 16-byte header)."),
        Column("d_out_bytes", "int", "B", "Bytes of the result (without its 12-byte header)."),
        Column(
            "up_nr_tb_bytes",
            "int",
            "B",
            "Transport-block bytes the UE sent on NR during the upload "
            "(`edge_transfers.csv`; they include the UE's other traffic).",
        ),
        Column("up_lte_tb_bytes", "int", "B", "The same on LTE."),
        Column(
            "down_nr_tb_bytes",
            "int",
            "B",
            "Transport-block bytes the UE received on NR during the download.",
        ),
        Column("down_lte_tb_bytes", "int", "B", "The same on LTE."),
        _j_col(
            "ue_compute_j",
            "Device: energy of running the task on the UE, its power plus its share of the "
            "idle power, times its execution time.",
        ),
        _j_col(
            "ue_radio_transfer_j",
            "Remote: energy of the UE's radios while transferring the task and its result.",
        ),
        _j_col(
            "ue_radio_promotion_j",
            "Remote: promotion energy charged to the task (it opened a burst from idle).",
        ),
        _j_col(
            "ue_radio_tail_j",
            "Remote: tail energy charged to the task (it was the last of its burst).",
        ),
        _j_col(
            "ue_wait_j",
            "Remote: the UE's idle power while it waits for the result, between the upload "
            "and the download (not while the task waits for its decision).",
        ),
        _j_col("ue_total_j", "Sum of the five UE columns before it."),
        _j_col(
            "host_incremental_j",
            "Remote: energy the task added to its host above the host's idle power.",
        ),
        _ms_col(
            "leave_ms",
            "When the task left the UE's wait for a decision: it was sent (remote) or "
            "queued on the UE (device). The arrival, unless an agent decides per task; "
            "then the arrival plus the decision's delay.",
        ),
        _ms_col(
            "decision_ms",
            "`leave_ms − arrival_ms − agent_wait_ms`: the wait for the decision per task "
            "(d_obs + Δ + d_action, plus the agent's own delay); 0 without such an agent.",
        ),
        _ms_col(
            "agent_wait_ms",
            "How long the task waited for the agent that decides per task, busy with earlier "
            "decisions: from arrival + d_obs to when the agent took it. 0 without such an "
            "agent; empty if the agent never took it (status `unfinished`).",
        ),
    ),
    intro=(
        "Written with the edge on (an `edge:` section in the experiment). Every task\n"
        "drawn for the episode that arrived, where it ran, when each phase ended and\n"
        "what it cost. Instants after the end of the episode are left empty, and an\n"
        "unfinished task's energy covers what happened before the end. The models are\n"
        "in [edge models](edge-models.md)."
    ),
)

EDGE_STATE = TableSchema(
    file="edge_state.csv",
    level="episode",
    title="one row per node per control step",
    layout="every node of the edge model at every decision instant (edge on)",
    columns=(
        Column("k", "int", "", "Control step (the k of `steps.csv`)."),
        _ms_col("t_ms", "Decision instant, k × T + 5 ms."),
        Column("node_kind", "str", "", "`ue` (a UE's own node) or `host`."),
        Column("node", "str", "", "`ue-<imsi>` or the host's name."),
        Column("slots", "int", "", "Tasks the node runs at once (c)."),
        Column(
            "busy_slots",
            "int",
            "",
            "Slots running a task, or an agent's inference, at this instant.",
        ),
        Column(
            "queued",
            "int",
            "",
            "Tasks and inferences waiting for a slot at this instant.",
        ),
        Column(
            "utilization",
            "float",
            "",
            "Mean share of busy slots since the previous row (busy time / (c·Δt)), "
            "inferences included.",
        ),
        Column(
            "in_system_mean",
            "float",
            "",
            "Mean number of tasks and inferences on the node, running or waiting, since the "
            "previous row.",
        ),
        _j_col(
            "energy_j",
            "Energy of the node since time 0: idle power plus every task's and inference's.",
        ),
        Column(
            "soc",
            "float",
            "",
            "State of charge of a UE's battery (idle and compute energy, not the radio's); "
            "empty without a battery.",
        ),
        Column("available", "bool", "", "`false` once the battery is at its minimum."),
        Column(
            "inference_utilization",
            "float",
            "",
            "The part of `utilization` that is the inference of an agent that runs on the "
            "node (`runs_on`); 0 without one.",
        ),
        _j_col(
            "inference_energy_j",
            "Energy above idle of the inferences on the node since time 0 (part of `energy_j`).",
        ),
    ),
    intro=(
        "Written with the edge on. The state of every node of the edge model (the UEs\n"
        "that generate tasks, and the hosts) sampled at every decision instant. The\n"
        "two means cover the period since the previous row, so over an episode\n"
        "`in_system_mean` and `tasks.csv` agree by Little's law when no agent runs on\n"
        "the node. An agent that runs on a node (`runs_on`) queues the inference of\n"
        "each decision there, in the same queue as the tasks (`decisions.csv`)."
    ),
)

DECISIONS = TableSchema(
    file="decisions.csv",
    level="episode",
    title="one row per decision",
    layout="every decision of every agent and its Δ",
    columns=(
        Column(
            "decision_id",
            "int",
            "",
            "1, 2, ... in the order the decisions were made; `decision_id` in `actions.csv`.",
        ),
        Column("agent", "str", "", "Name of the agent."),
        Column(
            "k",
            "int",
            "",
            "Control step of the decision, or, per task, of the newest observation the agent had.",
        ),
        Column("task_id", "int", "", "The task decided (`tasks.csv`); empty at a step."),
        Column(
            "imsi",
            "int",
            "",
            "The task's UE; with `runs_on: device`, the instance that decided. Empty at a step.",
        ),
        Column(
            "node",
            "str",
            "",
            "Node the agent runs on (`runs_on`): a host, or `ue-<imsi>`; empty for none.",
        ),
        _ms_col("t_dec_ms", "Decision instant: k × T + 5 ms, or the task's arrival."),
        _ms_col("t_obs_ms", "Instant of the observation the agent decided on (`obs.t_ms`)."),
        _ms_col(
            "t_enter_ms",
            "When the observation reached the agent, t_dec + d_obs.",
        ),
        _ms_col(
            "agent_wait_ms",
            "Per task: how long the task waited for the agent, busy with earlier decisions; "
            "the agent took it at t_take = t_enter + agent_wait, and its inference entered the "
            "node's queue then. 0 at a step; empty for a skipped step.",
        ),
        _ms_col(
            "start_ms",
            "When the decision started: its inference took a slot; t_take without a node.",
        ),
        _ms_col(
            "end_ms",
            "When the decision ended, t_take + Δ; empty if it never started (status "
            "`episode_ended` or `busy`).",
        ),
        _ms_col(
            "queue_ms",
            "t_queue: wait for a slot of the node from t_take; 0 without a node, empty with a "
            "fixed `decision_ms`.",
        ),
        _ms_col("t0_ms", "calls × t_0 of the LLM profile (0 in the theoretical mode)."),
        _ms_col("prefill_ms", "Time of the input tokens: Σn_in / r_p, or 2·P·Σn_in / (η_F·F)."),
        _ms_col("decode_ms", "Time of the output tokens: Σn_out / r_d, or Σn_out·S / (η_B·B)."),
        _ms_col(
            "decision_ms",
            "Δ: the fixed `decision_ms`, or queue + t0 + prefill + decode, each part rounded "
            "to the nanosecond. `decision_ms` of each of its actions in `actions.csv`.",
        ),
        Column("calls", "int", "", "LLM calls the agent made during the decision."),
        Column("n_in", "int", "tokens", "Σ `usage.prompt_tokens` of its calls."),
        Column("n_out", "int", "tokens", "Σ `usage.completion_tokens` of its calls."),
        Column("cache_hits", "int", "", "Calls answered from the cache."),
        Column("cache_misses", "int", "", "Calls asked of a server (`--llm-cache record`)."),
        _j_col(
            "energy_j",
            "Energy of the inference above the idle power of its device: p_i × Δ_inf. In the "
            "node's energy (`edge_state.csv`) when the agent runs on one. Empty with a fixed "
            "`decision_ms`.",
        ),
        _ms_col(
            "obs_age_ms",
            "Age of the observation when the decision ends, end − t_obs: as old as it is when "
            "the decision's actions take effect, unless they carry their own delays (their "
            "`t_apply_ms` is in `actions.csv`).",
        ),
        Column(
            "outside_fit",
            "bool",
            "",
            "A call's tokens are outside the range a measured LLM profile was fitted on "
            "(`fitted_n_in`, `fitted_n_out`): Δ is extrapolated. Empty with a fixed "
            "`decision_ms`.",
        ),
        Column("actions", "int", "", "Actions the decision sent."),
        Column(
            "status",
            "str",
            "",
            "`ok`; `invalid`, an answer was invalid and the agent fell back (ADR-0003, "
            "decision 7), with the reason; `episode_ended`, its observation reached the agent "
            "at or after the end, so nothing was sent; or `busy`, a skipped step: the agent was "
            "still deciding "
            "when the step's observation reached it, so it was not called (ADR-0003, "
            "decision 2).",
        ),
        Column(
            "reason",
            "str",
            "",
            "Why the status is not `ok`: `call 1: length`, `call 1: 5 values for 6 UEs, "
            "not one value per UE`, `busy with decision 3 at step 1 (t=105 ms) until "
            "t=355 ms`, ...",
        ),
        _ms_col("wall_ms", "Wall time the agent took to decide (not simulated time)."),
    ),
    intro=(
        "Every decision of every agent: each call of `decide` at a step and of\n"
        "`decide_task` for a task (a per-task agent's `decide` only when it returns\n"
        "actions or asks the LLM), and each step an agent skipped because it was still\n"
        "deciding (status `busy`). With a fixed `decision_ms`, Δ is that number; with\n"
        "`decision_ms: profile`, Δ is the time of the tokens of the decision's LLM\n"
        "calls on its LLM profile, plus the wait for a slot of the node it runs on\n"
        "(`runs_on`). A task that reaches a busy agent waits for it (`agent_wait_ms`).\n"
        "See the [time model](../explanation/time-model.md)."
    ),
)

SHADOWS = TableSchema(
    file="shadows.csv",
    level="episode",
    title="one row per shadow and decision",
    layout="the LLM agents' questions asked again (shadows)",
    columns=(
        Column("decision_id", "int", "", "The decision followed (`decisions.csv`)."),
        Column("agent", "str", "", "Name of the agent."),
        Column(
            "shadow",
            "str",
            "",
            "Name of the shadow, `<agent>/<use>`: the `agent` of its lines in `llm_calls.jsonl`.",
        ),
        Column(
            "use",
            "str",
            "",
            "`observation`: the agent's model on the newest true observation when the "
            "decision takes effect; `model`: another model on the agent's observation.",
        ),
        Column("model", "str", "", "The model the shadow asked, a name of `llm.models`."),
        Column("k", "int", "", "Control step of the decision, as in `decisions.csv`."),
        Column("task_id", "int", "", "The task decided; empty at a step."),
        _ms_col(
            "t_obs_ms",
            "Instant of the observation the shadow asked on: the agent's (`model`); the "
            "true one of step ⌊(t_apply − 5 ms) / T⌋, or the edge at t_leave for a task "
            "(`observation`). Empty when it did not ask.",
        ),
        Column(
            "status",
            "str",
            "",
            "`ok`; `invalid`, the shadow's answer was invalid, and its outcome is the "
            "fallback; or `episode_ended`, the decision takes effect at or after the end, "
            "and an observation shadow asked nothing.",
        ),
        Column("reason", "str", "", "Why the status is not `ok`."),
        Column(
            "answer",
            "str",
            "",
            "The shadow's outcome after the fallback, as compact JSON: the LTE fraction "
            'or the target of every UE by IMSI (`{"1":0.4,"2":0.5}`), or a task\'s '
            'target (`"mec"`).',
        ),
        Column("agent_answer", "str", "", "The agent's outcome after the fallback, alike."),
        Column(
            "agrees",
            "bool",
            "",
            "Whether the two outcomes are the same (`distance` is 0); empty when the "
            "shadow did not answer.",
        ),
        Column(
            "distance",
            "float",
            "",
            "How far they are, 0–1: the mean absolute difference of the UEs' fractions "
            "(split), the share of UEs with another target (placement), or 0 or 1 (a "
            "task).",
        ),
    ),
    intro=(
        "Written when an LLM agent has shadows (ADR-0003, decision 1;\n"
        "deltasim.shadows). A shadow asks the question of each decision again, with the\n"
        "agent's context and seed, and never acts: it costs no simulated time, so\n"
        "every other file is the same with and without shadows. A decision that asked\n"
        "nothing (a step without UEs, a skipped step) has no row."
    ),
)

TABLES = (
    SUMMARY,
    STEPS,
    OBSERVATIONS,
    OUTCOME,
    ACTIONS,
    DECISIONS,
    SHADOWS,
    TASKS,
    EDGE_STATE,
)
"""Every table, in the order of the reference page."""

LLM_CALLS = TableSchema(
    file="llm_calls.jsonl",
    level="episode",
    title="one line per LLM call",
    layout="one JSON line per LLM call",
    columns=(
        Column(
            "step",
            "int",
            "",
            "Control step of the call, as in `steps.csv`; 0 before the first observation.",
        ),
        Column(
            "t_ms",
            "float",
            "ms",
            "Simulated time of the observation decided on; for a decision per task, the "
            "task's arrival.",
        ),
        Column(
            "task_id",
            "int",
            "",
            "The task an agent that decides per task was placing; null otherwise.",
        ),
        Column("agent", "str", "", "The agent that asked."),
        Column("model", "str", "", "Its name in `llm.models`, sent as the request's `model`."),
        Column(
            "key",
            "str",
            "",
            "Key of the request in the cache: SHA-256 of the key version, the model file's "
            "SHA-256 and the request body.",
        ),
        Column(
            "cache",
            "str",
            "",
            "`hit` (the answer was in the cache) or `miss` (the server was asked; "
            "`--llm-cache record` only). Like the wall times, it differs between a "
            "recording and its replay.",
        ),
        Column("messages", "list", "", "The messages sent, each with its `role` and `content`."),
        Column("content", "str", "", "The text of the answer."),
        Column(
            "invalid",
            "str",
            "",
            "`length` (cut by the token limit), `json` (a schema was asked and the text is "
            "not JSON), the agent's own reason (`target 'x' is not a node (device, mec)`) "
            "or null (ADR-0003, decision 7).",
        ),
        Column("finish_reason", "str", "", "As the server sent it: `stop` or `length`."),
        Column(
            "usage",
            "object",
            "",
            "As the server sent it: `prompt_tokens`, `completion_tokens`, ... "
            "`prompt_tokens` is what Δ will use (F3); `cached_tokens` is 0, since every "
            "request sends `cache_prompt: false`.",
        ),
        Column("server_model", "str", "", "The `model` the server reported."),
        Column(
            "server_timings",
            "object",
            "",
            "llama.cpp's `timings`, when the server sent them: prompt and decode ms, and "
            "`prompt_n`, the prompt tokens it processed (all of them: `cache_n` is 0). "
            "Recorded for reference and never used.",
        ),
        Column(
            "wall_ms",
            "float",
            "ms",
            "Wall time of the call: the server's answer when recording, else the cache "
            "lookup. Differs between runs.",
        ),
    ),
    intro=(
        "Written when the experiment has an `llm` section (deltasim.llm). Every call an\n"
        "agent or a shadow makes, from the cache or from a server. The full request is\n"
        "the cache's entry with the same `key`."
    ),
)
"""Not a CSV: each line is a JSON object with these fields, in this order."""

JSON_LINES = (LLM_CALLS,)
"""Files of JSON lines, after the tables on the reference page."""
