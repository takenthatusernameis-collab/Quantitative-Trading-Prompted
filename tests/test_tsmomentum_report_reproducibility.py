"""Regression guard: the committed tsmomentum report and experiment record must
be byte-identical to a fresh regeneration from the committed cache and state.

The generator is read-only with respect to ``data/`` and ``config/`` and writes
only to the paths passed via ``--report-out``/``--experiment-out``. This test
runs it into a temporary directory and compares both artifacts with the
committed copies, so a report or record cannot drift without a deliberate
regeneration commit. If the committed paper-trading state advances, the test
fails by design until the artifacts are regenerated and committed together.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "research" / "tsmomentum_same_session_vol_correction.py"
REPORT = REPO_ROOT / "research/reports/tsmomentum_same_session_vol_correction_001.md"
EXPERIMENT = REPO_ROOT / "research/experiments/tsmomentum_same_session_vol_correction_001.md"


def test_committed_tsmomentum_report_and_record_are_reproducible(tmp_path: Path) -> None:
    report_out = tmp_path / "report.md"
    experiment_out = tmp_path / "experiment.md"
    proc = subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--report-out",
            str(report_out),
            "--experiment-out",
            str(experiment_out),
        ],
        check=False,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert proc.returncode == 0, (
        f"generator failed (exit {proc.returncode})\n"
        f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
    )
    assert "OVERALL: PASS" in proc.stdout
    assert report_out.read_bytes() == REPORT.read_bytes(), (
        "committed report is not byte-identical to a fresh regeneration; "
        "regenerate and commit both artifacts together"
    )
    assert experiment_out.read_bytes() == EXPERIMENT.read_bytes(), (
        "committed experiment record is not byte-identical to a fresh "
        "regeneration; regenerate and commit both artifacts together"
    )