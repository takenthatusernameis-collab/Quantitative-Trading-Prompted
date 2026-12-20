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


def test_build_report_mismatched_dates_returns_raises_valueerror() -> None:
    """Inconsistent date/return lengths raise ValueError instead of silent drift."""
    state = {
        "cumulative_dates": ["2026-01-01", "2026-01-02"],
        "cumulative_returns": [0.001],
        "drift_flags": {},
    }
    with pytest.raises(ValueError, match="inconsistent"):
        dpr.build_report(state, threshold=THRESHOLD)


def test_build_report_series_tail_capped_at_ten() -> None:
    """series_tail never exceeds the last 10 evaluated sessions."""
    rng = np.random.default_rng(7)
    dates = _dates(70)
    returns = list(rng.normal(0.0, 0.01, 70))
    state = {
        "run_history": [
            {"date": dates[i], "nav": 100000.0, "daily_return": returns[i],
             "turnover": 0.01, "regime_exposure": 1.0}
            for i in range(70)
        ],
        "drift_flags": {},
        "cumulative_dates": dates,
        "cumulative_returns": returns,
        "last_run_date": dates[-1],
    }
    report = dpr.build_report(state, threshold=THRESHOLD)
    assert len(report["series_tail"]) <= 10


def test_build_report_nan_returns_degenerate() -> None:
    """All-NaN returns yield a None Sharpe and a zero streak."""
    dates = _dates(70)
    state = {
        "run_history": [
            {"date": dates[i], "nav": 100000.0, "daily_return": float("nan"),
             "turnover": 0.01, "regime_exposure": 1.0}
            for i in range(70)
        ],
        "drift_flags": {},
        "cumulative_dates": dates,
        "cumulative_returns": [float("nan")] * 70,
        "last_run_date": dates[-1],
    }
    report = dpr.build_report(state, threshold=THRESHOLD)
    assert report["last_sharpe"] == 0.0
    # Every evaluated session is subthreshold (0.0 < threshold), so the streak
    # spans all evaluated sessions; the report does not crash on NaN input.
    assert report["streak_days"] == report["evaluated_sessions"] > 0


def test_build_report_none_state_path_uses_default() -> None:
    """state_path=None falls back to the committed state path for provenance."""
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD, state_path=None)
    assert report["provenance"]["paper_trading_state_sha256"] is not None
    assert len(report["provenance"]["paper_trading_state_sha256"]) == 64


def test_update_rolling_report_rewrites_when_state_hash_changes(tmp_path: Path) -> None:
    """A changed state sha256 causes the provenance block to be rewritten."""
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD)
    report_path = tmp_path / "rolling.md"
    report_path.write_text("# Rolling Report\n\npre-existing\n")
    first = dpr.update_rolling_report(report, report_path=report_path)
    assert first is True
    before = report_path.read_text()
    report2 = dict(report)
    prov2 = dict(report["provenance"])
    prov2["paper_trading_state_sha256"] = "deadbeef" * 8
    report2["provenance"] = prov2
    second = dpr.update_rolling_report(report2, report_path=report_path)
    assert second is True
    after = report_path.read_text()
    assert after != before
    assert "deadbeefdeadbeef" in after


def test_update_rolling_report_preserves_git_sha_when_state_unchanged(tmp_path: Path) -> None:
    """When the state hash is unchanged, the existing git_sha is kept, not replaced."""
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD)
    report_path = tmp_path / "rolling.md"
    report_path.write_text("# Rolling Report\n\npre-existing\n")
    first = dpr.update_rolling_report(report, report_path=report_path)
    assert first is True
    before = report_path.read_text()
    report2 = dict(report)
    prov2 = dict(report["provenance"])
    prov2["git_sha"] = "different-sha-that-must-not-appear"
    report2["provenance"] = prov2
    second = dpr.update_rolling_report(report2, report_path=report_path)
    assert second is False
    after = report_path.read_text()
    assert after == before
    assert "different-sha-that-must-not-appear" not in after


def test_get_provenance_returns_expected_keys() -> None:
    """get_provenance returns git_sha, state hash, and config hashes."""
    prov = dpr.get_provenance(REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml")
    assert set(prov) == {"git_sha", "paper_trading_state_sha256", "config"}
    assert isinstance(prov["paper_trading_state_sha256"], str)
    assert len(prov["paper_trading_state_sha256"]) == 64


def test_sha256_file_missing_path_returns_none(tmp_path: Path) -> None:
    """_sha256_file returns None for a missing file instead of raising."""
    assert dpr._sha256_file(tmp_path / "does_not_exist.bin") is None


def test_get_git_sha_subprocess_failure_returns_none(monkeypatch) -> None:
    """_get_git_sha returns None when git rev-parse fails."""

    class FakeResult:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(dpr.subprocess, "run", lambda *a, **k: FakeResult())
    assert dpr._get_git_sha() is None


def test_print_report_emits_expected_lines(capsys) -> None:
    """print_report writes the drift-persistence summary to stdout."""
    state = _negative_state()
    report = dpr.build_report(state, threshold=THRESHOLD)
    dpr.print_report(report)
    out = capsys.readouterr().out
    assert "low_rolling_sharpe drift-flag persistence" in out
    assert "persistence (consecutive trading days below threshold):" in out
    assert "stored == recomputed:" in out


def test_main_returns_zero_when_stored_matches(monkeypatch) -> None:
    """main returns 0 when the stored flag matches the recomputed Sharpe."""
    fake_report = {"stored_matches_recomputed": True}
    monkeypatch.setattr(dpr, "build_report", lambda *a, **k: fake_report)
    monkeypatch.setattr(dpr, "update_rolling_report", lambda *a, **k: False)
    monkeypatch.setattr(dpr, "print_report", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["drift_persistence_report.py"])
    assert dpr.main() == 0


def test_main_returns_one_when_stored_mismatch(monkeypatch) -> None:
    """main returns 1 when the stored flag does not match the recomputed Sharpe."""
    fake_report = {"stored_matches_recomputed": False}
    monkeypatch.setattr(dpr, "build_report", lambda *a, **k: fake_report)
    monkeypatch.setattr(dpr, "update_rolling_report", lambda *a, **k: False)
    monkeypatch.setattr(dpr, "print_report", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["drift_persistence_report.py"])
    assert dpr.main() == 1
