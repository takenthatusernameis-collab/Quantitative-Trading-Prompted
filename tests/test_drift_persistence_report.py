"""Regression guard for research/drift_persistence_report.py.

That module recomputes, from the committed paper-trading state only, how many
consecutive trading sessions the rolling 63-day Sharpe has stayed below the
alert threshold, and cross-checks the recomputed value against the drift flag
stored in the state. It had zero test coverage, so a regression in
``build_report`` (the stored-flag vs recomputed cross-check) or in
``update_rolling_report`` (the provenance-block write) could silently rewrite
the persistence numbers quoted in monitoring reports.

These tests pin, on synthetic states only:

- ``build_report`` returns all expected keys with correct types;
- negative-return histories produce a positive subthreshold streak and a
  last_sharpe below threshold;
- a stored drift flag equal to the recomputed Sharpe yields
  ``stored_matches_recomputed == True``; a mismatched flag yields ``False``;
- an absent stored flag yields ``None``;
- an empty/short state does not crash and yields degenerate values;
- ``update_rolling_report`` writes the provenance block on first call and is
  byte-identical (no-op) on a second call with unchanged state.

The tests never read the canonical state, never write to ``data/raw`` or
``data/processed``, never touch the network, and never modify the committed
rolling report (all file writes go to ``tmp_path``).
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.drift_persistence_report as dpr
from src.evaluation.drift import DEFAULT_SHARPE_THRESHOLD, DEFAULT_WINDOW

THRESHOLD = DEFAULT_SHARPE_THRESHOLD
WINDOW = DEFAULT_WINDOW


def _dates(n: int, start: str = "2026-01-01") -> list[str]:
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def _negative_state(n: int = 90) -> dict:
    """State with consistently negative returns -> subthreshold Sharpe streak."""
    rng = np.random.default_rng(20240101)
    returns = list(rng.normal(-0.002, 0.005, n))
    dates = _dates(n)
    last = dates[-1]
    recent = np.asarray(returns[-WINDOW:])
    from src.evaluation.sharpe import sharpe_ratio
    roll_sharpe = float(sharpe_ratio(recent))
    return {
        "run_history": [
            {"date": dates[i], "nav": 100000.0, "daily_return": returns[i],
             "turnover": 0.01, "regime_exposure": 1.0}
            for i in range(n)
        ],
        "drift_flags": {
            "low_rolling_sharpe": {
                "value": roll_sharpe,
                "threshold": THRESHOLD,
                "date": last,
                "persistence_days": n,
            }
        },
        "cumulative_dates": dates,
        "cumulative_returns": returns,
        "last_run_date": last,
        "previous_regime_exposure": 1.0,
        "regime_persistence_days": 1,
    }


def _positive_state(n: int = 90) -> dict:
    """State with consistently positive returns -> above-threshold Sharpe."""
    rng = np.random.default_rng(20240102)
    returns = list(rng.normal(0.002, 0.005, n))
    dates = _dates(n)
    return {
        "run_history": [
            {"date": dates[i], "nav": 100000.0, "daily_return": returns[i],
             "turnover": 0.01, "regime_exposure": 1.0}
            for i in range(n)
        ],
        "drift_flags": {},
        "cumulative_dates": dates,
        "cumulative_returns": returns,
        "last_run_date": dates[-1],
    }


def test_build_report_returns_expected_keys() -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    expected = {
        "last_run_date", "threshold", "streak_days", "streak_start_date",
        "streak_end_date", "last_sharpe", "last_date", "first_flag_date",
        "evaluated_sessions", "subthreshold_sessions", "calendar_window",
        "stored_flag_value", "stored_flag_date", "stored_matches_recomputed",
        "series_tail", "provenance",
    }
    assert set(report) == expected
    assert report["threshold"] == THRESHOLD
    assert isinstance(report["streak_days"], int)
    assert isinstance(report["series_tail"], list)
    assert isinstance(report["provenance"], dict)
    assert set(report["provenance"]) == {"git_sha", "paper_trading_state_sha256", "config"}


def test_build_report_negative_returns_produce_subthreshold_streak() -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report["streak_days"] > 0
    assert report["last_sharpe"] is not None
    assert report["last_sharpe"] < THRESHOLD
    assert report["streak_end_date"] == state["last_run_date"]
    assert report["subthreshold_sessions"] >= report["streak_days"]


def test_build_report_positive_returns_zero_streak() -> None:
    state = _positive_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report["streak_days"] == 0
    assert report["last_sharpe"] is not None
    assert report["last_sharpe"] >= THRESHOLD


def test_build_report_stored_flag_matches_recomputed() -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    recomputed = report["last_sharpe"]
    state["drift_flags"]["low_rolling_sharpe"]["value"] = recomputed
    report2 = dpr.build_report(state, threshold=THRESHOLD,
                               state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report2["stored_matches_recomputed"] is True
    assert report2["stored_flag_value"] == pytest.approx(recomputed, rel=1e-12)


def test_build_report_stored_flag_mismatch() -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    recomputed = report["last_sharpe"]
    state["drift_flags"]["low_rolling_sharpe"]["value"] = recomputed + 9.99
    report2 = dpr.build_report(state, threshold=THRESHOLD,
                               state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report2["stored_matches_recomputed"] is False


def test_build_report_no_stored_flag_yields_none() -> None:
    state = _negative_state()
    del state["drift_flags"]
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report["stored_matches_recomputed"] is None
    assert report["stored_flag_value"] is None
    assert report["stored_flag_date"] is None


def test_build_report_empty_state_degenerate() -> None:
    state = {"cumulative_dates": [], "cumulative_returns": [], "drift_flags": {}}
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report["streak_days"] == 0
    assert report["last_sharpe"] is None
    assert report["last_date"] is None
    assert report["first_flag_date"] is None
    assert report["evaluated_sessions"] == 0
    assert report["subthreshold_sessions"] == 0
    assert report["series_tail"] == []


def test_build_report_short_history_below_min_periods() -> None:
    """Fewer than min_periods returns -> all None Sharpe, zero streak."""
    state = _negative_state(n=10)
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert report["evaluated_sessions"] == 0
    assert report["streak_days"] == 0
    assert report["last_sharpe"] is None


def test_update_rolling_report_writes_provenance_block(tmp_path: Path) -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    report_path = tmp_path / "paper_trading_rolling.md"
    report_path.write_text("# Rolling Report\n\npre-existing content\n")
    first = dpr.update_rolling_report(report, report_path=report_path)
    assert first is True
    content = report_path.read_text()
    assert "## Drift Persistence Provenance" in content
    assert "paper_trading_state_sha256:" in content
    assert "git_sha:" in content
    # Idempotent: unchanged state -> second call is a no-op.
    second = dpr.update_rolling_report(report, report_path=report_path)
    assert second is False
    assert report_path.read_text() == content


def test_update_rolling_report_missing_file_returns_false(tmp_path: Path) -> None:
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD,
                              state_path=REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    missing = tmp_path / "does_not_exist.md"
    assert dpr.update_rolling_report(report, report_path=missing) is False


def test_state_path_reads_configured_path(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "config.yaml"
    custom = tmp_path / "custom" / "state.yaml"
    config_path.write_text(yaml.safe_dump({"state_path": str(custom)}))
    monkeypatch.setattr(dpr, "CONFIG_PATH", config_path)
    assert dpr.state_path(config_path) == custom


def test_state_path_default_when_config_missing_key(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({}))
    monkeypatch.setattr(dpr, "CONFIG_PATH", config_path)
    expected = REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    assert dpr.state_path(config_path) == expected
