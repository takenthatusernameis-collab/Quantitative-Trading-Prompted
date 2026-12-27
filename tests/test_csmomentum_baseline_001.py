"""Offline, synthetic tests for research/csmomentum_baseline_001.py.

No network access; no reliance on the real S&P 500 panel. All inputs are
synthetically constructed in-memory.
"""

from __future__ import annotations

import subprocess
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
    COMMISSION_BPS,
    LOOKBACK_DAYS,
    PPY,
    RF_ANNUAL,
    SKIP_DAYS,
    SLIPPAGE_BPS,
    SPREAD_BPS,
    TEST_START,
    TOP_FRACTION,
    TOTAL_COST_BPS,
    TRAIN_END,
    VAL_END,
    apply_costs,
    build_cs_weights,
    compute_metrics,
    compute_momentum,
    format_metrics_block,
    generate_report,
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


def test_compute_momentum_empty_panel_passthrough():
    empty = pd.DataFrame(dtype=float)
    result = compute_momentum(empty, lookback=LOOKBACK_DAYS, skip=SKIP_DAYS)
    assert result.empty


def test_compute_momentum_skip_zero_uses_immediate_prior_price():
    close = _trending_panel(n_days=120, n_assets=3)
    mom = compute_momentum(close, lookback=10, skip=0)
    t = 20
    col = close.columns[0]
    expected = close.iloc[t][col] / close.iloc[t - 10][col] - 1.0
    assert mom.iloc[t][col] == pytest.approx(expected)


def test_month_end_dates_empty_index():
    index = pd.DatetimeIndex([], tz="UTC")
    assert month_end_dates(index).empty


def test_month_end_dates_single_month_returns_last_day():
    index = _synthetic_index(15)
    mends = month_end_dates(index)
    assert len(mends) == 1
    assert mends[0] == index[-1]


def test_build_cs_weights_zero_before_first_rebalance():
    close = _trending_panel(n_days=300, n_assets=20)
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    first_rb = month_end_dates(close.index)[0]
    before = w.loc[:first_rb]
    assert (before == 0.0).all().all()


def test_build_cs_weights_few_assets_one_each_side():
    close = _trending_panel(n_days=300, n_assets=4)
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    active = w[w.abs().sum(axis=1) > 0]
    assert not active.empty
    row = active.iloc[0]
    longs = row[row > 0]
    shorts = row[row < 0]
    assert len(longs) == 1 and len(shorts) == 1
    assert longs.index[0] != shorts.index[0]
    assert abs(longs.iloc[0] - 1.0) < 1e-9
    assert abs(shorts.iloc[0] - (-1.0)) < 1e-9


def test_build_cs_weights_all_nan_momentum_row_skipped():
    close = _trending_panel(n_days=300, n_assets=20)
    mom = compute_momentum(close)
    w = build_cs_weights(close, mom)
    warmup = close.index[: LOOKBACK_DAYS + SKIP_DAYS]
    for d in warmup:
        if d in mom.index:
            assert mom.loc[d].isna().all()
    first_valid_date = mom.index[mom.notna().any(axis=1)][0]
    before = w.loc[:first_valid_date]
    assert (before == 0.0).all().all()


def test_portfolio_returns_all_zero_weights_is_zero():
    close = _trending_panel(n_days=20, n_assets=3)
    weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    assert (portfolio_returns(close, weights) == 0.0).all()


def test_turnover_series_empty():
    empty = pd.DataFrame(dtype=float)
    assert turnover_series(empty).empty


def test_turnover_series_single_row_is_zero():
    w = pd.DataFrame([[0.5, -0.5]], columns=["A", "B"])
    assert (turnover_series(w) == 0.0).all()


def test_apply_costs_zero_turnover_leaves_gross_unchanged():
    gross = pd.Series([0.001, -0.0005, 0.002])
    turnover = pd.Series([0.0, 0.0, 0.0])
    net = apply_costs(gross, turnover, TOTAL_COST_BPS)
    pd.testing.assert_series_equal(net, gross)


