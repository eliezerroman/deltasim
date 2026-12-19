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
from deltasim.outputs.schema import OBSERVATIONS, OUTCOME, STEPS, SUMMARY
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

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        self.k += 1
        return StepResult(self._obs(), done=self.k >= self.steps)

    def close(self) -> BackendInfo:
        # Plays ns-3's part, outcome files included: a closed loop.
        return BackendInfo(kind="scripted", closed_loop=True, workdir=self.workdir)

    def _obs(self) -> Observation:
        """The fixture's rows (one report per UE), stamped with this step's time."""
        t = 100 * self.k
        kpm = {}
        for path in sorted((FIXTURES / "kpm" / "run-a").glob("*-cell-*.txt")):
            with path.open() as fh:
                kpm[path.name] = [{**row, "timestamp": str(t)} for row in csv.DictReader(fh)]
        return Observation(t_ms=t, kpm=kpm)


@pytest.fixture
def run_dir(tmp_path: Path, f0_config: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        runner, "make_backend", lambda resolved, ns3_path, pause_handler=None: ScriptedBackend()
    )
    resolved = load_experiment(f0_config, ["seeds=[1,2]"])
    return runner.run_experiment(resolved, output_root=tmp_path)


def test_run_directory_layout(run_dir: Path) -> None:
    for name in ("manifest.json", "config.resolved.yaml", "summary.csv"):
        assert (run_dir / name).is_file()
    for seed in ("seed-0001", "seed-0002"):
        assert (run_dir / seed / "steps.csv").is_file()
        assert (run_dir / seed / "observations.csv").is_file()
        assert (run_dir / seed / "episode.json").is_file()


def test_tables_follow_the_data_dictionary(run_dir: Path) -> None:
    with (run_dir / SUMMARY.file).open() as fh:
        assert next(csv.reader(fh)) == SUMMARY.header
    with (run_dir / "seed-0001" / STEPS.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == STEPS.header
    assert [r["t_ms"] for r in rows] == ["100", "200"]  # no decision on the final observation
    with (run_dir / "seed-0001" / OBSERVATIONS.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == OBSERVATIONS.header
    imsis = [str(i) for i in range(1, 7)]  # the fixture's 6 UEs, every step
    assert [(r["k"], r["imsi"]) for r in rows] == [(k, i) for k in ("1", "2") for i in imsis]


def test_outcome_from_the_recorder_files(run_dir: Path) -> None:
    # Fixture: 2 periods of 100 ms; UE 1 gets 100 packets (15 ms), UE 2 gets 50 of 100 (30 ms).
    with (run_dir / "seed-0001" / OUTCOME.file).open() as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == OUTCOME.header
    assert [(r["t_ms"], r["imsi"], r["rx_mbps"]) for r in rows[2:]] == [
        ("200", "1", "10.240000"),
        ("200", "2", "5.120000"),
    ]
    assert rows[0]["delay_mean_ms"] == ""  # nothing received in the first period
    with (run_dir / SUMMARY.file).open() as fh:
        row = next(csv.DictReader(fh))
    assert float(row["dl_throughput_mbps"]) == pytest.approx(7.68)  # 192 kB in 200 ms
    assert float(row["dl_delay_ms"]) == pytest.approx(20.0)  # (15*100 + 30*50) / 150
    assert float(row["dl_delivery"]) == pytest.approx(0.75)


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

    def step(
        self, actions: Sequence[Action], action_ids: Sequence[int] | None = None
    ) -> StepResult:
        raise RuntimeError("ns-3 exited with code 1\nlast stderr line")


def test_a_crash_is_recorded_on_one_line_with_details_in_episode_json(
    tmp_path: Path, f0_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        runner, "make_backend", lambda resolved, ns3_path, pause_handler=None: CrashingBackend()
    )
    resolved = load_experiment(f0_config, ["seeds=[1]"])
    run_dir = runner.run_experiment(resolved, output_root=tmp_path)
    assert json.loads((run_dir / "manifest.json").read_text())["status"] == "failed"
    with (run_dir / SUMMARY.file).open() as fh:
        (row,) = csv.DictReader(fh)
    assert row["status"] == "error: RuntimeError: ns-3 exited with code 1"
    episode = json.loads((run_dir / "seed-0001" / "episode.json").read_text())
    assert episode["error"].endswith("last stderr line")
