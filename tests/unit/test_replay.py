# SPDX-License-Identifier: GPL-2.0-or-later
"""The replay backend: a recorded run delivered again, open loop, without ns-3."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deltasim.backends.replay import ReplayBackend, ReplayError, by_period
from deltasim.config import ConfigError, load_experiment
from deltasim.kpm import KpmReader, find_kpm_dir, kpm_digest
from deltasim.outputs.manifest import config_sha256
from deltasim.outputs.schema import ACTIONS, SUMMARY
from deltasim.runner import run_experiment
from deltasim.types import SetLteSplit
from tests.conftest import CONFIGS, FIXTURES, REPO

RECORDING = Path("data/recordings/scenario-a-noop")  # as configs name it: relative to the repo
REPLAY_A = CONFIGS / "experiments" / "replay-a.yaml"
REFERENCE_KPM = "b1c7e6677d4ba2dd17c8d2e8c5477441dd9d433db7aae27986b730a6f22481b0"


@pytest.fixture(autouse=True)
def in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """replay.run paths are relative to the working directory, as in the tutorial."""
    monkeypatch.chdir(REPO)


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as fh:
        return list(csv.DictReader(fh))


def fixture_run(tmp_path: Path) -> Path:
    """A run directory whose seed 1 holds fixture obs-a (t = 100, 200, 300 ms)."""
    shutil.copytree(FIXTURES / "kpm" / "obs-a", tmp_path / "run" / "seed-0001" / "ns3" / "x")
    return tmp_path / "run"


def test_by_period_delivers_each_row_at_the_end_of_its_period() -> None:
    kpm = {"du-cell-2.txt": [{"timestamp": t} for t in ("0", "100", "150", "200")]}
    periods = by_period(kpm, 100)  # type: ignore[arg-type]
    assert {k: [r["timestamp"] for r in f["du-cell-2.txt"]] for k, f in periods.items()} == {
        1: ["0", "100"],
        2: ["150", "200"],
    }
    with pytest.raises(ReplayError, match="without a valid timestamp"):
        by_period({"du-cell-2.txt": [{"timestamp": "x"}]}, 100)


def test_the_backend_delivers_the_recorded_rows_step_by_step(tmp_path: Path) -> None:
    run = fixture_run(tmp_path)
    recorded = by_period(KpmReader(run / "seed-0001" / "ns3" / "x").read_new(), 100)
    backend = ReplayBackend(run, control_period_ms=100, sim_time_ms=400)  # 3 steps
    obs = backend.start(1, tmp_path / "unused")
    seen = [obs]
    while True:
        result = backend.step([SetLteSplit(1, 0.9)])
        if result.done:
            break
        seen.append(result.observation)
    assert [o.t_ms for o in seen] == [100, 200, 300]
    assert [o.kpm for o in seen] == [recorded[1], recorded[2], recorded[3]]
    info = backend.close()
    assert (info.kind, info.closed_loop) == ("replay", False)
    assert info.workdir == run / "seed-0001" / "ns3" / "x"
    assert info.extra == {"replay_of": str(run), "actions_not_applied": 3}
    assert not (tmp_path / "unused").exists()  # nothing runs, nothing is written


def test_the_backend_says_what_the_recording_lacks(tmp_path: Path) -> None:
    run = fixture_run(tmp_path)
    with pytest.raises(ReplayError, match="has no seed 2"):
        ReplayBackend(run, 100, 400).start(2, tmp_path)
    with pytest.raises(ReplayError, match=r"ends at t = 300 ms, but this experiment needs t = 900"):
        ReplayBackend(run, 100, 1000).start(1, tmp_path)
    (run / "seed-0003").mkdir()
    with pytest.raises(ReplayError, match="no KPM files"):
        ReplayBackend(run, 100, 400).start(3, tmp_path)


def test_the_reference_recording_is_intact() -> None:
    """Its KPM files still hash to the G0 reference, and f0-noop still describes it."""
    (summary,) = rows(RECORDING / SUMMARY.file)
    digests = kpm_digest(find_kpm_dir(RECORDING / "seed-0001"))
    episode = json.loads((RECORDING / "seed-0001" / "episode.json").read_text())
    assert digests == episode["kpm_files_sha256"]
    assert (
        hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
        == (summary["kpm_sha256"])
    )
    assert summary["kpm_sha256"] == REFERENCE_KPM
    # Same config hash: f0-noop is unchanged, and so are ns-3 configs without replay.
    manifest = json.loads((RECORDING / "manifest.json").read_text())
    noop = load_experiment(CONFIGS / "experiments" / "f0-noop.yaml", ["seeds=[1]"])
    assert config_sha256(noop) == manifest["config_sha256"]


def test_replay_a_runs_end_to_end_open_loop(tmp_path: Path) -> None:
    resolved = load_experiment(REPLAY_A)
    run_dir = run_experiment(resolved, output_root=tmp_path)

    (summary,) = rows(run_dir / SUMMARY.file)
    assert (summary["status"], summary["steps"], summary["sim_time_s"]) == ("ok", "99", "9.9")
    assert summary["kpm_sha256"] == REFERENCE_KPM  # the network that was replayed
    # The outcome would be the recorded network's, not these agents': left empty.
    assert summary["dl_throughput_mbps"] == summary["dl_delay_ms"] == summary["dl_delivery"] == ""

    actions = rows(run_dir / "seed-0001" / ACTIONS.file)
    assert len(actions) == 6 and {a["status"] for a in actions} == {"open_loop"}
    assert {a["t_applied_ms"] for a in actions} == {""}

    manifest = json.loads((run_dir / "manifest.json").read_text())
    recorded_config = (RECORDING / "config.resolved.yaml").read_bytes()
    assert (manifest["backend"], manifest["closed_loop"], manifest["ns3_tree"]) == (
        "replay",
        False,
        None,
    )
    assert manifest["replay"] == {
        "run": str(RECORDING),
        "config_sha256": hashlib.sha256(recorded_config).hexdigest(),
    }
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert (episode["backend"], episode["closed_loop"]) == ("replay", False)
    assert (episode["replay_of"], episode["actions_not_applied"]) == (str(RECORDING), 6)
    assert not (run_dir / "seed-0001" / "ns3").exists()


def test_replay_needs_neither_ns3_nor_nsoran(tmp_path: Path) -> None:
    """The tutorial's promise: a plain Python install is enough."""
    code = (
        "import sys; sys.modules['nsoran'] = None  # any import of nsoran fails\n"
        "from deltasim.cli import main\n"
        f"sys.exit(main(['run', '{REPLAY_A}', '--output-root', '{tmp_path}']))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith(": ok")


def problems(*overrides: str) -> list[str]:
    with pytest.raises(ConfigError) as caught:
        load_experiment(REPLAY_A, overrides)
    return caught.value.problems


def test_the_experiment_must_describe_the_recorded_network(tmp_path: Path) -> None:
    found = problems("scenario.params.ues=4", "scenario.params.sim_time_s=20", "seeds=[1,2]")
    assert [p.split(": ", 2)[2] for p in found] == [
        "scenario argument ues is 4 here but 6 in the recording",
        "scenario.params.sim_time_s is 20 s, but the recording has 10 s",
        "seeds [2] are not in the recording, which has [1]",
    ]
    assert "control_period_ms is 200 here" in problems("episode.control_period_ms=200")[0]
    # Shorter is fine; any scenario A experiment can be replayed.
    f1 = CONFIGS / "experiments" / "f1-fixed-split.yaml"
    short = load_experiment(
        f1, ["backend=replay", f"replay.run={RECORDING}", "scenario.params.sim_time_s=3"]
    )
    assert short.replay is not None and short.replay.run == RECORDING


def test_replay_settings_are_explained() -> None:
    assert "required with backend: replay" in problems("replay=null")[0]
    assert "used only with backend: replay" in problems("backend=ns3")[0]
    assert "not a run directory written by `deltasim run`" in problems("replay.run=runs/x")[0]


def test_a_replay_cannot_be_replayed(tmp_path: Path) -> None:
    run_dir = run_experiment(load_experiment(REPLAY_A), output_root=tmp_path)
    (problem,) = problems(f"replay.run={run_dir}")
    assert f"is itself a replay; replay the run it came from ({RECORDING})" in problem


def test_without_ns3_the_run_command_points_to_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from deltasim.cli import main

    monkeypatch.delenv("DELTASIM_NS3_PATH", raising=False)
    noop = CONFIGS / "experiments" / "f0-noop.yaml"
    assert main(["run", str(noop), "--output-root", str(tmp_path / "runs")]) == 2
    assert "--set backend=replay --set replay.run=" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()  # nothing written
