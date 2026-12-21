# SPDX-License-Identifier: GPL-2.0-or-later
"""A greedy heuristic per task: run each task where it is expected to finish first.

The rule is Minimum Completion Time (MCT; ``braun2001comparison``): when a task
arrives, estimate its completion time on every target and pick the smallest.
On the UE's own node and on each host the estimate is

    device:  backlog_ue + exec_ue
    host h:  max(upload, backlog_h) + exec_h + download

where backlog and exec come from ``obs.edge`` (exact for a FIFO node at the
instant of the snapshot), and upload and download are ``8·bytes / rate``.
The rates are estimated from the UE's own recent transfers to that host, as
MAUI profiles the network from the transfers it makes (``cuervo2010maui``):
an exponentially weighted moving average (EWMA) of the rate each finished
task showed, ``8·d_in_bytes / upload_ms`` up and ``8·d_out_bytes /
download_ms`` down. Before the UE has seen a transfer to a host, the rate is
``initial_rate_mbps``, a hypothesis.

Limits, on purpose (a baseline, not a method): the estimate ignores the
task's own wait for its decision, the other tasks that will reach a host
before it, and the energy; a host it never tries again keeps its last
estimate. docs/reference/agents.md explains the rule.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from deltasim.agents.base import TaskAgent, registry
from deltasim.config.edge import DEVICE
from deltasim.types import Action, EdgeView, Observation, PlaceTask, TaskView

DEFAULTS: dict[str, float] = {
    "initial_rate_mbps": 50.0,
    "alpha": 0.5,
}

_BITS_PER_MS_PER_MBPS = 1_000.0  # 1 Mbit/s = 1000 bit/ms


@registry.register("greedy-latency")
class GreedyLatency(TaskAgent):
    """Sends each task where its estimated completion time is smallest (MCT).

    Params (all optional; defaults in ``DEFAULTS``):
        initial_rate_mbps: > 0. The rate, up and down, assumed between a UE
            and a host before the UE has seen a transfer to it. A
            hypothesis; a high value makes the agent try the hosts first.
        alpha: weight of the newest transfer in the EWMA of the rates,
            0 < alpha <= 1 (1 keeps only the last transfer).

    Ties go to the device, then to the hosts in name order. A node that is
    not available (its battery is empty) is never chosen.
    """

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        unknown = sorted(set(params) - set(DEFAULTS))
        problems = (
            [f"{', '.join(unknown)}: unknown; expected {', '.join(DEFAULTS)}"] if unknown else []
        )
        merged = {**DEFAULTS, **params}
        rate, alpha = merged["initial_rate_mbps"], merged["alpha"]
        if not _is_number(rate) or not rate > 0:
            problems.append(f"initial_rate_mbps: {rate!r} must be a finite number > 0")
        if not _is_number(alpha) or not 0 < alpha <= 1:
            problems.append(f"alpha: {alpha!r} must be a number in (0, 1]")
        return problems

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        super().__init__(name, params)
        merged = {**DEFAULTS, **self.params}
        self.initial_rate = float(merged["initial_rate_mbps"]) * _BITS_PER_MS_PER_MBPS
        self.alpha = float(merged["alpha"])
        self.reset(0)

    def reset(self, seed: int) -> None:
        self.rates: dict[tuple[int, str, str], float] = {}  # (imsi, host, up|down) -> bit/ms
        self._sizes: dict[int, tuple[int, int]] = {}  # task id -> (d_in, d_out) bytes
        self._learned: set[int] = set()

    def decide(self, obs: Observation) -> Sequence[Action]:
        if obs.edge is not None:
            self._learn(obs.edge)
        return []

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        assert obs.edge is not None, "an agent that decides per task always gets obs.edge"
        self._learn(obs.edge)
        self._sizes[task.task_id] = (task.d_in_bytes, task.d_out_bytes)
        best, best_ms = DEVICE, self.completion_ms(task, obs.edge, DEVICE)
        for host in sorted(obs.edge.hosts):
            estimate = self.completion_ms(task, obs.edge, host)
            if estimate < best_ms:
                best, best_ms = host, estimate
        return PlaceTask(task.task_id, best)

    def completion_ms(self, task: TaskView, edge: EdgeView, target: str) -> float:
        """Estimated time from now until the task's result is on its UE."""
        if target == DEVICE:
            node = edge.ue(task.imsi)
            if not node.available:
                return math.inf
            return node.backlog_ms + node.exec_ms[task.task_class]
        host = edge.nodes[target]
        if not host.available:
            return math.inf
        up = 8 * task.d_in_bytes / self.rate(task.imsi, target, "up")
        down = 8 * task.d_out_bytes / self.rate(task.imsi, target, "down")
        return max(up, host.backlog_ms) + host.exec_ms[task.task_class] + down

    def rate(self, imsi: int, host: str, direction: str) -> float:
        """Estimated rate between the UE and the host, in bit/ms."""
        return self.rates.get((imsi, host, direction), self.initial_rate)

    def _learn(self, edge: EdgeView) -> None:
        """Fold the transfers of the newly finished remote tasks into the rates."""
        for r in edge.finished:
            if r.task_id in self._learned:
                continue  # seen in an earlier snapshot
            self._learned.add(r.task_id)
            sizes = self._sizes.pop(r.task_id, None)
            if sizes is None or r.status != "ok" or r.target == DEVICE:
                continue
            for direction, n_bytes, ms in (
                ("up", sizes[0], r.upload_ms),
                ("down", sizes[1], r.download_ms),
            ):
                if ms is None or ms <= 0:
                    continue
                sample = 8 * n_bytes / ms
                key = (r.imsi, r.target, direction)
                old = self.rates.get(key)
                self.rates[key] = (
                    sample if old is None else self.alpha * sample + (1 - self.alpha) * old
                )


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