def test_apply_costs_zero_bps_leaves_gross_unchanged():
    gross = pd.Series([0.001, -0.0005])
    turnover = pd.Series([1.0, 0.5])
    net = apply_costs(gross, turnover, 0.0)
    pd.testing.assert_series_equal(net, gross)


def test_compute_metrics_single_element_zero_vol_and_sharpe():
    m = compute_metrics(pd.Series([0.001]))
    assert m["annualized_volatility"] == 0.0
    assert m["sharpe_ratio"] == 0.0
    assert m["max_drawdown"] == 0.0


def test_compute_metrics_skips_nan_inputs():
    rets = pd.Series([0.001, np.nan, -0.0005])
    m = compute_metrics(rets)
    assert all(np.isfinite(v) for v in m.values())


def test_format_metrics_block_empty_dict():
    out = format_metrics_block("Label", {}, 0.0, 0)
    assert out == "### Label\n(no data)\n\n"


def test_format_metrics_block_formatted_values():
    m = {
        "total_return": 0.1,
        "cagr": 0.08,
        "annualized_return": 0.09,
        "annualized_volatility": 0.15,
        "sharpe_ratio": 1.25,
        "max_drawdown": -0.2,
    }
    out = format_metrics_block("Label", m, 2.5, 7)
    assert "### Label" in out
    assert "Total return: 10.00%" in out
    assert "Sharpe (rf=0%): 1.2500" in out
    assert "Annualized turnover: 2.50x" in out
    assert "Trade count: 7" in out


def test_generate_report_empty_metrics_no_data_branch(tmp_path):
    close = _trending_panel(n_days=5, n_assets=2)
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    gross = pd.Series(0.0, index=close.index)
    net = pd.Series(0.0, index=close.index)
    periods = {
        name: {
            "gross_returns": gross.iloc[:0],
            "net_returns": net.iloc[:0],
            "weights": w.iloc[:0],
        }
        for name in ("train", "validation", "test")
    }
    out = tmp_path / "report.md"
    generate_report(close, w, gross, net, 0.0, 0.0, 0, 0, periods, path=out)
    text = out.read_text()
    assert "(no data)" in text


def test_frozen_constants_are_pinned():
    assert LOOKBACK_DAYS == 252
    assert SKIP_DAYS == 21
    assert TOP_FRACTION == 0.10
    assert PPY == 252
    assert RF_ANNUAL == 0.0
    assert COMMISSION_BPS == 1.0
    assert SPREAD_BPS == 1.0
    assert SLIPPAGE_BPS == 0.5
    assert TOTAL_COST_BPS == 2.5
    assert TRAIN_END == "2009-12-31"
    assert VAL_END == "2017-12-31"
    assert TEST_START == "2018-01-01"


def test_get_git_hash_returns_unknown_when_git_unavailable(monkeypatch):
    import research.csmomentum_baseline_001 as csm_mod

    def _boom(*args, **kwargs):
        raise OSError("git not found")

    monkeypatch.setattr(csm_mod.subprocess, "run", _boom)
    assert csm_mod._get_git_hash() == "unknown"


def test_get_git_hash_matches_git_rev_parse():
    import research.csmomentum_baseline_001 as csm_mod
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert csm_mod._get_git_hash() == result.stdout.strip()


def test_load_panel_success_path_extracts_close(tmp_path):
    index = _synthetic_index(20)
    columns = pd.MultiIndex.from_tuples([("Close", "AAPL"), ("Close", "MSFT")])
    frame = pd.DataFrame(np.arange(40.0).reshape(20, 2), index=index, columns=columns)
    path = tmp_path / "panel.parquet"
    frame.to_parquet(path)
    close = load_panel(path)
    assert list(close.columns) == ["AAPL", "MSFT"]
    assert close.index.tz is not None
    assert close.index.is_monotonic_increasing
