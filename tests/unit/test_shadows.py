# SPDX-License-Identifier: GPL-2.0-or-later
"""Shadows (F3, ADR-0003 decision 1) through the runner, against the fake LLM server.

On the control grid the scripted backend delivers the KPM fixture at every
step (100 ms), with obs-noise on the PDCP throughput, so the agent's
observation is not the truth. The rApp decides with a fixed Δ of 300 ms:
at steps 1, 4 and 7 (t_dec = 105, 405 and 705 ms), each decision taking
effect at its end, 405, 705 and 1005 ms. The observation shadow of each
asks at the step of the last decision instant before that, 4 and 7, and the
third takes effect after the end of the 1 s episode. Per task, the edge is
the scripted one of test_cosim, and the shadow asks at t_leave.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from deltasim import runner
from deltasim.agents.llm_rapp import SPLIT_HEADER
from deltasim.config import load_experiment
from deltasim.outputs.schema import SHADOWS, SUMMARY
from tests.integration.test_llm_record_replay import comparable
from tests.llm_server import FakeServer, fake_server
from tests.unit.llm_helpers import llm_configs
from tests.unit.test_cosim import EdgeScriptedBackend
from tests.unit.test_edge_config import EDGE
from tests.unit.test_runner import ScriptedBackend

SERVED = ["/models/Qwen3-1.7B-Q4_K_M.gguf", "/models/Qwen3-8B-Q4_K_M.gguf"]
SHADOW_SPECS = [{"use": "observation"}, {"use": "model", "model": "qwen3-8b"}]


def experiment(
    root: Path, url: str, agent: dict[str, Any], sim_time_s: int = 1, **extra: Any
) -> Path:
    data = {
        "schema_version": 1,
        "name": "shadows",
        "scenario": {"ref": "scenario-a", "params": {"sim_time_s": sim_time_s}},
        "agents": [agent],
        "llm": {
            "models": [
                {"name": "qwen3-1.7b", "file": "models/Qwen3-1.7B-Q4_K_M.gguf", "url": url},
                {"name": "qwen3-8b", "file": "models/Qwen3-8B-Q4_K_M.gguf", "url": url},
            ],
            "cache": str(root / "cache.jsonl"),
        },
        "seeds": [1],
        "output": {"root": str(root / "runs")},
        **extra,
    }
    path = root / "configs" / "experiments" / "shadows.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def read(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def lines(episode: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (episode / "llm_calls.jsonl").open()]


def run(path: Path, mode: str = "record") -> Path:
    return runner.run_experiment(load_experiment(path), llm_cache=mode)  # type: ignore[arg-type]


@pytest.fixture
def grid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: ScriptedBackend(steps=10),
    )
    llm_configs(tmp_path)
    with fake_server(model_ids=SERVED) as server:
        yield tmp_path, server


NOISE = [{"ref": "obs-noise", "params": {"field": "pdcp.tx_mbps", "sigma": 1.0}}]


def split_agent(**changes: Any) -> dict[str, Any]:
    return {"ref": "llm-rapp-split", "decision_ms": 300, "shadows": SHADOW_SPECS, **changes}


def test_each_decision_has_its_shadows_at_the_right_observation(
    grid: tuple[Path, FakeServer],
) -> None:
    root, server = grid
    run_dir = run(experiment(root, server.url, split_agent(), degradations=NOISE))
    episode = run_dir / "seed-0001"
    decisions = read(episode / "decisions.csv")
    assert [(d["k"], d["status"]) for d in decisions if d["status"] != "busy"] == [
        ("1", "ok"),
        ("4", "ok"),
        ("7", "ok"),
    ]
    assert all(d["calls"] == "1" for d in decisions if d["status"] != "busy")  # no shadow in Δ
    shadows = read(episode / SHADOWS.file)
    assert [(s["decision_id"], s["shadow"], s["model"], s["k"]) for s in shadows] == [
        (d, f"llm-rapp-split/{use}", model, k)
        for d, k in [(decisions[i]["decision_id"], decisions[i]["k"]) for i in (0, 3, 6)]
        for use, model in [("observation", "qwen3-1.7b"), ("model", "qwen3-8b")]
    ]
    observation = [s for s in shadows if s["use"] == "observation"]
    model = [s for s in shadows if s["use"] == "model"]
    # The true observation of step ⌊(t_apply − 5 ms) / T⌋; the third takes effect at 1005 ms.
    assert [(s["t_obs_ms"], s["status"]) for s in observation] == [
        ("400.000000", "ok"),
        ("700.000000", "ok"),
        ("", "episode_ended"),
    ]
    assert observation[2]["answer"] == observation[2]["agrees"] == ""
    assert [s["t_obs_ms"] for s in model] == ["100.000000", "400.000000", "700.000000"]
    for s in (s for s in shadows if s["status"] != "episode_ended"):
        agent = json.loads(s["agent_answer"])
        answer = json.loads(s["answer"])
        assert sorted(agent) == sorted(answer) == [str(i) for i in range(1, 7)]
        assert s["agrees"] == str(s["distance"] == "0").lower()

    calls = lines(episode)
    by = {name: [c for c in calls if c["agent"] == name] for name in {c["agent"] for c in calls}}
    agent_calls = by["llm-rapp-split"]
    obs_calls = by["llm-rapp-split/observation"]
    model_calls = by["llm-rapp-split/model"]
    assert [c["step"] for c in agent_calls] == [1, 4, 7]
    assert [c["step"] for c in obs_calls] == [4, 7]
    assert [c["step"] for c in model_calls] == [1, 4, 7]

    def table(call: dict[str, Any]) -> list[list[str]]:
        user = call["messages"][1]["content"].splitlines()
        return [row.split(",") for row in user[2:-1]]

    for a, m in zip(agent_calls, model_calls, strict=True):
        assert a["messages"] == m["messages"] and a["model"] != m["model"]  # the same question
        assert (a["step"], a["t_ms"], a["task_id"]) == (m["step"], m["t_ms"], m["task_id"])
    # The agent sees noisy throughputs; the observation shadow the true ones, 0 in the
    # fixture, with the policy that was in force when the agent decided.
    pdcp = SPLIT_HEADER.split(",").index("pdcp_mbps")
    assert any(float(row[pdcp]) != 0 for row in table(agent_calls[1]))
    for shadow, agent in zip(obs_calls, agent_calls, strict=False):
        assert shadow["messages"][1]["content"].startswith(f"Time: {shadow['t_ms']:g} ms.")
        assert all(float(row[pdcp]) == 0 for row in table(shadow))
        assert [row[-1] for row in table(shadow)] == [row[-1] for row in table(agent)]

    (row,) = read(run_dir / SUMMARY.file)
    expected = sum(s["agrees"] == "true" for s in observation[:2]) / 2
    assert float(row["agreement_observation"]) == pytest.approx(expected)
    assert row["agreement_model"] == "1.0"  # the fake server does not look at the model


def test_shadows_change_nothing_else_and_replay_the_same(
    grid: tuple[Path, FakeServer],
) -> None:
    root, server = grid
    path = experiment(root, server.url, split_agent(), degradations=NOISE)
    with_shadows = run(path)
    replayed = run(path, "replay")
    alone = run(experiment(root, server.url, split_agent(shadows=[]), degradations=NOISE))
    for name in ("actions.csv", "decisions.csv", "steps.csv", "observations.csv"):
        a, b = with_shadows / "seed-0001" / name, alone / "seed-0001" / name
        assert comparable(a) == comparable(b), name
    for name in ("seed-0001/shadows.csv", "seed-0001/llm_calls.jsonl", "summary.csv"):
        assert comparable(with_shadows / name) == comparable(replayed / name), name
    assert not (alone / "seed-0001" / SHADOWS.file).exists()
    (row,) = read(alone / SUMMARY.file)
    assert row["agreement_observation"] == row["agreement_model"] == ""


def test_an_invalid_shadow_answer_is_compared_after_its_fallback(
    grid: tuple[Path, FakeServer],
) -> None:
    root, server = grid
    prompt = root / "configs" / "prompts" / "rapp-split.yaml"
    data = yaml.safe_load(prompt.read_text())
    data["user"] = "CUT {t_ms} {ue_table}"  # the fake server cuts every answer
    prompt.write_text(yaml.safe_dump(data))
    run_dir = run(experiment(root, server.url, split_agent()))
    shadows = read(run_dir / "seed-0001" / SHADOWS.file)
    answered = [s for s in shadows if s["status"] != "episode_ended"]
    assert {(s["status"], s["reason"], s["agrees"]) for s in answered} == {
        ("invalid", "length", "true")  # both fall back to the policy in force
    }
    assert all(json.loads(s["answer"]) == {str(i): 0.5 for i in range(1, 7)} for s in answered)
    decisions = read(run_dir / "seed-0001" / "decisions.csv")
    assert {d["reason"] for d in decisions if d["status"] == "invalid"} == {"call 1: length"}


# -- per task ----------------------------------------------------------------------------


def test_a_task_shadow_asks_at_t_leave(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        runner,
        "make_backend",
        lambda resolved, ns3_path, pause_handler=None: EdgeScriptedBackend(pause_handler),
    )
    llm_configs(tmp_path)
    section = {
        **EDGE,
        "tasks": [
            {
                "task_class": "mobilenetv2-224",
                "arrival": {"kind": "periodic", "rate_hz": 10},
                "ues": [1, 2],
            }
        ],
    }
    agent = {"ref": "llm-device", "decision_ms": 5, "shadows": SHADOW_SPECS}
    extra = {
        "edge": section,
        "degradations": [{"ref": "action-delay", "params": {"delay_ms": 20}}],
    }
    with fake_server(model_ids=SERVED) as server:
        run_dir = run(experiment(tmp_path, server.url, agent, 2, **extra))
        alone = run(experiment(tmp_path, server.url, {**agent, "shadows": []}, 2, **extra))
    episode = run_dir / "seed-0001"
    tasks = {t["task_id"]: t for t in read(episode / "tasks.csv")}
    decisions = {d["decision_id"]: d for d in read(episode / "decisions.csv")}
    shadows = read(episode / SHADOWS.file)
    assert len(shadows) == 2 * len(tasks) == 2 * len(decisions)
    for s in shadows:
        d = decisions[s["decision_id"]]
        task = tasks[s["task_id"]]
        assert task["task_id"] == d["task_id"]
        assert json.loads(s["agent_answer"]) == task["target"]
        if s["use"] == "observation":
            assert s["t_obs_ms"] == task["leave_ms"]  # the edge as the task leaves its UE
        else:
            assert s["t_obs_ms"] == d["t_obs_ms"]
        assert s["status"] in ("ok", "episode_ended")
    assert {s["status"] for s in shadows if s["use"] == "model"} == {"ok"}
    calls = lines(episode)
    shadow_calls = [c for c in calls if c["agent"] == "llm-device/observation"]
    assert all(c["task_id"] is not None for c in shadow_calls)
    agent_calls = [c for c in calls if c["agent"] == "llm-device"]
    model_calls = [c for c in calls if c["agent"] == "llm-device/model"]
    assert [(c["step"], c["t_ms"], c["task_id"]) for c in agent_calls] == [
        (c["step"], c["t_ms"], c["task_id"]) for c in model_calls
    ]
    for name in ("tasks.csv", "actions.csv", "decisions.csv", "edge_state.csv"):
        a, b = episode / name, alone / "seed-0001" / name
        assert comparable(a) == comparable(b), name
