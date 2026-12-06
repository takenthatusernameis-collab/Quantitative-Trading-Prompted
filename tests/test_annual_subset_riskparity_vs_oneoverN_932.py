"""Reproducibility guard for the Cycle 932 annual-subset significance report.

``research/annual_subset_riskparity_vs_oneoverN_932.py`` is deterministic (fixed
bootstrap seed 20240101, no RNG, no wall-clock timestamp in the report) and
read-only with respect to ``data/`` and ``config/`` (it fingerprints both before
and after and raises if either changes), yet
``annual_subset_riskparity_vs_oneoverN_932.md`` had no test comparing the
committed bytes with a fresh render. The report embeds data-driven cells (the
fold count, the riskparity_001 excess over 1/N, the moving-block bootstrap CIs
and the per-fold Sharpe table) that go stale whenever the shared comparison
inputs, a candidate config or the cost model change without the report being
regenerated -- the inv-363 stale-report class. A byte-identical guard is possible
here because the report carries no wall-clock timestamp.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "annual_subset_riskparity_vs_oneoverN_932.md"
SCRIPT = "research/annual_subset_riskparity_vs_oneoverN_932.py"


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
        "the committed annual_subset_riskparity_vs_oneoverN_932 report is not "
        "reproduced byte-identically by a fresh run: it is stale and must be "
        "regenerated and re-committed"
    )


def test_guard_detects_a_mutated_data_cell():
    # Non-vacuity: the report embeds the data-driven riskparity_001 excess over
    # 1/N (0.038820) and its 2000-draw 95% CI ([-0.001639, 0.082736]). A stale
    # report produced from different comparison inputs would carry different
    # values, so a mutation of that cell must be visible to the byte-equality
    # guard above.
    committed = REPORT.read_text()
    assert "0.038820" in committed
    assert "[-0.001639, 0.082736]" in committed
    mutated = committed.replace("0.038820", "0.999999", 1)
    assert mutated != committed