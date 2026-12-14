"""Guards for the record-level point-in-time regime-exposure counterfactual.

``research/regime_lag_record_counterfactual_001.py`` writes the committed report
``research/reports/regime_lag_record_counterfactual_001.md`` and had *no* test
coverage -- its own section 6 references a
``tests/test_regime_lag_record_counterfactual_001.py`` that did not exist. That
left the report's two load-bearing, cache-independent claims unguarded:

* the exposure-flip census (which record sessions could only be decided using
  their own close), recomputed here from the committed state alone -- so a stale
  committed report (e.g. after the mutating 479 -> 480 extend) fails closed;
* the trailing reproducible-window / path-stats logic, pinned on synthetic
  series so a regression in the algorithm cannot silently corrupt the report.

The report embeds a wall-clock ``*Generated:*`` timestamp, so a byte-identical
re-render guard is impossible; the committed-report guard therefore recomputes
the flip census from the committed state (a pure, simulation-free function) and
compares it to the committed report. The guard is read-only: it never writes the
report, never touches ``data/raw`` and never mutates the state.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research import regime_lag_record_counterfactual_001 as rlag

STATE_PATH = REPO / "data" / "processed" / "paper_trading_state.yaml"
REPORT_PATH = REPO / "research" / "reports" / "regime_lag_record_counterfactual_001.md"


# --------------------------------------------------------------------------- #
# Pure-logic guards (synthetic, deterministic, no simulation / no network).
# --------------------------------------------------------------------------- #
def _record(exposures: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=len(exposures), freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "date": [d.date().isoformat() for d in idx],
            "regime_exposure": exposures,
        },
        index=idx,
    )


def test_exposure_flips_synthetic() -> None:
    """Only sessions whose exposure differs from the previous session flip."""
    record = _record([1.0, 1.0, 0.0, 0.0, 1.0, 1.0])
    flips = rlag.exposure_flips(record)

    assert list(flips["regime_exposure"]) == [0.0, 1.0]
    assert list(flips["previous_exposure"]) == [1.0, 0.0]
    assert [d.date().isoformat() for d in flips.index] == [
        "2025-01-03",
        "2025-01-05",
    ]


def test_reproducible_window_trailing_run() -> None:
    """A mismatched prefix is excluded; the trailing exact run is returned."""
    idx = pd.date_range("2025-01-01", periods=6, freq="D", tz="UTC")
    record = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05, 0.06], index=idx)
    engine = record.copy()
    engine.iloc[:2] = 0.99  # prefix does not reproduce
    info = rlag.reproducible_window(record, engine, min_sessions=3)

    assert info["n_window"] == 4
    assert info["n_excluded_prefix"] == 2
    assert info["window"][0] == idx[2]
    assert info["window"][-1] == idx[-1]


def test_reproducible_window_fails_closed_on_last_mismatch() -> None:
    """If the most recent common session does not reproduce, fail closed."""
    idx = pd.date_range("2025-01-01", periods=4, freq="D", tz="UTC")
    record = pd.Series([0.01, 0.02, 0.03, 0.04], index=idx)
    engine = record.copy()
    engine.iloc[-1] = 0.99
    with pytest.raises(ValueError, match="most recent common session"):
        rlag.reproducible_window(record, engine, min_sessions=2)


def test_reproducible_window_min_sessions() -> None:
    """A trailing exact run shorter than the minimum is rejected."""
    idx = pd.date_range("2025-01-01", periods=5, freq="D", tz="UTC")
    record = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05], index=idx)
    engine = record.copy()
    engine.iloc[:4] = 0.99  # only the final session reproduces
    with pytest.raises(ValueError, match="reproducible trailing window"):
        rlag.reproducible_window(record, engine, min_sessions=3)


def test_path_stats_known_series() -> None:
    """NAV, total return and max drawdown on a hand-checked return path."""
    returns = pd.Series([0.10, -0.05, 0.20])
    stats = rlag.path_stats(returns, initial_nav=100000.0)

    cumulative = 1.10 * 0.95 * 1.20
    assert stats["n_sessions"] == 3
    assert stats["nav"] == pytest.approx(100000.0 * cumulative)
    assert stats["total_return"] == pytest.approx(cumulative - 1.0)
    # running max drawdown is the trough 0.95*1.10 relative to the 1.10 peak.
    assert stats["max_drawdown"] == pytest.approx(0.95 - 1.0)


def test_min_rolling_sharpe_short_series_is_nan() -> None:
    """A series shorter than the rolling window has no defined minimum."""
    returns = pd.Series([0.01] * 10)
    assert np.isnan(rlag.min_rolling_sharpe(returns, window=63))


# --------------------------------------------------------------------------- #
# Committed-report staleness / consistency guard (state + report only).
# --------------------------------------------------------------------------- #
_FLIP_ROW = re.compile(r"^\| (\d{4}-\d{2}-\d{2}) \| (\d+) \| (\d+) \|$", re.MULTILINE)


def _parse_report(text: str) -> dict:
    record_sessions = int(
        re.search(r"\| Record sessions \| (\d+) \|", text).group(1)
    )
    common = int(re.search(r"\| Common sessions \| (\d+) \|", text).group(1))
    n_window = int(
        re.search(r"\| Reproducible trailing window \| .*?\((\d+) sessions\) \|", text).group(1)
    )
    flip_out_of = int(
        re.search(r"The record has (\d+) such sessions out of\s+(\d+):", text).group(2)
    )
    flip_count = int(
        re.search(r"The record has (\d+) such sessions out of\s+(\d+):", text).group(1)
    )
    zero_exposure = int(re.search(r"All (\d+) zero-exposure record sessions", text).group(1))

    section4 = re.search(r"## 4\..*?\n(.*?)(?:\n## 5\.|\Z)", text, re.DOTALL)
    assert section4 is not None, "report is missing the section 4 flip census"
    flips = [
        (m.group(1), int(m.group(2)), int(m.group(3)))
        for m in _FLIP_ROW.finditer(section4.group(1))
    ]
    return {
        "record_sessions": record_sessions,
        "common": common,
        "n_window": n_window,
        "flip_count": flip_count,
        "flip_out_of": flip_out_of,
        "zero_exposure": zero_exposure,
        "flips": flips,
    }


def _assert_report_consistent(text: str) -> None:
    record = rlag.load_record(STATE_PATH)
    flips = rlag.exposure_flips(record)
    parsed = _parse_report(text)

    assert parsed["record_sessions"] == len(record), (
        f"Record sessions is stale: report={parsed['record_sessions']} "
        f"state={len(record)}"
    )
    assert parsed["flip_out_of"] == len(record), (
        f"flip-census denominator is stale: report={parsed['flip_out_of']} "
        f"state={len(record)}"
    )
    assert parsed["flip_count"] == len(flips), (
        f"flip count is stale: report={parsed['flip_count']} state={len(flips)}"
    )
    assert parsed["zero_exposure"] == int((record["regime_exposure"] == 0.0).sum()), (
        "zero-exposure census is stale"
    )

    expected = [
        (d.date().isoformat(), int(r["previous_exposure"]), int(r["regime_exposure"]))
        for d, r in flips.iterrows()
    ]
    assert parsed["flips"] == expected, (
        f"flip table is stale:\nreport={parsed['flips']}\nstate={expected}"
    )


def test_committed_report_matches_committed_state() -> None:
    """The committed report's flip census must match the committed state."""
    _assert_report_consistent(REPORT_PATH.read_text())


def test_guard_detects_stale_record_count() -> None:
    """Non-vacuity: a stale Record sessions cell must fail closed."""
    text = REPORT_PATH.read_text()
    n_sessions = len(rlag.load_record(STATE_PATH))
    stale = text.replace(
        f"| Record sessions | {n_sessions} |", f"| Record sessions | {n_sessions - 1} |"
    )
    assert stale != text
    with pytest.raises(AssertionError, match="Record sessions"):
        _assert_report_consistent(stale)


def test_guard_detects_mutated_flip_row() -> None:
    """Non-vacuity: a mutated flip date in the census table must fail closed."""
    text = REPORT_PATH.read_text()
    stale = text.replace("| 2025-03-10 | 1 | 0 |", "| 2025-03-11 | 1 | 0 |")
    assert stale != text
    with pytest.raises(AssertionError, match="flip table"):
        _assert_report_consistent(stale)