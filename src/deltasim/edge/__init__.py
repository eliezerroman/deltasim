# SPDX-License-Identifier: GPL-2.0-or-later
"""The edge model of F2: tasks, hardware profiles, SimPy nodes and radio energy.

Decisions in ``docs/adr/0002-edge-and-offloading.md``; formulas, units and
references in ``docs/reference/edge-models.md``. This package has no ns-3
side: the co-simulation advances :class:`EdgeSim` to the instants where ns-3
pauses.
"""

from deltasim.edge.arrivals import Periodic, Poisson, arrival_instants, draw_tasks
from deltasim.edge.battery import Battery
from deltasim.edge.compute import EdgeModelError, TaskCost, ceiling_warnings, task_cost
from deltasim.edge.loader import (
    check_edge_file,
    load_device_profile,
    load_profile,
    load_radio_profile,
    load_task_class,
)
from deltasim.edge.node import Admission, EdgeNode, EdgeSim, NodeState, TaskRecord
from deltasim.edge.profiles import (
    DeviceProfile,
    MeasuredProfile,
    RadioProfile,
    TheoreticalProfile,
    fingerprint,
)
from deltasim.edge.radio import RadioEnergy, RadioReport, Transfer, radio_energy
from deltasim.edge.sources import Sourced
from deltasim.edge.tasks import Task, TaskClass

__all__ = [
    "Admission",
    "Battery",
    "DeviceProfile",
    "EdgeModelError",
    "EdgeNode",
    "EdgeSim",
    "MeasuredProfile",
    "NodeState",
    "Periodic",
    "Poisson",
    "RadioEnergy",
    "RadioProfile",
    "RadioReport",
    "Sourced",
    "Task",
    "TaskClass",
    "TaskCost",
    "TaskRecord",
    "TheoreticalProfile",
    "Transfer",
    "arrival_instants",
    "ceiling_warnings",
    "check_edge_file",
    "draw_tasks",
    "fingerprint",
    "load_device_profile",
    "load_profile",
    "load_radio_profile",
    "load_task_class",
    "radio_energy",
    "task_cost",
]
