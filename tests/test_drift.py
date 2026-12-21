from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from src.evaluation import drift

TRADING_DAYS = drift.TRADING_DAYS_PER_YEAR
WINDOW = drift.DEFAULT_WINDOW
MIN_PERIODS = drift.DEFAULT_MIN_PERIODS
THRESHOLD = drift.DEFAULT_SHARPE_THRESHOLD
CALENDAR_DAYS = drift.DEFAULT_CALENDAR_DAYS


def _dates(n: int, start: str = "2026-01-01") -> list[str]:
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def _canonical_sharpe(rets, periods_per_year: int = TRADING_DAYS) -> float:
    arr = np.asarray([r for r in rets if r is not None and np.isfinite(r)], dtype=float)
    if arr.size < 2:
        return 0.0
    if float(np.ptp(arr)) == 0.0:
        return 0.0
    vol = float(np.std(arr, ddof=1)) * (periods_per_year ** 0.5)
    if vol <= 0.0 or not np.isfinite(vol):
        return 0.0
    value = float(np.mean(arr)) * periods_per_year / vol
    return float(value) if np.isfinite(value) else 0.0


def test_trading_days_per_year():
    assert drift.TRADING_DAYS_PER_YEAR == 252


def test_default_window():
    assert drift.DEFAULT_WINDOW == 63


def test_default_min_periods():
    assert drift.DEFAULT_MIN_PERIODS == 20


def test_default_sharpe_threshold():
    assert drift.DEFAULT_SHARPE_THRESHOLD == 0.5


def test_default_calendar_days():
    assert drift.DEFAULT_CALENDAR_DAYS == 46


def test_annualized_sharpe_matches_independent_formula():
    rets = [0.001, 0.002, -0.0005, 0.0015, 0.0008, -0.001, 0.002]
    assert drift.annualized_sharpe(rets) == pytest.approx(_canonical_sharpe(rets))


def test_annualized_sharpe_constant_returns_zero():
    assert drift.annualized_sharpe([0.01] * 10) == 0.0


def test_annualized_sharpe_single_element_zero():
    assert drift.annualized_sharpe([0.05]) == 0.0


def test_annualized_sharpe_empty_zero():
    assert drift.annualized_sharpe([]) == 0.0


def test_annualized_sharpe_removes_non_finite():
    rets = [0.001, float("nan"), 0.002, None, 0.0015]
    assert drift.annualized_sharpe(rets) == pytest.approx(_canonical_sharpe(rets))


def test_annualized_sharpe_negative_mean_negative_value():
    rets = [-0.002 + i * 0.0001 for i in range(30)]
    value = drift.annualized_sharpe(rets)
    assert value < 0.0


def test_rolling_sharpe_series_length_matches_input():
    rets = [0.001] * 30
    dates = _dates(30)
    series = drift.rolling_sharpe_series(dates, rets)
    assert len(series) == 30


def test_rolling_sharpe_series_early_sessions_none():
    rets = [0.001] * 30
    dates = _dates(30)
    series = drift.rolling_sharpe_series(dates, rets)
    assert all(v is None for _, v in series[: MIN_PERIODS - 1])
    assert series[MIN_PERIODS - 1][1] is not None


def test_rolling_sharpe_series_date_alignment():
    rng = np.random.RandomState(5)
    rets = (rng.rand(70) - 0.5) * 0.004
    dates = _dates(70)
    series = drift.rolling_sharpe_series(dates, rets)
    assert [d for d, _ in series] == dates


def test_rolling_sharpe_series_computed_value_matches_independent():
    rng = np.random.RandomState(5)
    rets = (rng.rand(70) - 0.5) * 0.004
    dates = _dates(70)
    series = drift.rolling_sharpe_series(dates, rets, window=WINDOW, min_periods=MIN_PERIODS)
    for i in range(MIN_PERIODS - 1, len(rets)):
        window_slice = rets[max(0, i - WINDOW + 1) : i + 1]
        expected = _canonical_sharpe(window_slice)
        assert series[i][1] == pytest.approx(expected)


def test_rolling_sharpe_series_custom_window():
    rng = np.random.RandomState(3)
    rets = (rng.rand(50) - 0.5) * 0.004
    dates = _dates(50)
    series = drift.rolling_sharpe_series(dates, rets, window=10, min_periods=3)
    assert series[0][1] is None
    assert series[1][1] is None
    assert series[2][1] is not None


def test_rolling_sharpe_series_mismatched_length_raises():
    with pytest.raises(ValueError, match="equal length"):
        drift.rolling_sharpe_series(["2026-01-01", "2026-01-02"], [0.001])


def test_subthreshold_streak_all_above_zero():
    series = [("d1", 1.0), ("d2", 2.0)]
    assert drift.subthreshold_streak(series) == 0


def test_subthreshold_streak_all_below_full_length():
    series = [("d1", 0.1), ("d2", 0.2), ("d3", 0.3)]
    assert drift.subthreshold_streak(series) == 3


def test_subthreshold_streak_trailing_only():
    series = [("d1", 1.0), ("d2", 0.1), ("d3", 0.2), ("d4", 1.0), ("d5", 0.1)]
    assert drift.subthreshold_streak(series) == 1


def test_subthreshold_streak_none_breaks_streak():
    series = [("d1", 1.0), ("d2", 0.1), ("d3", None)]
    assert drift.subthreshold_streak(series) == 0


def test_subthreshold_streak_empty_zero():
    assert drift.subthreshold_streak([]) == 0


def test_subthreshold_streak_custom_threshold():
    series = [("d1", 0.6), ("d2", 0.4)]
    assert drift.subthreshold_streak(series, threshold=0.5) == 1


def test_sharpe_persistence_keys_and_counts():
    rng = np.random.RandomState(11)
    rets = (rng.rand(40) - 0.5) * 0.004
    dates = _dates(40)
    out = drift.sharpe_persistence(dates, rets)
    assert out["sessions"] == 40
    assert out["threshold"] == THRESHOLD
    assert out["window"] == WINDOW
    assert out["min_periods"] == MIN_PERIODS
    assert out["last_date"] == dates[-1]
    assert out["last_sharpe"] is not None
    assert isinstance(out["streak_days"], int)
    assert isinstance(out["series"], list)
    assert len(out["series"]) == 40


def test_sharpe_persistence_all_below_streak():
    rets = [-0.002] * 40
    dates = _dates(40)
    out = drift.sharpe_persistence(dates, rets, min_periods=5)
    assert out["streak_days"] == 36


def test_sharpe_persistence_none_returns_none():
    out = drift.sharpe_persistence([], [])
    assert out["last_date"] is None
    assert out["last_sharpe"] is None
    assert out["streak_days"] == 0


def test_subthreshold_calendar_window_empty_input():
    out = drift.subthreshold_calendar_window([], [])
    assert out["sessions_in_window"] == 0
    assert out["subthreshold_sessions"] == 0
    assert out["window_start_date"] is None
    assert out["window_end_date"] is None


def test_subthreshold_calendar_window_counts_in_window():
    dates = _dates(10, "2026-01-01")
    series = [(d, 0.1 if i < 5 else 1.0) for i, d in enumerate(dates)]
    out = drift.subthreshold_calendar_window(dates, series, calendar_days=5)
    assert out["sessions_in_window"] == 5
    assert out["window_end_date"] == "2026-01-10"
    assert out["subthreshold_sessions"] == 0


def test_subthreshold_calendar_window_mismatched_length_raises():
    series = [("a", 0.1), ("b", 0.2)]
    with pytest.raises(ValueError, match="equal length"):
        drift.subthreshold_calendar_window(["2026-01-01"], series)
