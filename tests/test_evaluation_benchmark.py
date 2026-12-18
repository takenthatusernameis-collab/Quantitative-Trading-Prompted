"""Offline regression tests for src.evaluation.benchmark.

Pure functions only: synthetic series, no network, no state, no data/raw.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import src.evaluation.benchmark as benchmark_module
from src.evaluation.benchmark import (
    alpha_beta_regression,
    compute_buy_hold_returns,
    compute_equal_weight_returns,
    compute_rf_returns,
    correlation_analysis,
    full_benchmark_comparison,
)


def _synthetic_benchmark_inputs(seed=7, n_days=120, start="2026-01-02"):
    rng = np.random.default_rng(seed)
    index = pd.date_range(start, periods=n_days, freq="B", tz="UTC")
    columns = ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    returns = rng.normal(0.0004, 0.01, size=(n_days, len(columns)))
    close = pd.DataFrame(
        100.0 * np.cumprod(1.0 + returns, axis=0), index=index, columns=columns
    )
    weights = pd.DataFrame(1.0 / len(columns), index=index, columns=columns)
    return close, weights


def _patch_benchmark_inputs(monkeypatch, close, weights, commission=1.0, slippage=2.0, rf=0.02):
    monkeypatch.setattr(
        benchmark_module, "fetch_close_prices", lambda symbols, start, end: close
    )
    monkeypatch.setattr(
        benchmark_module,
        "build_weights",
        lambda close, lookback=252, skip=21, top_fraction=0.5: weights,
    )
    monkeypatch.setattr(benchmark_module, "get_cost_params", lambda: (commission, slippage))
    monkeypatch.setattr(benchmark_module, "get_risk_free_rate", lambda: rf)


def test_full_benchmark_comparison_synthetic_end_to_end(monkeypatch):
    close, weights = _synthetic_benchmark_inputs()
    _patch_benchmark_inputs(monkeypatch, close, weights)

    result = full_benchmark_comparison(
        list(close.columns),
        "2026-01-01",
        "2026-12-31",
        train_end="2026-01-31",
        val_end="2026-03-31",
    )

    assert set(result) == {
        "strategy_ret",
        "ew_ret",
        "spy_ret",
        "rf_ret",
        "strategy_excess",
        "correlations_daily",
        "regressions",
        "bench_stats",
        "commission_bps",
        "slippage_bps",
        "rf_annual",
        "symbols",
        "lookback",
        "skip",
        "top_fraction",
    }
    assert result["commission_bps"] == 1.0
    assert result["slippage_bps"] == 2.0
    assert result["rf_annual"] == pytest.approx(0.02)
    assert result["symbols"] == list(close.columns)
    assert (result["lookback"], result["skip"], result["top_fraction"]) == (252, 21, 0.5)
    assert len(result["strategy_ret"]) == len(close)
    assert len(result["ew_ret"]) == len(close)
    assert len(result["spy_ret"]) == len(close)
    assert np.allclose(result["rf_ret"].to_numpy(), 0.02 / 252.0)

    assert set(result["regressions"]) == {
        "alpha_spy_daily",
        "alpha_spy_monthly",
        "alpha_ew_daily",
        "alpha_ew_monthly",
    }
    for stats in result["regressions"].values():
        assert np.isfinite(stats["beta"])
        assert np.isfinite(stats["alpha"])

    expected_bench_keys = {
        f"{name}_{period}"
        for name in ("strategy", "ew_1n", "spy_buyhold", "rf")
        for period in ("train", "validation", "test")
    }
    assert set(result["bench_stats"]) == expected_bench_keys
    test_days = int(
        (result["strategy_ret"].index > pd.Timestamp("2026-03-31", tz="UTC")).sum()
    )
    assert result["bench_stats"]["strategy_test"]["n_days"] == test_days
    assert np.isfinite(result["bench_stats"]["strategy_test"]["sharpe"])
    assert result["correlations_daily"].shape == (4, 4)
    assert np.allclose(
        np.diag(result["correlations_daily"].to_numpy())[:3], 1.0, atol=1e-12
    )
    assert np.isnan(result["correlations_daily"].loc["rf", "rf"])


def test_full_benchmark_comparison_short_test_window_skips_regressions(monkeypatch):
    close, weights = _synthetic_benchmark_inputs(n_days=40, start="2026-03-01")
    _patch_benchmark_inputs(monkeypatch, close, weights)

    result = full_benchmark_comparison(
        list(close.columns),
        "2026-01-01",
        "2026-05-31",
        train_end="2026-03-05",
        val_end="2026-04-20",
    )

    assert result["regressions"] == {}
    assert result["bench_stats"]["strategy_test"]["n_days"] > 0
    assert result["bench_stats"]["strategy_test"]["n_days"] <= 10


def test_correlation_analysis_empty_benchmarks_returns_single_entry():
    s = pd.Series([0.01, 0.02, 0.03])
    result = correlation_analysis(s, {})
    assert result.shape == (1, 1)
    assert result.loc["strategy", "strategy"] == pytest.approx(1.0)


def test_correlation_analysis_constant_series_yields_nan():
    strategy = pd.Series(np.arange(10, dtype=float))
    constant = pd.Series(0.01, index=strategy.index)
    result = correlation_analysis(strategy, {"constant": constant})
    assert result.shape == (2, 2)
    assert np.isnan(result.loc["strategy", "constant"])
    assert result.loc["strategy", "strategy"] == pytest.approx(1.0)


def test_compute_equal_weight_returns_drops_all_nan_column():
    index = pd.date_range("2026-01-01", periods=4, freq="D")
    close = pd.DataFrame(
        {
            "A": [100.0, 110.0, 121.0, 133.1],
            "B": [50.0, 55.0, 60.5, 66.55],
            "C": [np.nan] * 4,
        },
        index=index,
    )
    port = compute_equal_weight_returns(close, 0, len(close))
    expected = (
        0.5 * close["A"].pct_change() + 0.5 * close["B"].pct_change()
    ).fillna(0.0)
    expected.name = None
    pd.testing.assert_series_equal(port, expected, check_exact=False, atol=1e-12)


def test_compute_equal_weight_returns_empty_slice():
    close = pd.DataFrame(
        {"A": [100.0, 110.0, 121.0], "B": [50.0, 55.0, 60.5]},
        index=pd.date_range("2026-01-01", periods=3, freq="D"),
    )
    assert compute_equal_weight_returns(close, 2, 2).empty


def test_compute_buy_hold_returns_empty_window():
    spy = pd.Series(
        [100.0, 110.0, 121.0], index=pd.date_range("2026-01-01", periods=3, freq="D")
    )
    assert compute_buy_hold_returns(spy, 1, 1).empty


def test_compute_rf_returns_custom_annual_rate():
    dates = pd.date_range("2026-01-01", periods=7, freq="D")
    rf = compute_rf_returns(dates, rf_annual=0.05)
    assert len(rf) == 7
    assert (rf == 0.05 / 252.0).all()


def test_compute_equal_weight_returns_uniform_weights():
    close = pd.DataFrame(
        {
            "A": [100.0, 110.0],
            "B": [200.0, 220.0],
            "C": [50.0, 55.0],
        },
        index=pd.date_range("2026-01-01", periods=2, freq="D"),
    )
    port = compute_equal_weight_returns(close, 1, len(close))
    expected = pd.Series([0.10], index=close.index[1:])
    pd.testing.assert_series_equal(port, expected, check_exact=False, atol=1e-12)


def test_compute_equal_weight_returns_skips_nan_assets():
    close = pd.DataFrame(
        {
            "A": [100.0, 110.0],
            "B": [200.0, 220.0],
            "C": [50.0, np.nan],
        },
        index=pd.date_range("2026-01-01", periods=2, freq="D"),
    )
    port = compute_equal_weight_returns(close, 1, len(close))
    # Row 1: A and B non-NaN in both rows (weight 0.5 each), C NaN in row 1.
    # A +10%, B +10%, C pct_change NaN -> fillna 0. Portfolio = 0.5*0.10 + 0.5*0.10 = 0.10.
    expected = pd.Series([0.10], index=close.index[1:])
    pd.testing.assert_series_equal(port, expected, check_exact=False, atol=1e-12)


def test_compute_buy_hold_returns_matches_pct_change():
    spy = pd.Series([100.0, 110.0, 121.0], index=pd.date_range("2026-01-01", periods=3, freq="D"))
    ret = compute_buy_hold_returns(spy, 1, len(spy))
    expected = pd.Series([0.10, 0.10], index=spy.index[1:])
    pd.testing.assert_series_equal(ret, expected, check_exact=False, atol=1e-12)


def test_compute_rf_returns_constant_daily_rate():
    dates = pd.date_range("2026-01-01", periods=10, freq="D")
    rf = compute_rf_returns(dates, rf_annual=0.02)
    expected = 0.02 / 252.0
    assert (rf == expected).all()
    assert len(rf) == 10


def test_alpha_beta_regression_recovers_known_parameters():
    rng = np.random.default_rng(20240101)
    bench = rng.normal(0.0, 0.01, size=200)
    alpha_daily = 0.001
    beta = 1.5
    strat = alpha_daily + beta * bench
    result = alpha_beta_regression(pd.Series(strat), pd.Series(bench), frequency="daily")
    assert result["beta"] == pytest.approx(beta, abs=1e-9)
    assert result["alpha"] == pytest.approx(alpha_daily * 252, abs=1e-6)
    assert result["r_squared"] == pytest.approx(1.0, abs=1e-9)
    assert result["n_observations"] == 200


def test_alpha_beta_regression_insufficient_observations_returns_nan():
    result = alpha_beta_regression(
        pd.Series([0.001]), pd.Series([0.001]), frequency="daily"
    )
    for key in ("alpha", "alpha_daily", "beta", "r_squared", "t_stat_alpha", "p_value_alpha"):
        assert np.isnan(result[key])
    assert result["n_observations"] == 1
    assert result["freq"] == "daily"


def test_alpha_beta_regression_monthly_frequency():
    rng = np.random.default_rng(7)
    dates = pd.date_range("2026-01-01", periods=60, freq="D")
    bench = pd.Series(rng.normal(0.0, 0.01, size=60), index=dates)
    strat = pd.Series(0.0005 + 1.2 * bench.values, index=dates)
    result = alpha_beta_regression(strat, bench, frequency="monthly")
    assert result["freq"] == "monthly"
    assert result["n_observations"] > 0
    assert not np.isnan(result["beta"])


def test_alpha_beta_regression_collinear_benchmark_returns_nan():
    # A constant benchmark makes the OLS design matrix rank-deficient
    # (statsmodels' add_constant drops the redundant constant), so the slope is
    # undefined. This must fail closed with NaN statistics, not IndexError.
    bench = pd.Series([0.001] * 50)
    strat = pd.Series([0.002] * 50)
    result = alpha_beta_regression(strat, bench, frequency="daily")
    for key in ("alpha", "alpha_daily", "beta", "r_squared", "t_stat_alpha", "p_value_alpha"):
        assert np.isnan(result[key])
    assert result["n_observations"] == 50
    assert result["freq"] == "daily"


def test_alpha_beta_regression_constant_strategy_estimates_zero_beta():
    # A constant strategy with a varying benchmark is estimable (beta = 0) and
    # must return finite statistics, contrasting with the rank-deficient case.
    rng = np.random.default_rng(11)
    bench = pd.Series(rng.normal(0.0, 0.01, size=100))
    strat = pd.Series(np.full(100, 0.0005))
    result = alpha_beta_regression(strat, bench, frequency="daily")
    assert result["beta"] == pytest.approx(0.0, abs=1e-12)
    assert result["alpha"] == pytest.approx(0.0005 * 252, abs=1e-6)
    assert result["n_observations"] == 100


def test_correlation_analysis_identity():
    s = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05])
    result = correlation_analysis(s, {"self": s.copy()})
    assert result.loc["strategy", "self"] == pytest.approx(1.0, abs=1e-9)


def test_correlation_analysis_perfect_negative():
    s = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05])
    neg = pd.Series([-0.01, -0.02, -0.03, -0.04, -0.05])
    result = correlation_analysis(s, {"neg": neg})
    assert result.loc["strategy", "neg"] == pytest.approx(-1.0, abs=1e-9)


def test_correlation_analysis_empty_input_returns_nan_matrix():
    s = pd.Series([], dtype=float)
    result = correlation_analysis(s, {"empty": pd.Series([], dtype=float)})
    assert result.isna().all().all()
