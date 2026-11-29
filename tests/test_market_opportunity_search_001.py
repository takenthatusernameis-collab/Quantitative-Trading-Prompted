"""Reproducibility guard for the market-opportunity search artifacts.

The committed ``research/reports/market_opportunity_search_001.md`` and
``research/experiments/market_opportunity_search_001.md`` embed a data-driven
cell -- the ``data/`` file count rendered from ``len(fingerprint(data))`` --
that goes stale whenever the controller appends cache files without a cycle
regenerating this report. The module has no other test comparing the committed
bytes with a fresh render, so a stale count would survive every check (the same
latent class as the candidate_shortlist_934, common_inception and tsmomentum
sibling guards).

This guard is read-only on ``data/`` and ``config/``: the default run rewrites
both artifacts, which are snapshotted and restored so the tree is left
byte-identical.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.market_opportunity_search_001 import (
    OUT_EXP,
    OUT_REPORT,
)


def test_artifacts_exist():
    assert OUT_REPORT.is_file(), OUT_REPORT
    assert OUT_EXP.is_file(), OUT_EXP


def test_committed_artifacts_are_reproducible_from_a_fresh_run():
    """Committed report/experiment must equal what a fresh run renders."""
    committed_exp = OUT_EXP.read_bytes()
    committed_report = OUT_REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, "research/market_opportunity_search_001.py"],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh_exp = OUT_EXP.read_bytes()
        fresh_report = OUT_REPORT.read_bytes()
    finally:
        OUT_EXP.write_bytes(committed_exp)
        OUT_REPORT.write_bytes(committed_report)
    assert fresh_exp == committed_exp, (
        "the committed market_opportunity_search experiment record is not "
        "reproduced byte-identically by a fresh run: it is stale (e.g. the "
        "data/ file count moved) and must be regenerated and re-committed"
    )
    assert fresh_report == committed_report, (
        "the committed market_opportunity_search report is not reproduced "
        "byte-identically by a fresh run: it is stale (e.g. the data/ file "
        "count moved) and must be regenerated and re-committed"
    )