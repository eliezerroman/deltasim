# SPDX-License-Identifier: GPL-2.0-or-later
"""Data dictionary: the columns of every tabular file DeltaSim writes.

docs/reference/outputs.md is generated from this module
(``deltasim docs outputs``, F1) and tests check real files against it, so the
documentation cannot drift from the code. Bump OUTPUT_SCHEMA_VERSION on any
incompatible change and record it in CHANGELOG.md.
"""

from __future__ import annotations

from dataclasses import dataclass

OUTPUT_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str  # int | float | str | bool
    unit: str
    description: str


@dataclass(frozen=True)
class TableSchema:
    file: str
    level: str  # experiment | episode
    description: str
    columns: tuple[Column, ...]

    @property
    def header(self) -> list[str]:
        return [c.name for c in self.columns]


STEPS = TableSchema(
    file="steps.csv",
    level="episode",
    description="One row per control step k of one episode.",
    columns=(
        Column("k", "int", "", "Step index, starting at 1."),
        Column("t_ms", "int", "ms", "Simulated time of the step, k x T."),
        Column("kpm_t_ms", "int", "ms", "Largest KPM timestamp seen at this step."),
        Column("kpm_rows", "int", "", "KPM rows received at this step, all files."),
        Column("n_actions", "int", "", "Actions sent to the backend at this step."),
        Column("wall_backend_s", "float", "s", "Wall time waiting for the backend."),
        Column("wall_agents_s", "float", "s", "Wall time spent in agents' decide()."),
    ),
)

SUMMARY = TableSchema(
    file="summary.csv",
    level="experiment",
    description="One row per seed (episode) of an experiment.",
    columns=(
        Column("seed", "int", "", "Seed, passed to ns-3 as RngRun."),
        Column(
            "status", "str", "", "ok, or the first line of the error (full text: episode.json)."
        ),
        Column("steps", "int", "", "Control steps completed."),
        Column("sim_time_s", "float", "s", "Simulated time covered."),
        Column("wall_time_s", "float", "s", "Wall time of the whole episode."),
        Column("wall_per_sim_s", "float", "", "Wall seconds per simulated second."),
        Column("kpm_sha256", "str", "", "SHA-256 over the per-file KPM digests."),
        Column(
            "dl_throughput_mbps",
            "float",
            "Mb/s",
            "Downlink bits received by all UEs, divided by the episode length.",
        ),
        Column(
            "dl_delay_ms",
            "float",
            "ms",
            "One-way application delay, server to UE, averaged over all packets received.",
        ),
        Column("dl_delivery", "float", "", "Downlink packets received / sent, all UEs (0-1)."),
    ),
)

OUTCOME = TableSchema(
    file="outcome.csv",
    level="episode",
    description=(
        "What each UE received, measured at the UE by ns-3's OutcomeRecorder: one row "
        "per UE per period T. A row stamped t_ms covers packets received in "
        "(t_ms - T, t_ms]. Agents never see it; it is what they are judged by."
    ),
    columns=(
        Column("t_ms", "int", "ms", "End of the period."),
        Column("imsi", "int", "", "UE."),
        Column("rx_packets", "int", "", "Downlink packets received in the period."),
        Column("rx_mbps", "float", "Mb/s", "Downlink throughput received in the period."),
        Column(
            "delay_mean_ms",
            "float",
            "ms",
            "Mean one-way delay of those packets; empty if none was received.",
        ),
        Column("delay_max_ms", "float", "ms", "Largest one-way delay; empty if none."),
    ),
)

ACTIONS = TableSchema(
    file="actions.csv",
    level="episode",
    description=(
        "Every action an agent sent, joined with what ns-3's ControlBridge did with it "
        "(its applied.csv). Times are simulated; t_apply = t_dec + delay_ms, and delay_ms "
        "is the sum of the four columns after it (docs/explanation/time-model.md)."
    ),
    columns=(
        Column("action_id", "int", "", "1, 2, ... in the order actions were sent."),
        Column("k", "int", "", "Control step at which the agent decided it."),
        Column("agent", "str", "", "Name of the agent."),
        Column("type", "str", "", "Action type, e.g. SetLteSplit."),
        Column("imsi", "int", "", "UE the action applies to."),
        Column("lte_fraction", "float", "", "Share of the UE's downlink packets sent over LTE."),
        Column("delay_ms", "float", "ms", "Time from the decision instant to t_apply."),
        Column("agent_delay_ms", "float", "ms", "Delay the agent put on the action itself."),
        Column(
            "obs_delay_ms",
            "float",
            "ms",
            "d_obs: how late the observation reached the agent (its age_ms).",
        ),
        Column("decision_ms", "float", "ms", "Δ: the agent's decision time."),
        Column(
            "action_delay_ms",
            "float",
            "ms",
            "d_action: time added by the action degradations on the way to the network.",
        ),
        Column("t_obs_ms", "int", "ms", "Newest KPM timestamp the agent had seen."),
        Column("t_dec_ms", "float", "ms", "Decision instant, k x T + 5 ms."),
        Column("t_apply_ms", "float", "ms", "Instant the action was due."),
        Column("t_applied_ms", "float", "ms", "Instant ns-3 applied it; empty if it was not."),
        Column(
            "status",
            "str",
            "",
            "applied, unknown_ue (no such UE attached), episode_ended (due after the end), "
            "missing (never reached ns-3: the episode fails), or open_loop (replay backend: "
            "logged, not applied).",
        ),
    ),
)

TABLES = (STEPS, SUMMARY, OUTCOME, ACTIONS)
