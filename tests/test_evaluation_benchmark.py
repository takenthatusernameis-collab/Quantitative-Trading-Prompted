"""Offline regression tests for src.evaluation.benchmark.

Pure functions only: synthetic series, no network, no state, no data/raw.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.evaluation.benchmark import (
    alpha_beta_regression,
    compute_buy_hold_returns,
    compute_equal_weight_returns,
    compute_rf_returns,
    correlation_analysis,
)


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
