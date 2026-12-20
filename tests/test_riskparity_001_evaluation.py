"""Regression guard for research/riskparity_001_eval.py.

That module is the read-only pre-registered evaluation of hypothesis
``riskparity_001`` (Cycle 930): long-only inverse-volatility allocation over
the incumbent's seven-ETF universe with 9 pre-registered configurations,
walk-forward gates, PSR/DSR, and cost sensitivity. It had no test coverage at
all, so a regression in its weight-construction or metrics helpers could
silently change the published numbers. These tests pin, on synthetic series
only:

- ``capped_normalise`` closed form, cap behaviour, iteration count,
  fail-closed on non-finite and zero-sum input;
- ``backtest_sharpe`` closed form, NaN for <2 observations, 0.0 for zero vol;
- ``correlation`` closed form, NaN for <3 joined points;
- ``lagged_volatility`` trailing std with ddof=1 shifted by one session,
  initial NaN padding, lag property (current return never enters current vol),
  zero-vol on constant series;
- ``fmt`` formatting including None/nan;
- the pinned constants the published numbers depend on.

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import riskparity_001_eval as rpe

# --- capped_normalise ---

def test_capped_normalise_closed_form() -> None:
    raw = np.array([1.0, 2.0, 3.0, 4.0])
    w, iters, residual = rpe.capped_normalise(raw, cap=1.0)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 1.0 + 1e-12).all()
    assert iters >= 1
    assert residual >= 0.0


def test_capped_normalise_cap_respected() -> None:
    raw = np.array([10.0, 1.0, 1.0])
    w, _iters, _residual = rpe.capped_normalise(raw, cap=0.5)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.5 + 1e-12).all()
    assert w[0] == pytest.approx(0.5, abs=1e-12)


def test_capped_normalise_iterations_stated() -> None:
    raw = np.array([100.0, 1.0, 1.0])
    _w, iters, residual = rpe.capped_normalise(raw, cap=0.3, max_iter=5)
    assert 1 <= iters <= 5
    assert residual >= 0.0


@pytest.mark.parametrize(
    "raw",
    [
        np.array([np.nan, 1.0, 1.0]),
        np.array([np.inf, 1.0, 1.0]),
        np.array([-np.inf, 1.0, 1.0]),
    ],
)
def test_capped_normalise_fail_closed_on_non_finite(raw) -> None:
    with pytest.raises(rpe.EvaluationError):
        rpe.capped_normalise(raw, cap=0.5)


def test_capped_normalise_fail_closed_on_zero_sum() -> None:
    with pytest.raises(rpe.EvaluationError):
        rpe.capped_normalise(np.array([0.0, 0.0, 0.0]), cap=0.5)


def test_capped_normalise_fail_closed_on_no_free_weight() -> None:
    with pytest.raises(rpe.EvaluationError):
        rpe.capped_normalise(np.array([1.0, 1.0, 1.0]), cap=0.1)


# --- backtest_sharpe ---

def test_backtest_sharpe_closed_form() -> None:
    returns = np.array([0.01, -0.005, 0.02, 0.0, -0.01, 0.015] * 20)
    rf_annual = 0.02
    ann_return = (1 + returns).prod() ** (252 / len(returns)) - 1
    ann_vol = returns.std() * np.sqrt(252)
    expected = (ann_return - rf_annual) / ann_vol
    assert rpe.backtest_sharpe(returns, rf_annual=rf_annual) == pytest.approx(expected, rel=1e-12)


def test_backtest_sharpe_nan_for_less_than_two() -> None:
    assert math.isnan(rpe.backtest_sharpe(np.array([0.01])))
    assert math.isnan(rpe.backtest_sharpe(np.array([])))


def test_backtest_sharpe_zero_for_zero_vol() -> None:
    assert rpe.backtest_sharpe(np.full(50, 0.001)) == 0.0


# --- correlation ---

def test_correlation_closed_form() -> None:
    a = pd.Series([0.01, 0.02, -0.01, 0.03, 0.0])
    b = pd.Series([0.02, 0.04, -0.02, 0.06, 0.0])
    assert rpe.correlation(a, b) == pytest.approx(1.0, abs=1e-12)


def test_correlation_nan_for_fewer_than_three() -> None:
    a = pd.Series([0.01, 0.02])
    b = pd.Series([0.02, 0.04])
    assert math.isnan(rpe.correlation(a, b))


# --- lagged_volatility ---

def test_lagged_volatility_matches_closed_form() -> None:
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0]})
    expected = close.pct_change().rolling(3).std(ddof=1).shift(1)
    pd.testing.assert_frame_equal(rpe.lagged_volatility(close, lookback=3), expected)


def test_lagged_volatility_initial_nan() -> None:
    close = pd.DataFrame({"A": [100.0 + i for i in range(10)]})
    vol = rpe.lagged_volatility(close, lookback=5)
    # pct_change NaN at index 0 + rolling(5).std min_periods=5 + shift(1)
    # → NaN at indices 0-5, valid from index 6.
    assert vol["A"].iloc[:6].isna().all()
    assert not vol["A"].iloc[6:].isna().any()


def test_lagged_volatility_lag_property() -> None:
    close = pd.DataFrame({"A": [100.0, 100.0, 100.0, 100.0, 100.0, 1000.0]})
    vol = rpe.lagged_volatility(close, lookback=3)
    # The spike return at index 5 must not enter vol at index 5 (shifted lag).
    assert vol["A"].iloc[5] == vol["A"].iloc[4]


def test_lagged_volatility_constant_returns_zero_vol() -> None:
    close = pd.DataFrame({"A": [100.0] * 20})
    vol = rpe.lagged_volatility(close, lookback=5)
    # NaN at indices 0-5 (pct_change NaN + rolling + shift), 0.0 from index 6.
    assert (vol["A"].iloc[6:] == 0.0).all()


# --- fmt ---

def test_fmt_formats_finite() -> None:
    assert rpe.fmt(1.23456789, digits=4) == "1.2346"
    assert rpe.fmt(0.0) == "0.000000"


def test_fmt_none_returns_n_a() -> None:
    assert rpe.fmt(None) == "n/a"


def test_fmt_nan_returns_n_a() -> None:
    assert rpe.fmt(float("nan")) == "n/a"


# --- pinned constants ---

def test_pinned_constants() -> None:
    assert rpe.UNIVERSE == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert rpe.EVAL_START == "2005-11-10"
    assert rpe.LOOKBACKS == (21, 63, 126)
    assert rpe.CAPS == (0.25, 0.30, 0.40)
    assert rpe.BASELINE == (63, 0.30)
    assert rpe.N_CONFIGS == 9
    assert rpe.GATE_WF_MEAN_MIN == 0.9
    assert rpe.GATE_POSITIVE_FOLD_MIN == 0.5
    assert rpe.GATE_POOLED_TRADES_MIN == 100
    assert rpe.BOOTSTRAP_SEED == 20240101
    assert rpe.BOOTSTRAP_DRAWS == 1000
    assert rpe.BLOCK_SIZE == 22
