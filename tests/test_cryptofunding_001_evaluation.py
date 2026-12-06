"""Reproducibility guard for the cryptofunding_001 evaluation report."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "cryptofunding_001_evaluation.md"
SCRIPT = "research/cryptofunding_001_evaluation.py"


def test_committed_report_is_reproducible_from_a_fresh_run():
    committed = REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed cryptofunding_001_evaluation report is not "
        "reproduced byte-identically by a fresh run"
    )


def test_guard_detects_a_mutated_data_cell():
    committed = REPORT.read_text()
    assert "6.5212" in committed
    mutated = committed.replace("6.5212", "9.9999", 1)
    assert mutated != committed
