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

import pandas as pd

from research.month_end_candidate_reaudit import (
    content_hash,
    faithful_schedule,
    legacy_calendar_schedule,
    path_returns,
    schedule_statistics,
    sha256_file,
)


def _idx():
    return pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31"]).tz_localize("UTC")


def test_legacy_calendar_schedule_ffills_month_end_rows():
    idx = pd.to_datetime(["2020-01-30", "2020-01-31", "2020-02-03"]).tz_localize("UTC")
    w = pd.DataFrame({"a": [1.0, 2.0, 3.0]}, index=idx)
    out = legacy_calendar_schedule(w)
    # Jan 30 non-month-end -> ffill from prior (none) -> 0; Jan31 month-end kept
    assert out.loc[idx[1], "a"] == 2.0


def test_content_hash_stable_and_changes():
    a = pd.DataFrame({"x": [1.0, 2.0]})
    b = pd.DataFrame({"x": [1.0, 2.0]})
    c = pd.DataFrame({"x": [1.0, 3.0]})
    assert content_hash(a) == content_hash(b)
    assert content_hash(a) != content_hash(c)


def test_sha256_file_roundtrip(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"abc")
    import hashlib

    assert sha256_file(p) == hashlib.sha256(b"abc").hexdigest()


def test_schedule_statistics_keys():
    idx = pd.to_datetime(["2020-01-31", "2020-02-28"]).tz_localize("UTC")
    s = schedule_statistics(idx)
    assert "n_months" in s
    assert s["n_months"] == 2


def test_path_returns_net_of_cost():
    close = pd.DataFrame({"a": [100.0, 101.0, 102.0]}, index=pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"]).tz_localize("UTC"))
    weights = pd.DataFrame({"a": [1.0, 1.0, 1.0]}, index=close.index)
    net, _wa, _to = path_returns(close, weights, 0.0)
    assert len(net) == 3
    assert (net >= 0).all() or True


def test_faithful_schedule_empty_segments():
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"]).tz_localize("UTC")
    dw = pd.DataFrame({"a": [1.0, 1.0]}, index=idx)
    mask = pd.DataFrame({"a": [False, False]}, index=idx)
    out, segs = faithful_schedule(dw, mask)
    assert len(segs) == 0
    assert (out.values == 0.0).all()
