# SPDX-License-Identifier: GPL-2.0-or-later
"""The configuration of the LLM agents (F3, PR 6): prompts, Δ by default, shadows."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from deltasim.config import ConfigError, load_experiment
from deltasim.config.prompt import template_problems
from deltasim.outputs.manifest import build_manifest, canonical_config, config_sha256
from tests.conftest import CONFIGS
from tests.unit.test_edge_config import EDGE
from tests.unit.test_llm_agents import LlmDevice, LlmRapp

PROMPTS = CONFIGS / "prompts"
EXAMPLE = CONFIGS / "experiments" / "f3-llm-rapp-split.yaml"
MODELS = [
    {"name": "qwen3-1.7b", "file": "models/Qwen3-1.7B-Q4_K_M.gguf", "url": "http://a:8080"},
    {"name": "qwen3-8b", "file": "models/Qwen3-8B-Q4_K_M.gguf", "url": "http://b:8080"},
]
RYZEN_1_7B = "qwen3-1-7b-ryzen-5-5500"


def write(folder: Path, agent: dict[str, Any], **extra: Any) -> Path:
    data = {
        "schema_version": 1,
        "name": "llm-config",
        "scenario": {"ref": "scenario-a", "params": {"sim_time_s": 2}},
        "agents": [agent],
        "llm": {"models": MODELS, "cache": str(folder / "c.jsonl")},
        "seeds": [1],
        **extra,
    }
    path = folder / "llm-config.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def problems(path: Path) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load_experiment(path, configs_dir=CONFIGS)
    return info.value.problems


SPLIT = {"ref": "llm-rapp-split", "llm_profile": RYZEN_1_7B}


# -- prompts -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Time {t_ms} ms\n{ue_table}", None),
        ("a literal {{brace}}", None),
        ("{x}", "user: '{x}' is not a field of this agent (t_ms, ue_table)"),
        ("{t_ms:.1f}", "user: '{t_ms}' has a format; write {t_ms} alone, the agent formats"),
        ("{t_ms!r}", "user: '{t_ms}' has a format"),
        ("{}", "user: '{}' names no field; the fields are t_ms, ue_table"),
        ("{0}", "user: '{0}' names no field"),
        ("{ue_table.x}", "user: '{ue_table.x}' is not a field"),
        ("a { brace", "user: expected '}' before end of string; write a literal brace as {{"),
        ("a } brace", "user: Single '}' encountered in format string; write a literal brace"),
    ],
)
def test_a_template_uses_only_the_agents_fields(text: str, problem: str | None) -> None:
    found = template_problems(text, frozenset({"t_ms", "ue_table"}), "user")
    if problem is None:
        assert found == []
    else:
        (only,) = found
        assert only.startswith(problem)


@pytest.mark.parametrize(
    ("prompt", "cls", "params"),
    [
        ("rapp-split", LlmRapp, {"action": "split"}),
        ("rapp-placement", LlmRapp, {"action": "placement"}),
        ("device", LlmDevice, {}),
    ],
)
def test_the_prompts_of_the_repository_fit_their_agents(
    prompt: str, cls: type, params: dict[str, Any]
) -> None:
    data = yaml.safe_load((PROMPTS / f"{prompt}.yaml").read_text())
    fields = cls.fields_for(params)
    used = set()
    for part in ("system", "user"):
        assert template_problems(data[part], fields, part) == []
        used |= {f for f in fields if "{" + f + "}" in data[part]}
    assert used == fields  # every field is shown to the model
    # The sampling Qwen suggests for the non-thinking mode (the model cards).
    assert data["sampling"] == {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}


def test_the_example_resolves_with_its_prompt_and_shadows() -> None:
    resolved = load_experiment(EXAMPLE)
    (agent,) = resolved.agents
    assert (agent.name, agent.period_ms, agent.decision_ms) == ("llm-rapp-split", 2000, "profile")
    assert agent.prompt is not None and agent.prompt.name == "rapp-split"
    assert (
        agent.prompt.sha256
        == hashlib.sha256((PROMPTS / "rapp-split.yaml").read_bytes()).hexdigest()
    )
    assert agent.prompt.max_tokens == 512
    assert [(s.name, s.use, s.model) for s in agent.shadows] == [
        ("llm-rapp-split/observation", "observation", "qwen3-1.7b"),
        ("llm-rapp-split/model", "model", "qwen3-8b"),
    ]
    text = canonical_config(resolved)
    assert "Return the LTE fraction of every UE" in text  # the prompt is in the config


def test_any_edit_of_a_prompt_changes_the_hash_of_the_run(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    for sub in ("agents", "experiments", "profiles", "prompts", "scenarios"):
        (configs / sub).mkdir(parents=True)
        for file in (CONFIGS / sub).glob("*.yaml"):
            (configs / sub / file.name).write_text(file.read_text())
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "registry.toml").write_text(
        (CONFIGS.parent / "data" / "registry.toml").read_text()
    )
    exp = configs / "experiments" / EXAMPLE.name
    before = config_sha256(load_experiment(exp))
    prompt = configs / "prompts" / "rapp-split.yaml"
    prompt.write_text(prompt.read_text() + "# a comment\n")
    assert config_sha256(load_experiment(exp)) != before


def test_the_manifest_names_each_prompt_by_its_hash(tmp_path: Path) -> None:
    resolved = load_experiment(EXAMPLE)
    manifest = build_manifest(resolved, tmp_path, [], "t", "ok")
    (agent,) = manifest["agents"]
    assert agent["prompt"] == {"name": "rapp-split", "sha256": resolved.agents[0].prompt.sha256}
    assert [s["name"] for s in agent["shadows"]] == [
        "llm-rapp-split/observation",
        "llm-rapp-split/model",
    ]
    json.dumps(manifest)
    noop = build_manifest(
        load_experiment(CONFIGS / "experiments" / "f0-noop.yaml"), tmp_path, [], "t", "ok"
    )
    assert set(noop["agents"][0]) == {"name", "kind", "params", "period_ms", "decision_ms",
                                      "llm_profile", "runs_on"}  # fmt: skip


def test_a_prompt_with_a_field_the_agent_does_not_fill_is_refused(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    for sub in ("agents", "profiles", "prompts", "scenarios"):
        (configs / sub).mkdir(parents=True)
        for file in (CONFIGS / sub).glob("*.yaml"):
            (configs / sub / file.name).write_text(file.read_text())
    (configs / "experiments").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "registry.toml").write_text(
        (CONFIGS.parent / "data" / "registry.toml").read_text()
    )
    prompt = configs / "prompts" / "rapp-split.yaml"
    prompt.write_text(prompt.read_text().replace("  {ue_table}", "  {ue_table}\n  {node_table}"))
    exp = write(configs / "experiments", SPLIT)
    with pytest.raises(ConfigError) as info:
        load_experiment(exp)
    assert info.value.path == prompt
    assert info.value.problems == [
        "user: '{node_table}' is not a field of this agent (t_ms, ue_table)"
    ]


# -- Δ by default ------------------------------------------------------------------------


def test_an_llm_agent_decides_with_its_profile_by_default(tmp_path: Path) -> None:
    resolved = load_experiment(write(tmp_path, SPLIT), configs_dir=CONFIGS)
    assert resolved.agents[0].decision_ms == "profile"
    assert resolved.llm is not None and RYZEN_1_7B in resolved.llm.profiles


def test_an_llm_agent_without_a_profile_is_refused_with_the_way_to_the_ideal_agent(
    tmp_path: Path,
) -> None:
    (problem,) = problems(write(tmp_path, {"ref": "llm-rapp-split"}))
    assert problem.startswith("agents.0.llm_profile: decision_ms: profile needs")
    assert "an LLM agent decides with decision_ms: profile" in problem
    assert problem.endswith("For the ideal agent, which decides in no time, set decision_ms: 0")
    ideal = load_experiment(
        write(tmp_path, {"ref": "llm-rapp-split", "decision_ms": 0}), configs_dir=CONFIGS
    )
    assert ideal.agents[0].decision_ms == 0.0


def test_other_agents_still_decide_in_no_time_by_default(tmp_path: Path) -> None:
    resolved = load_experiment(write(tmp_path, {"ref": "fixed-split"}), configs_dir=CONFIGS)
    assert resolved.agents[0].decision_ms == 0.0


# -- the model ---------------------------------------------------------------------------


def test_the_model_must_be_in_llm_models(tmp_path: Path) -> None:
    path = write(tmp_path, {**SPLIT, "params": {"model": "qwen3-0.6b"}})
    assert problems(path) == [
        "agents.0.params.model: 'qwen3-0.6b' is not in llm.models (qwen3-1.7b, qwen3-8b)"
    ]


def test_an_llm_agent_needs_an_llm_section(tmp_path: Path) -> None:
    path = write(tmp_path, {"ref": "llm-rapp-split", "decision_ms": 0})
    data = yaml.safe_load(path.read_text())
    del data["llm"]
    path.write_text(yaml.safe_dump(data))
    assert problems(path) == [
        "agents.0: 'llm-rapp-split' asks model 'qwen3-1.7b', which needs an llm section "
        "(docs/how-to/record-llm-answers.md)"
    ]


def test_the_profile_must_be_of_the_model_the_agent_asks(tmp_path: Path) -> None:
    path = write(tmp_path, {**SPLIT, "params": {"model": "qwen3-8b"}})
    assert problems(path) == [
        "agents.0.llm_profile: profile 'qwen3-1-7b-ryzen-5-5500' is for "
        "models/Qwen3-1.7B-Q4_K_M.gguf, but the agent asks model 'qwen3-8b' "
        "(models/Qwen3-8B-Q4_K_M.gguf): Δ would be the time of another model"
    ]


def test_placement_needs_the_edge(tmp_path: Path) -> None:
    agent = {"ref": "llm-rapp-placement", "decision_ms": 0}
    (problem,) = problems(write(tmp_path, agent))
    assert problem == (
        "agents.0: 'llm-rapp-placement' with these params sees and places tasks, which needs "
        "an edge section"
    )
    assert load_experiment(write(tmp_path, agent, edge=EDGE), configs_dir=CONFIGS)


# -- shadows -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shadows", "problem"),
    [
        ([{"use": "combined", "model": "qwen3-8b"}], "agents.0.shadows.0.use: combined (another "
         "model on the true observation) is a designed extension that is not implemented"),
        ([{"use": "model", "model": "qwen3-1.7b"}], "agents.0.shadows.0.model: 'qwen3-1.7b' is "
         "the agent's model; on the agent's observation the shadow would make the agent's own "
         "request"),
        ([{"use": "model"}], "agents.0.shadows.0.model: use model needs the model it asks"),
        ([{"use": "model", "model": "qwen3-0.6b"}], "agents.0.shadows.0.model: 'qwen3-0.6b' is "
         "not in llm.models (qwen3-1.7b, qwen3-8b)"),
        ([{"use": "observation", "model": "qwen3-8b"}], "agents.0.shadows.0.model: use "
         "observation asks the agent's model ('qwen3-1.7b'); another model on the true "
         "observation is use combined"),
        ([{"use": "observation"}, {"use": "observation"}], "agents.0.shadows.1.use: "
         "'llm-rapp-split' already has a shadow of use observation"),
    ],
)  # fmt: skip
def test_a_shadow_that_would_measure_nothing_is_refused(
    tmp_path: Path, shadows: list[dict[str, str]], problem: str
) -> None:
    (found,) = problems(write(tmp_path, {**SPLIT, "shadows": shadows}))
    assert found.startswith(problem)


def test_only_llm_agents_have_shadows(tmp_path: Path) -> None:
    path = write(tmp_path, {"ref": "fixed-split", "shadows": [{"use": "observation"}]})
    assert problems(path) == [
        "agents.0.shadows: 'fixed-split' asks no LLM; only LLM agents (LlmAgent, LlmTaskAgent "
        "of deltasim.agents.llm) have shadows"
    ]


def test_an_unknown_use_is_refused_by_the_schema(tmp_path: Path) -> None:
    (found,) = problems(write(tmp_path, {**SPLIT, "shadows": [{"use": "both"}]}))
    assert found.startswith("agents.0.shadows.0.use: Input should be 'observation', 'model'")


def test_shadows_leave_the_hash_of_other_experiments_as_it_was() -> None:
    text = canonical_config(load_experiment(CONFIGS / "experiments" / "f0-noop.yaml"))
    assert "shadows" not in text and "prompt" not in text
