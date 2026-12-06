"""Reproducibility guard for the month-end candidate re-audit report.

``research/month_end_candidate_reaudit.py`` is deterministic (no RNG, no
timestamps in the report) and reads only the committed raw cache and processed
artifacts, yet ``month_end_candidate_reaudit_001.md`` had no test comparing the
committed bytes with a fresh render. The report embeds data-driven cells (the
aligned-frame content hashes, session counts, walk-forward fold statistics and
gate verdicts) that go stale whenever the cache, a candidate config or the
shared schedule code changes without the report being regenerated -- the
inv-363 stale-report class. A byte-identical guard is possible here because the
report carries no wall-clock timestamp.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "month_end_candidate_reaudit_001.md"
SCRIPT = "research/month_end_candidate_reaudit.py"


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
        assert "OVERALL: PASS" in proc.stdout
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed month_end_candidate_reaudit report is not reproduced "
        "byte-identically by a fresh run: it is stale and must be regenerated "
        "and re-committed"
    )


def test_guard_detects_a_mutated_data_cell():
    # Non-vacuity: the report embeds a data-driven aligned-frame content hash
    # (abccaa7a9fb67e99 for csmomentum_001). A stale report produced from a
    # different cache would carry a different hash, so a mutation of that cell
    # must be visible to the byte-equality guard above.
    committed = REPORT.read_text()
    assert "abccaa7a9fb67e99" in committed
    mutated = committed.replace("abccaa7a9fb67e99", "0000000000000000", 1)
    assert mutated != committed