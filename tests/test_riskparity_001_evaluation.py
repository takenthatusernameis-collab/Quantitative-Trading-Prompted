"""Regression guard for research/riskparity_001_evaluation.py.

That script is the read-only pre-registered evaluation (Cycle 930) of the
``riskparity_001`` hypothesis cited by ``research/reports/market_opportunity_search_001.md``
as a committed mechanism family (inverse-volatility risk balancing). It had no
test coverage at all, so a regression in its weight construction, Sharpe
calculation, or pinned constants could silently rewrite the published numbers.
These tests pin, on synthetic data only:

- ``capped_normalise`` closed form (normalise to 1.0, iterative cap, stated
  iterations and residual) and fail-closed on non-finite / zero-sum input;
- ``lagged_volatility`` trailing-std-with-shift semantics (estimate at t never
  contains return of t);
- ``backtest_sharpe`` closed form (CAGR - rf) / annualised vol, fail-closed
  for len < 2 (NaN) and zero vol (0.0);
- ``pooled_test_returns`` concatenation of walk-forward OOS slices;
- ``correlation`` closed form and degenerate-input handling;
- ``fmt`` None/NaN -> "n/a" and digit rounding;
- the pinned constants the published numbers depend on
  (UNIVERSE, LOOKBACKS, CAPS, BASELINE, N_CONFIGS, gates, EVAL_START).

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from datetime import UTC
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import riskparity_001_eval as rpe


def _rets(n: int = 200, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz=UTC)
    return pd.Series(rng.normal(0.001, 0.01, n), index=idx)


def test_pinned_constants() -> None:
    assert rpe.UNIVERSE == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert rpe.LOOKBACKS == (21, 63, 126)
    assert rpe.CAPS == (0.25, 0.3, 0.4)
    assert rpe.BASELINE == (63, 0.3)
    assert rpe.N_CONFIGS == 9
    assert rpe.GATE_WF_MEAN_MIN == 0.9
    assert rpe.GATE_POSITIVE_FOLD_MIN == 0.5
    assert rpe.GATE_POOLED_TRADES_MIN == 100
    assert rpe.EVAL_START == "2005-11-10"


def test_capped_normalise_closed_form() -> None:
    raw = np.array([0.5, 0.3, 0.2])
    w, iters, residual = rpe.capped_normalise(raw, cap=0.4)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.4 + 1e-12).all()
    assert iters >= 1
    assert residual >= 0.0


def test_capped_normalise_cap_not_binding() -> None:
    raw = np.array([0.4, 0.35, 0.25])
    w, _iters, residual = rpe.capped_normalise(raw, cap=0.5)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.5 + 1e-12).all()
    assert residual == pytest.approx(0.0, abs=1e-12)


def test_capped_normalise_fail_closed_nonfinite() -> None:
    with pytest.raises(rpe.EvaluationError):
        rpe.capped_normalise(np.array([0.5, np.nan, 0.5]), cap=0.5)


def test_capped_normalise_fail_closed_zero_sum() -> None:
    with pytest.raises(rpe.EvaluationError):
        rpe.capped_normalise(np.array([0.0, 0.0, 0.0]), cap=0.5)


def test_lagged_volatility_shift_semantics() -> None:
    close = pd.DataFrame(
        {"A": [1.0, 1.01, 1.02, 1.015, 1.03, 1.025, 1.04, 1.035]},
        index=pd.date_range("2020-01-01", periods=8, freq="D", tz=UTC),
    )
    vol = rpe.lagged_volatility(close, lookback=3)
    # vol[t] = rolling_std[t-1]; rolling_std needs 3 non-NaN returns ending at t-1.
    # returns[0] is NaN (pct_change), so rolling_std.iloc[0..2] are NaN, first valid
    # rolling_std is at index 3 -> first valid vol is at index 4.
    assert bool(vol["A"].iloc[:4].isna().all())
    ret = close.pct_change()
    expected_at_4 = ret.iloc[1:4]["A"].std(ddof=1)
    assert vol["A"].iloc[4] == pytest.approx(expected_at_4, abs=1e-12)


def test_backtest_sharpe_closed_form() -> None:
    r = pd.Series([0.001] * 100)
    ann_return = (1.001 ** 252) - 1.0
    ann_vol = r.std() * math.sqrt(252)
    expected = (ann_return - 0.02) / ann_vol
    assert rpe.backtest_sharpe(r, rf_annual=0.02) == pytest.approx(expected, rel=1e-9)


def test_backtest_sharpe_len_less_than_two_returns_nan() -> None:
    assert math.isnan(rpe.backtest_sharpe(pd.Series([0.001]), rf_annual=0.02))
    assert math.isnan(rpe.backtest_sharpe(pd.Series([], dtype=float), rf_annual=0.02))


def test_backtest_sharpe_zero_vol_returns_zero() -> None:
    assert rpe.backtest_sharpe(pd.Series([0.0] * 100), rf_annual=0.02) == 0.0


def test_pooled_test_returns_concatenation() -> None:
    net_ret = pd.Series(
        [0.001, 0.002, -0.001, 0.003, -0.002, 0.001],
        index=pd.date_range("2020-01-01", periods=6, freq="D", tz=UTC),
    )
    splits = [
        {"test_start": "2020-01-02", "test_end": "2020-01-03"},
        {"test_start": "2020-01-05", "test_end": "2020-01-05"},
    ]
    pooled = rpe.pooled_test_returns(net_ret, splits)
    part1 = net_ret.loc[
        (net_ret.index >= pd.Timestamp("2020-01-02", tz=UTC))
        & (net_ret.index <= pd.Timestamp("2020-01-03", tz=UTC))
    ]
    part2 = net_ret.loc[
        (net_ret.index >= pd.Timestamp("2020-01-05", tz=UTC))
        & (net_ret.index <= pd.Timestamp("2020-01-05", tz=UTC))
    ]
    expected = pd.concat([part1, part2])
    pd.testing.assert_series_equal(pooled, expected)


def test_pooled_test_returns_empty_on_no_splits() -> None:
    net_ret = _rets()
    pooled = rpe.pooled_test_returns(net_ret, [])
    assert len(pooled) == 0


def test_correlation_closed_form() -> None:
    a = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    b = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0])
    assert rpe.correlation(a, b) == pytest.approx(1.0, abs=1e-12)


def test_correlation_negative() -> None:
    a = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    b = pd.Series([5.0, 4.0, 3.0, 2.0, 1.0])
    assert rpe.correlation(a, b) == pytest.approx(-1.0, abs=1e-12)


def test_correlation_degenerate_returns_nan() -> None:
    a = pd.Series([1.0, 2.0])
    b = pd.Series([1.0, 2.0])
    assert math.isnan(rpe.correlation(a, b))


def test_fmt_none_and_nan() -> None:
    assert rpe.fmt(None) == "n/a"
    assert rpe.fmt(float("nan")) == "n/a"


def test_fmt_rounding() -> None:
    assert rpe.fmt(1.234567) == "1.234567"
    assert rpe.fmt(1.234567, digits=2) == "1.23"
    assert rpe.fmt(0.0) == "0.000000"
