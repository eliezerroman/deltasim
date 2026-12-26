# SPDX-License-Identifier: GPL-2.0-or-later
"""The base classes of the agents that ask an LLM (F3): :class:`LlmAgent` and :class:`LlmTaskAgent`.

An LLM agent asks one question per decision, through the run's response
cache (deltasim.llm), and splits the decision in three parts that a
subclass writes:

* :meth:`AsksLlm.question` turns an observation and a *context* into what
  is asked: the prompt's fields, the JSON schema of the answer and the seed.
  The context is what the question depends on besides the observation, such
  as the policy in force (the rApp) or the task (the device agent);
* :meth:`AsksLlm.read` turns a valid answer into the *outcome* of the
  decision, and :meth:`AsksLlm.fallback` gives the outcome of an invalid one
  (ADR-0003, decision 7: no retry);
* :meth:`AsksLlm.actions` turns the outcome into actions.

:meth:`AsksLlm.problem` checks the parsed answer again, after the schema:
whatever it refuses makes the answer invalid, with its reason in
``decisions.csv``. The shadows (deltasim.shadows) ask the same question
again, with the true observation or with another model, through
:meth:`AsksLlm.question` and :meth:`AsksLlm.ask`, and compare the outcomes
with :meth:`AsksLlm.distance`; they never change the agent's state.

Params of every LLM agent: ``model``, a name of the experiment's
``llm.models``, and ``prompt``, a file of ``configs/prompts/``, whose fields
are the agent's :meth:`AsksLlm.prompt_fields` (docs/reference/prompts.md).
Every request turns the model's thinking off, as the spike measured
(ADR-0003). Its seed comes from the seed the episode gave the agent, its
name and the decision: the step for :class:`LlmAgent`, the task for
:class:`LlmTaskAgent`. A busy agent that skips a step therefore leaves the
seeds of the other steps as they were, and a run with ``decision_ms: 0``
and one with ``profile`` ask the same thing at a step both decide on the same
observation.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from deltasim.agents.base import Agent, TaskAgent
from deltasim.config.base import SLUG_PATTERN
from deltasim.config.prompt import ResolvedPrompt, messages
from deltasim.degradations.base import derive_seed
from deltasim.types import Action, Observation, PlaceTask, TaskView

if TYPE_CHECKING:
    from deltasim.llm import AgentLlm, LlmAnswer

__all__ = ["NO_THINKING", "Asked", "AsksLlm", "LlmAgent", "LlmTaskAgent", "Question"]

NO_THINKING: dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": False}}
"""Sent with every request: the Qwen3 chat template without the thinking block."""

SEED_BITS = 31
"""A request's seed fits in 31 bits."""

LLM_PARAMS = ("model", "prompt")


@dataclass(frozen=True)
class Question:
    """What an LLM agent asks for one decision.

    Attributes:
        key: which decision, ``k-<step>`` or ``task-<id>``; with the agent's
            episode seed and name it gives ``seed``.
        fields: the prompt's fields, filled in.
        schema: the JSON schema of the answer.
        seed: the sampler's seed.
        context: what the question depends on besides the observation (the
            policy in force, the task); a shadow asks again with it.
        order: the IMSIs of the question's table, in its order, when the
            answer is a list with one value per UE.
    """

    key: str
    fields: Mapping[str, str]
    schema: Mapping[str, Any]
    seed: int
    context: Any
    order: tuple[int, ...] = ()


@dataclass(frozen=True)
class Asked:
    """A question, its answer and the decision's outcome after the fallback."""

    question: Question
    answer: LlmAnswer
    outcome: Any
    """JSON-compatible: what the decision chose, for every UE or for the task."""
    at: tuple[int, float, int | None] = (0, 0.0, None)
    """(step, t_ms, task_id) of the call in llm_calls.jsonl: a shadow of use model
    asks under the same."""


