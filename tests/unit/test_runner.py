# SPDX-License-Identifier: GPL-2.0-or-later
"""The runner and the output contract, with a scripted backend instead of ns-3."""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Sequence
from pathlib import Path

import pytest

from deltasim import runner
from deltasim.backends.base import BackendInfo
from deltasim.config import load_experiment
from deltasim.outputs.schema import STEPS, SUMMARY
from deltasim.types import Action, Observation, StepResult
from tests.conftest import FIXTURES


class ScriptedBackend:
    """Test double: replays the fixture rows, one timestamp per step."""

    def __init__(self, steps: int = 3) -> None:
        self.steps = steps
        self.k = 0
        self.workdir: Path | None = None

    def start(self, seed: int, workdir: Path) -> Observation:
        shutil.copytree(FIXTURES / "kpm" / "run-a", workdir)
        self.workdir, self.k = workdir, 1
        return self._obs()

    def step(self, actions: Sequence[Action]) -> StepResult:
        self.k += 1
        return StepResult(self._obs(), done=self.k >= self.steps)

    def close(self) -> BackendInfo:
        return BackendInfo(kind="scripted", closed_loop=False, workdir=self.workdir)

    def _obs(self) -> Observation:
        t = 100 * self.k
        return Observation(t_ms=t, kpm={"du-cell-2.txt": [{"timestamp": str(t)}]})


@pytest.fixture
def run_dir(tmp_path: Path, f0_config: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(runner, "make_backend", lambda resolved, ns3_path: ScriptedBackend())
    resolved = load_experiment(f0_config, ["seeds=[1,2]"])
    return runner.run_experiment(resolved, output_root=tmp_path)


def test_run_directory_layout(run_dir: Path) -> None:
    for name in ("manifest.json", "config.resolved.yaml", "summary.csv"):
        assert (run_dir / name).is_file()
    for seed in ("seed-0001", "seed-0002"):
        assert (run_dir / seed / "steps.csv").is_file()
        assert (run_dir / seed / "episode.json").is_file()


def test_tables_follow_the_data_dictionary(run_dir: Path) -> None:
    with (run_dir / SUMMARY.file).open() as fh:
        assert next(csv.reader(fh)) == SUMMARY.header
    with (run_dir / "seed-0001" / STEPS.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == STEPS.header
    assert [r["t_ms"] for r in rows] == ["100", "200"]  # no decision on the final observation


def test_manifest_records_versions_and_hashes(run_dir: Path) -> None:
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["status"] == "ok"
    assert manifest["seeds"] == [1, 2]
    assert len(manifest["config_sha256"]) == 64
    assert "ns-o-ran-ns3-mmwave" in manifest["upstream"]
    assert "summary.csv" in manifest["files"]


def test_same_kpms_give_same_episode_hash(run_dir: Path) -> None:
    with (run_dir / SUMMARY.file).open() as fh:
        hashes = {row["kpm_sha256"] for row in csv.DictReader(fh)}
    assert len(hashes) == 1  # both seeds replayed the same fixture


class CrashingBackend(ScriptedBackend):
    """Fails on the second step with a multi-line message, as a crashed ns-3 does."""

    def step(self, actions: Sequence[Action]) -> StepResult:
        raise RuntimeError("ns-3 exited with code 1\nlast stderr line")


def test_a_crash_is_recorded_on_one_line_with_details_in_episode_json(
    tmp_path: Path, f0_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "make_backend", lambda resolved, ns3_path: CrashingBackend())
    resolved = load_experiment(f0_config, ["seeds=[1]"])
    run_dir = runner.run_experiment(resolved, output_root=tmp_path)
    assert json.loads((run_dir / "manifest.json").read_text())["status"] == "failed"
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert row["status"] == "error: RuntimeError: ns-3 exited with code 1"
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert episode["error"].endswith("last stderr line")
