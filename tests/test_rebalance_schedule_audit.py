"""Reproducibility + provenance guard for the month-end rebalance schedule audit.

``research/rebalance_schedule_audit.py`` is deterministic (no RNG, no
wall-clock timestamp in the report) and reads only the committed raw cache and
the shared schedule source, yet ``rebalance_schedule_001.md`` had no test
comparing the committed bytes with a fresh render and no test pinning the
source provenance. The committed report had in fact gone stale on both axes:

* data-driven cells (full-sample session count / end date, full-sample
  Sharpe/PSR, raw-cache fingerprints) drifted when the raw cache grew, and
* the provenance SHA-256 pins for ``src/backtest/rebalance.py`` and
  ``src/backtest/engine.py`` no longer matched the committed files -- the
  report was committed alongside a source change without being regenerated.

A byte-identical guard is possible because the report carries no wall-clock
timestamp. The provenance test is the specific alarm that would have caught the
hash mismatch, so it is asserted directly against the committed source files.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "rebalance_schedule_001.md"
SCRIPT = "research/rebalance_schedule_audit.py"

_PINNED = {
    "src/backtest/rebalance.py": None,
    "src/backtest/engine.py": None,
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pinned_source_hashes(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for rel in _PINNED:
        m = re.search(rf"`{re.escape(rel)}`:\s*`([0-9a-f]{{64}})`", text)
        assert m is not None, f"no pinned SHA-256 found for {rel}"
        out[rel] = m.group(1)
    return out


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
        "the committed rebalance_schedule_001 report is not reproduced "
        "byte-identically by a fresh run: it is stale and must be regenerated "
        "and re-committed"
    )


def test_report_source_hashes_match_committed_source():
    text = REPORT.read_text()
    pinned = _pinned_source_hashes(text)
    for rel, pinned_hash in pinned.items():
        actual = _sha256_file(REPO / rel)
        assert pinned_hash == actual, (
            f"the report pins {rel} at {pinned_hash} but the committed file is "
            f"{actual}: the report provenance is stale and must be regenerated"
        )


def test_guard_detects_a_mutated_source_hash():
    # Non-vacuity: the provenance guard above must fail if the pinned hash is
    # corrupted. A stale report produced from a different source revision would
    # carry a different hash, so a mutation of that cell must be visible.
    text = REPORT.read_text()
    pinned = _pinned_source_hashes(text)
    rel = "src/backtest/rebalance.py"
    real = pinned[rel]
    mutated = text.replace(real, "0" * 64, 1)
    assert mutated != text
    assert _pinned_source_hashes(mutated)[rel] != _sha256_file(REPO / rel)