# SPDX-License-Identifier: GPL-2.0-or-later
"""The agent interface.

An agent is the smallest extension point of DeltaSim: one method that maps an
observation to zero or more actions. Where it runs and how long it takes to
decide belong to the experiment (``runs_on``, ``decision_ms``), not to the
class, so the same class can run on a device in one experiment and at the MEC
in another (ADR-0003, decision 4). See
docs/how-to/add-an-agent.md (F1) for a complete minimal example.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from deltasim.plugins import Registry
from deltasim.types import Action, Observation, PlaceTask, TaskView

if TYPE_CHECKING:
    from deltasim.llm import AgentLlm

DecisionMode = Literal["policy", "per_task"]


class Agent(ABC):
    """Base class for every agent.

    Subclasses implement :meth:`decide`. Parameters
    come from the ``params`` mapping of the agent's YAML file. An agent that
    decides where each task runs, one task at a time, derives from
    :class:`TaskAgent` instead.
    """

    decision_mode: ClassVar[DecisionMode] = "policy"

    def __init__(self, name: str, params: Mapping[str, Any]) -> None:
        self.name = name
        self.params = dict(params)

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        """Problems with ``params``, one per string, as ``name: what is wrong``.

        Called when the configuration is loaded, so ``deltasim validate``
        reports them before ns-3 starts. The default accepts anything.
        """
        return []

    def reset(self, seed: int) -> None:  # noqa: B027 - optional hook
        """Called at the start of every episode. Seed any randomness here."""

    def use_llm(self, llm: AgentLlm) -> None:
        """Called before every episode of an experiment with an ``llm`` section.

        The default keeps ``llm`` as :attr:`llm`. Override it to check, for
        example, that the models the agent needs are declared (``llm.models``).
        """
        self._llm = llm

    @property
    def llm(self) -> AgentLlm:
        """The run's LLM servers, through the response cache (deltasim.llm)."""
        llm: AgentLlm | None = getattr(self, "_llm", None)
        if llm is None:
            raise RuntimeError(
                f"agent '{self.name}' asks an LLM, but the experiment has no llm section "
                "(docs/how-to/record-llm-answers.md)"
            )
        return llm

    @abstractmethod
    def decide(self, obs: Observation) -> Sequence[Action]:
        """Return the actions for this step; an empty sequence means "no change"."""


class TaskAgent(Agent):
    """An agent that decides where each task runs when it arrives (the per-task mode).

    The environment calls :meth:`decide_task` for every task, with the
    newest observation the agents received at its arrival, whose ``edge`` is
    the state of the edge at that instant. The agent decides one task at a
    time: a task that reaches it while it decides another waits, in FIFO
    order, and is decided when the agent takes it (ADR-0003, decision 2).
    The task waits on its UE until the decision reaches it: t_leave =
    arrival + d_obs + agent wait + Δ + d_action, as for any action
    (deltasim.timing). With such an agent, every task of the episode goes
    through it, and no agent may send ``SetPlacement``. An experiment has at
    most one.

    :meth:`decide` still runs on the agent's period, for actions on the
    control grid such as ``SetLteSplit``, except while the agent is deciding
    a task; by default it returns nothing. A call that returns nothing and
    asks no LLM is not a decision: it takes no time and has no row in
    ``decisions.csv``.
    """

    decision_mode: ClassVar[DecisionMode] = "per_task"

    def decide(self, obs: Observation) -> Sequence[Action]:
        return []

    @abstractmethod
    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        """Return ``PlaceTask(task.task_id, target)``: where ``task`` runs."""


registry: Registry[Agent] = Registry("agent", Agent)
