# SPDX-License-Identifier: GPL-2.0-or-later
"""The experiment's llm section: models from the registry, a cache, and nothing else."""

from __future__ import annotations

from pathlib import Path

import pytest

from deltasim.config import ConfigError, load_experiment
from deltasim.data import DataError, load_registry
from deltasim.outputs.manifest import canonical_config, config_sha256
from tests.conftest import CONFIGS, REPO

AGENT_FILE = "models/Qwen3-1.7B-Q4_K_M.gguf"
AGENT_SHA = "d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5"
LLM = (
    "llm={models: [{name: qwen3-1.7b, file: " + AGENT_FILE + ", url: 'http://llm-agent:8080'},"
    " {name: qwen3-8b, file: models/Qwen3-8B-Q4_K_M.gguf, url: 'http://llm-shadow:8080/'}],"
    " cache: data/cache/llm/x.jsonl}"
)


@pytest.fixture
def replay_config() -> Path:
    return CONFIGS / "experiments" / "replay-a.yaml"


def test_models_take_their_sha256_from_the_registry(replay_config: Path) -> None:
    resolved = load_experiment(replay_config, [LLM])
    assert resolved.llm is not None
    agent, shadow = resolved.llm.models
    assert (agent.name, agent.file, agent.sha256) == ("qwen3-1.7b", AGENT_FILE, AGENT_SHA)
    assert shadow.url == "http://llm-shadow:8080"  # the trailing slash is dropped
    assert resolved.llm.cache == Path("data/cache/llm/x.jsonl")
    assert resolved.llm.timeout_s == 600
    assert f"sha256: {AGENT_SHA}" in canonical_config(resolved)


def test_without_llm_the_config_hash_does_not_change(replay_config: Path) -> None:
    resolved = load_experiment(replay_config)
    assert resolved.llm is None
    assert "llm" not in canonical_config(resolved)
    assert config_sha256(resolved) != config_sha256(load_experiment(replay_config, [LLM]))


@pytest.mark.parametrize(
    ("override", "message"),
    [
        (
            "llm.models.0.file=models/Qwen3-1.7B.gguf",
            "'models/Qwen3-1.7B.gguf' is not an entry of",
        ),
        ("llm.models.0.file=models/Qwen3-1.7B.gguf", "did you mean 'models/Qwen3-1.7B-Q4_K_M"),
        ("llm.models.1.name=qwen3-1.7b", "the model name 'qwen3-1.7b' is used twice"),
        ("llm.models.0.name=-x", "should match pattern"),
        ("llm.models.0.url=llm-agent:8080", "is not an http(s) URL with a host"),
        ("llm.models.0.url=http://llm-agent:80x", "has a port that is not a number"),
        ("llm.models.0.url=http://llm-agent:8080/v1", "give only the server's base URL"),
        ("llm.models=[]", "llm.models: List should have at least 1 item"),
        ("llm.timeout_s=0", "greater than 0"),
        ("llm.mode=record", "llm.mode: Extra inputs are not permitted"),
    ],
)
def test_errors_name_the_field(replay_config: Path, override: str, message: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_experiment(replay_config, [LLM, override])
    assert message in str(info.value)


def write_configs(tmp_path: Path, registry: str | None) -> Path:
    configs = tmp_path / "configs"
    for sub in ("experiments", "scenarios", "agents"):
        (configs / sub).mkdir(parents=True)
    for sub, name in (("scenarios", "scenario-a"), ("agents", "noop")):
        (configs / sub / f"{name}.yaml").write_text((CONFIGS / sub / f"{name}.yaml").read_text())
    if registry is not None:
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "registry.toml").write_text(registry)
    exp = configs / "experiments" / "x.yaml"
    exp.write_text((CONFIGS / "experiments" / "f0-noop.yaml").read_text())
    return exp


def test_the_registry_is_found_beside_configs(tmp_path: Path) -> None:
    exp = write_configs(
        tmp_path,
        f'["models/a.gguf"]\nurl = "https://example.org/a.gguf"\nsha256 = "{"0" * 64}"\n'
        'license = "MIT"\n',
    )
    override = "llm={models: [{name: a, file: models/a.gguf, url: 'http://a:1'}], cache: c.jsonl}"
    resolved = load_experiment(exp, [override])
    assert resolved.llm is not None and resolved.llm.models[0].sha256 == "0" * 64
    with pytest.raises(ConfigError, match=r"'models/Qwen3-8B-Q4_K_M\.gguf' is not an entry"):
        load_experiment(exp, [override, "llm.models.0.file=models/Qwen3-8B-Q4_K_M.gguf"])


def test_a_missing_registry_is_a_config_error(tmp_path: Path) -> None:
    exp = write_configs(tmp_path, None)
    with pytest.raises(ConfigError, match=r"llm.models: .*registry.toml: file not found"):
        load_experiment(exp, [LLM])


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('["a"]\nurl = "u"\nsha256 = "x"\nlicense = "MIT"\n', '["a"].sha256: String should'),
        ('["a"]\nurl = "u"\nsha256 = "' + "0" * 64 + '"\n', '["a"].license: Field required'),
        ('["../a"]\nurl = "u"\n', "must be a relative path under data/"),
        ("a = 1\n", "must be a table"),
        ("[a\n", "invalid TOML"),
    ],
)
def test_registry_errors(tmp_path: Path, text: str, message: str) -> None:
    (tmp_path / "registry.toml").write_text(text)
    with pytest.raises(DataError) as info:
        load_registry(tmp_path)
    assert message in str(info.value)


def test_the_shipped_registry_is_valid() -> None:
    entries = load_registry(REPO / "data")
    assert entries[AGENT_FILE].sha256 == AGENT_SHA
    assert all(
        e.size and "/resolve/" in e.url for k, e in entries.items() if k.startswith("models/")
    )
