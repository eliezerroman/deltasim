# SPDX-License-Identifier: GPL-2.0-or-later
"""Data dictionary: the columns of every tabular file DeltaSim writes.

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
    ),
    notes=(
        "The three `dl_` columns are the outcome of the episode, measured at the UEs\n"
        "(see `outcome.csv`); they are what agents are compared by. They are empty when\n"
        "the scenario has no `OutcomeRecorder`, and for a replay, where they would\n"
        "describe the recorded network, not the agents."
    ),
)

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
        Column("wall_backend_s", "float", "s", "Wall time waiting for ns-3."),
        Column("wall_agents_s", "float", "s", "Wall time inside agents."),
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
        Column("k", "int", "", "Control step at which the agent decided it."),
        Column("agent", "str", "", "Name of the agent."),
        Column("type", "str", "", "Action type: `SetLteSplit` or `SetPlacement`."),
        Column("imsi", "int", "", "UE the action applies to."),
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
            "Time from the decision instant to `t_apply_ms`: the sum of the next four columns.",
        ),
        Column("agent_delay_ms", "float", "ms", "Delay the agent put on the action itself."),
        Column(
            "obs_delay_ms",
            "float",
            "ms",
            "d_obs: how late the observation reached the agent (its `age_ms`).",
        ),
        Column("decision_ms", "float", "ms", "Δ: the agent's decision time."),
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
            "Newest KPM timestamp the agent had seen; empty for `SetPlacement`.",
        ),
        Column("t_dec_ms", "float", "ms", "Decision instant, k × T + 5 ms."),
        Column("t_apply_ms", "float", "ms", "Instant the action was due, `t_dec_ms + delay_ms`."),
        Column(
            "t_applied_ms",
            "float",
            "ms",
            "Instant ns-3 (or the edge model, for `SetPlacement`) applied it; empty if it was not.",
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
            "`SetPlacement`: where the UE's tasks run, `device` or a host of `edge.hosts`.",
        ),
        Column(
            "task_class",
            "str",
            "",
            "`SetPlacement`: the task class it applies to; empty for all of the UE's tasks.",
        ),
    ),
    intro=(
        "Every action an agent sent, joined with what the `ControlBridge` did with it\n"
        "(`applied.csv`) or, for a `SetPlacement`, with what the edge model did with it.\n"
        "If an action never reached ns-3 or the edge model, its status is `missing` and\n"
        "the episode fails; so it does if an action was scheduled at another time than\n"
        "`t_dec_ms + delay_ms`. The delay columns are explained in the\n"
        "[time model](../explanation/time-model.md)."
    ),
)

TABLES = (SUMMARY, STEPS, OBSERVATIONS, OUTCOME, ACTIONS)
"""Every table, in the order of the reference page."""