class AsksLlm(Agent):
    """What :class:`LlmAgent` and :class:`LlmTaskAgent` share: one question per decision.

    Args:
        name: the agent's name.
        params: ``model``, ``prompt`` and the subclass's own.
        prompt: the resolved prompt; the loader reads it from
            ``configs/prompts/<params.prompt>.yaml``. Needed to decide.
    """

    prompt_fields: ClassVar[frozenset[str]] = frozenset()
    """The fields its prompts may use; see :meth:`fields_for`."""

    own_params: ClassVar[tuple[str, ...]] = ()
    """The subclass's params, besides ``model`` and ``prompt``."""

    def __init__(
        self, name: str, params: Mapping[str, Any], prompt: ResolvedPrompt | None = None
    ) -> None:
        super().__init__(name, params)
        self.model = str(self.params.get("model", ""))
        self.prompt = prompt
        self.episode_seed = 0
        self.asked: Asked | None = None
        """The question and answer of the last decision; the runner takes it for the shadows."""

    # -- configuration ----------------------------------------------------------------

    @classmethod
    def check_params(cls, params: Mapping[str, Any]) -> list[str]:
        expected = (*LLM_PARAMS, *cls.own_params)
        unknown = sorted(set(params) - set(expected))
        problems = (
            [f"{', '.join(unknown)}: unknown; expected {', '.join(expected)}"] if unknown else []
        )
        model, prompt = params.get("model"), params.get("prompt")
        if not isinstance(model, str) or not model:
            problems.append(f"model: {model!r} must be the name of a model of llm.models")
        if not isinstance(prompt, str) or SLUG_PATTERN.fullmatch(prompt) is None:
            problems.append(
                f"prompt: {prompt!r} must name a file of configs/prompts/, e.g. rapp-split"
            )
        return problems

    @classmethod
    def fields_for(cls, params: Mapping[str, Any]) -> frozenset[str]:
        """The fields a prompt of an agent with these params may use."""
        return cls.prompt_fields

    @classmethod
    def needs_edge(cls, params: Mapping[str, Any]) -> bool:
        """Whether an agent with these params needs the edge (``obs.edge``)."""
        return False

    # -- an episode -------------------------------------------------------------------

    def reset(self, seed: int) -> None:
        self.episode_seed = seed
        self.asked = None

    def seed_for(self, key: str) -> int:
        """The seed of the question of decision ``key`` in this episode."""
        seed: int = derive_seed(self.episode_seed, f"{self.name}/{key}")
        return seed % (1 << SEED_BITS)

    def take_asked(self) -> Asked | None:
        """The last decision's question and answer, once."""
        asked, self.asked = self.asked, None
        return asked

    # -- what a subclass writes -------------------------------------------------------

    @abstractmethod
    def question(self, obs: Observation, context: Any) -> Question | None:
        """What to ask on ``obs`` in ``context``; None when there is nothing to ask."""

    @abstractmethod
    def problem(self, question: Question, data: Any) -> str | None:
        """Why ``data``, the parsed answer, is not a valid answer to ``question``; or None."""

    @abstractmethod
    def read(self, question: Question, data: Any) -> Any:
        """The outcome of a valid answer."""

    @abstractmethod
    def fallback(self, question: Question) -> Any:
        """The outcome of an invalid answer (ADR-0003, decision 7)."""

    @abstractmethod
    def distance(self, a: Any, b: Any) -> float:
        """How far two outcomes of the same question are, from 0 (the same) to 1."""

    # -- asking -----------------------------------------------------------------------

    def ask(
        self, question: Question, model: str | None = None, llm: AgentLlm | None = None
    ) -> Asked:
        """Ask ``question`` (of the agent's model, through its LLM, by default)."""
        if self.prompt is None:
            raise RuntimeError(
                f"agent '{self.name}' has no prompt; the loader gives it the file of "
                "params.prompt (configs/prompts/)"
            )
        prompt = self.prompt
        llm = llm or self.llm
        at = llm.logged_at
        answer = llm.chat(
            model or self.model,
            messages(prompt, question.fields),
            seed=question.seed,
            max_tokens=prompt.max_tokens,
            schema=question.schema,
            sampling=prompt.sampling,
            extra=NO_THINKING,
            check=lambda data: self.problem(question, data),
        )
        outcome = self.fallback(question) if answer.invalid else self.read(question, answer.data)
        return Asked(question, answer, outcome, at)

    def make_question(
        self,
        key: str,
        fields: Mapping[str, str],
        schema: Mapping[str, Any],
        context: Any,
        order: Sequence[int] = (),
    ) -> Question:
        """A question for decision ``key``, with its seed."""
        missing = sorted(self.fields_for(self.params) - set(fields))
        if missing:
            raise ValueError(f"agent '{self.name}' did not fill the fields {', '.join(missing)}")
        return Question(key, dict(fields), schema, self.seed_for(key), context, tuple(order))


class LlmAgent(AsksLlm):
    """An LLM agent that decides on the control grid, every ``period_ms`` (an rApp).

    A subclass writes :meth:`context`, what the question depends on besides
    the observation, plus the methods of :class:`AsksLlm`. The question of
    step k has the key ``k-<k>``; :meth:`context` gets k.
    """

    def context(self, obs: Observation, k: int) -> Any:
        """What the question of step ``k`` depends on besides ``obs``; by default only ``k``."""
        return k

    def decide(self, obs: Observation) -> Sequence[Action]:
        self.asked = None
        question = self.question(obs, self.context(obs, self.llm.step))
        if question is None:
            return []
        self.asked = self.ask(question)
        return list(self.actions(question, self.asked.outcome))

    @abstractmethod
    def actions(self, question: Question, outcome: Any) -> Sequence[Action]:
        """The actions of the outcome; the agent updates its state here."""


class LlmTaskAgent(AsksLlm, TaskAgent):
    """An LLM agent that decides where each task runs, at its arrival.

    The context of a question is the task, its key ``task-<id>``, and the
    outcome is the target: ``device`` when the answer is invalid.
    """

    def decide_task(self, task: TaskView, obs: Observation) -> PlaceTask:
        self.asked = None
        question = self.question(obs, task)
        if question is None:
            raise ValueError(f"agent '{self.name}' has no question for task {task.task_id}")
        self.asked = self.ask(question)
        return PlaceTask(task.task_id, str(self.asked.outcome))
