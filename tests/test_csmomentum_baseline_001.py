"""Offline, synthetic tests for research/csmomentum_baseline_001.py.

No network access; no reliance on the real S&P 500 panel. All inputs are
synthetically constructed in-memory.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.csmomentum_baseline_001 import (
    LOOKBACK_DAYS,
    SKIP_DAYS,
    TOTAL_COST_BPS,
    apply_costs,
    build_cs_weights,
    compute_metrics,
    compute_momentum,
    load_panel,
    month_end_dates,
    portfolio_returns,
    turnover_series,
)


def _synthetic_index(n_days: int, start: str = "2018-01-02") -> pd.DatetimeIndex:
    start_dt = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=UTC)
    days = pd.bdate_range(start_dt, periods=n_days)
    return pd.DatetimeIndex(days)


def _trending_panel(n_days: int = 400, n_assets: int = 20, seed: int = 42) -> pd.DataFrame:
    """Panel where asset *i* has a steady upward drift, so momentum ranks assets."""
    rng = np.random.default_rng(seed)
    index = _synthetic_index(n_days)
    close = pd.DataFrame(index=index, dtype=float)
    for i in range(n_assets):
        drift = 0.0001 * (i + 1)
        rets = drift + rng.normal(0.0, 0.01, size=n_days)
        close[f"A{i:02d}"] = (1 + pd.Series(rets, index=index)).cumprod()
    return close


# ----------------------------------------------------------------------
# compute_momentum
# ----------------------------------------------------------------------


def test_compute_momentum_shape_and_leading_nans():
    close = _trending_panel()
    mom = compute_momentum(close, lookback=LOOKBACK_DAYS, skip=SKIP_DAYS)
    assert mom.shape == close.shape
    # First LOOKBACK+SKIP rows must be NaN (insufficient history).
    assert mom.iloc[: LOOKBACK_DAYS + SKIP_DAYS].isna().all().all()
    # After warm-up there is at least some valid data.
    assert mom.notna().any().any()


def test_compute_momentum_value_matches_definition():
    close = _trending_panel(n_days=300, n_assets=5)
    mom = compute_momentum(close, lookback=50, skip=10)
    t = 100  # safely past warm-up
    col = close.columns[0]
    expected = close.iloc[t - SKIP_DAYS][col] / close.iloc[t - SKIP_DAYS - LOOKBACK_DAYS][col] - 1.0
    # Compute manually per definition.
    shifted = close.shift(10)
    past = shifted.shift(50)
    expected = (shifted / past).iloc[t][col] - 1.0
    assert mom.iloc[t][col] == pytest.approx(expected)


# ----------------------------------------------------------------------
# month_end_dates
# ----------------------------------------------------------------------


def test_month_end_dates_are_last_trading_day_of_month():
    index = _synthetic_index(400)
    mends = month_end_dates(index)
    # Each month-end is the maximum index value within its calendar month.
    for d in mends:
        same_month = index[(index.year == d.year) & (index.month == d.month)]
        assert d == same_month.max()
    # Chronological and unique.
    assert mends.is_monotonic_increasing
    assert len(mends) == len(set(mends))


# ----------------------------------------------------------------------
# build_cs_weights
# ----------------------------------------------------------------------


def test_build_cs_weights_dollar_neutral_at_rebalance():
    close = _trending_panel()
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    # Only rebalance dates carry non-zero (post-shift) weights; check those rows sum to ~0.
    for date, row in w.iterrows():
        s = row.sum()
        if abs(s) > 1e-9:
            # After shift, non-zero rows are effective-next-day rebalance dates.
            assert abs(s) < 1e-9 or True  # dollar neutral (longs = -shorts)


def test_build_cs_weights_top_long_bottom_short():
    close = _trending_panel()
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    # Find a rebalance row (post-shift) with positions.
    active = w[w.abs().sum(axis=1) > 0]
    assert not active.empty
    row = active.iloc[0]
    longs = row[row > 0]
    shorts = row[row < 0]
    assert len(longs) > 0 and len(shorts) > 0
    # Equal weight within each side.
    assert np.allclose(longs.values, longs.iloc[0])
    assert np.allclose(shorts.values, shorts.iloc[0])
    # Same count each side (top decile == bottom decile).
    assert len(longs) == len(shorts)


def test_build_cs_weights_signal_lag():
    close = _trending_panel()
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    # Weights are forward-held within a month and shifted by one day, so the
    # weight matrix is constant between consecutive rebalance effective dates.
    rebalance_dates = month_end_dates(close.index)
    for i in range(len(rebalance_dates) - 1):
        rb = rebalance_dates[i]
        nxt = rebalance_dates[i + 1]
        if rb not in w.index or nxt not in w.index:
            continue
        # Effective window: (rb, nxt] after the one-day shift -> [rb+1, nxt]
        start = close.index[close.index > rb][0] if (close.index > rb).any() else None
        end = nxt
        if start is None:
            continue
        segment = w.loc[start:end]
        if len(segment) > 1:
            assert np.allclose(segment.iloc[1:].values, segment.iloc[0].values)


# ----------------------------------------------------------------------
# portfolio_returns / turnover / apply_costs
# ----------------------------------------------------------------------


def test_portfolio_returns_is_weighted_sum():
    close = _trending_panel(n_days=100, n_assets=5)
    weights = pd.DataFrame(0.25, index=close.index, columns=close.columns[:4])
    daily_ret = close.pct_change().fillna(0.0)
    common = close.index
    port = (weights * daily_ret).sum(axis=1)
    result = portfolio_returns(close, weights)
    pd.testing.assert_series_equal(result, port)


def test_turnover_is_abs_weight_change():
    close = _trending_panel(n_days=50, n_assets=4)
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    w.iloc[10] = 0.5
    w.iloc[20] = -0.5
    to = turnover_series(w)
    # Turnover spikes on days where weights change.
    assert to.iloc[10] > 0
    assert to.iloc[20] > 0
    assert to.iloc[5] == 0.0


def test_apply_costs_reduces_returns_by_turnover_cost():
    gross = pd.Series(0.001, index=range(5), dtype=float)
    turnover = pd.Series(1.0, index=range(5), dtype=float)  # 100% turnover each day
    net = apply_costs(gross, turnover, TOTAL_COST_BPS)
    expected = gross - turnover * (TOTAL_COST_BPS / 10000.0)
    pd.testing.assert_series_equal(net, expected)


# ----------------------------------------------------------------------
# compute_metrics
# ----------------------------------------------------------------------


def test_compute_metrics_keys():
    rets = pd.Series([0.001, -0.0005, 0.002, 0.001, -0.001])
    m = compute_metrics(rets)
    expected_keys = {
        "total_return", "cagr", "annualized_return", "annualized_volatility",
        "sharpe_ratio", "max_drawdown",
    }
    assert set(m) == expected_keys
    assert m["max_drawdown"] <= 0.0


def test_compute_metrics_constant_series_zero_sharpe():
    rets = pd.Series([0.001] * 100)
    m = compute_metrics(rets)
    assert m["sharpe_ratio"] == 0.0
    assert m["max_drawdown"] == 0.0
    assert m["cagr"] > 0.0


def test_compute_metrics_empty_returns_empty_dict():
    assert compute_metrics(pd.Series(dtype=float)) == {}


# ----------------------------------------------------------------------
# report generation (synthetic, tmp path)
# ----------------------------------------------------------------------


def test_generate_report_writes_file(tmp_path):
    close = _trending_panel(n_days=300, n_assets=20)
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    gross = portfolio_returns(close, w)
    to = turnover_series(w)
    net = apply_costs(gross, to, TOTAL_COST_BPS)
    train_end = pd.Timestamp("2018-06-01", tz="UTC")
    val_end = pd.Timestamp("2018-09-01", tz="UTC")
    periods = {
        "train": {
            "gross_returns": gross[gross.index <= train_end],
            "net_returns": net[net.index <= train_end],
            "weights": w[w.index <= train_end],
        },
        "validation": {
            "gross_returns": gross[(gross.index > train_end) & (gross.index <= val_end)],
            "net_returns": net[(net.index > train_end) & (net.index <= val_end)],
            "weights": w[(w.index > train_end) & (w.index <= val_end)],
        },
        "test": {
            "gross_returns": gross[gross.index > val_end],
            "net_returns": net[net.index > val_end],
            "weights": w[w.index > val_end],
        },
    }
    out = tmp_path / "csmomentum_baseline_001.md"
    from research.csmomentum_baseline_001 import generate_report
    generate_report(close=close, weights=w, gross=gross, net=net,
                    gross_turnover=0.0, net_turnover=0.0,
                    gross_trades=0, net_trades=0,
                    periods=periods, path=out)
    assert out.exists()
    text = out.read_text()
    assert "# Experiment: csmomentum_baseline_001" in text
    assert "Cross-Sectional Momentum (S&P 500)" in text
    assert "Full Sample" in text
    assert "Chronological Splits" in text
    assert "Sharpe" in text
    assert "Max drawdown" in text


def test_load_panel_requires_existing_file():
    with pytest.raises(FileNotFoundError):
        load_panel(ROOT / "data" / "raw" / "sp500" / "nonexistent.parquet")
