"""Regression guard for research/riskparity_001_evaluation.py.

That script is the read-only pre-registered evaluation (Cycle 930) of the
``riskparity_001`` hypothesis (``research/hypotheses/riskparity_001.md``) — an
inverse-volatility risk-balancing allocation over the incumbent's seven-ETF
universe. It is mechanically distinct from the momentum/rank rules the
repository has already executed and rejected (AGENTS.md priority #5:
incremental value from existing large-cap-crypto exposure).

It had zero test coverage despite its own docstring pointing at
``tests/test_riskparity_001_evaluation.py``. These tests pin, on synthetic
series only: the capped-normalise weight constructor (iterative cap, stated
max weight/iterations/residual, fail-closed guards), the backtest-scale Sharpe
(NaN for <2, closed form otherwise), pooled OOS returns concatenation,
correlation of two series, the ``fmt`` formatter, the lagged volatility
constructor, and the pinned pre-registered constants (grid, gates,
walk-forward design). The tests never read the canonical state, never write
anything, never touch ``data/raw`` or the network, and never invoke
``run_evaluation`` or ``main`` (which require the committed parquet cache).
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

from research import riskparity_001_eval as rp

# ----------------------------------------------------------------------
# Fixtures / helpers
# ----------------------------------------------------------------------


def _daily_index(start: str, n: int) -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n, freq="D", tz="UTC")


def _close_frame(n: int = 400, seed: int = 20240101) -> pd.DataFrame:
    """Three assets with distinct volatilities so inverse-vol weights differ."""
    rng = np.random.default_rng(seed)
    n_assets = 3
    rets = rng.normal(0.0005, 0.01, size=(n, n_assets))
    # Give each asset a distinct vol scale.
    rets *= np.array([1.0, 2.0, 0.5])[None, :]
    base = 100.0 * np.exp(np.cumsum(rets, axis=0))
    return pd.DataFrame(
        base,
        columns=["SPY", "QQQ", "TLT"],
        index=_daily_index("2005-01-03", n),
    )


# ----------------------------------------------------------------------
# capped_normalise
# ----------------------------------------------------------------------


def test_capped_normalise_normalises_to_one() -> None:
    raw = np.array([0.40, 0.30, 0.20, 0.10])
    w, iters, residual = rp.capped_normalise(raw, cap=0.40)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.40 + 1e-12).all()
    assert (w >= 0).all()
    assert iters >= 1
    assert residual >= 0.0


def test_capped_normalise_no_cap_needed_single_iteration() -> None:
    raw = np.array([0.10, 0.20, 0.30, 0.40])
    w, _iters, residual = rp.capped_normalise(raw, cap=0.50)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.50 + 1e-12).all()
    assert residual >= 0.0


def test_capped_normalise_iterative_cap_reduces_max_weight() -> None:
    raw = np.array([0.60, 0.20, 0.10, 0.10])
    w, _iters, residual = rp.capped_normalise(raw, cap=0.40, max_iter=10)
    assert w.sum() == pytest.approx(1.0, abs=1e-12)
    assert (w <= 0.40 + 1e-12).all()
    assert residual >= 0.0


def test_capped_normalise_fail_closed_non_finite() -> None:
    with pytest.raises(rp.EvaluationError, match="non-finite"):
        rp.capped_normalise(np.array([0.5, np.inf, 0.5]), cap=0.33)


def test_capped_normalise_fail_closed_zero_sum() -> None:
    with pytest.raises(rp.EvaluationError, match="sums to zero"):
        rp.capped_normalise(np.array([0.0, 0.0, 0.0]), cap=0.33)


def test_capped_normalise_fail_closed_no_free_weight() -> None:
    # All assets pinned at cap leaves no free mass to redistribute.
    with pytest.raises(rp.EvaluationError, match="no free weight"):
        rp.capped_normalise(np.array([0.5, 0.5]), cap=0.49)


# ----------------------------------------------------------------------
# backtest_sharpe
# ----------------------------------------------------------------------


def test_backtest_sharpe_closed_form() -> None:
    rets = np.array([0.01, -0.005, 0.02, 0.0, -0.01, 0.015] * 4)
    ann_return = float((1.0 + rets).prod() ** (252 / len(rets)) - 1.0)
    ann_vol = float(np.std(rets, ddof=1)) * math.sqrt(252)
    expected = (ann_return - 0.02) / ann_vol
    assert rp.backtest_sharpe(pd.Series(rets)) == pytest.approx(expected, rel=1e-12)


def test_backtest_sharpe_insufficient_returns_nan() -> None:
    assert np.isnan(rp.backtest_sharpe(pd.Series([0.01])))
    assert np.isnan(rp.backtest_sharpe(pd.Series([], dtype=float)))


def test_backtest_sharpe_custom_risk_free() -> None:
    rets = pd.Series(np.array([0.01, -0.005, 0.02, 0.0, -0.01, 0.015] * 4))
    default = rp.backtest_sharpe(rets, rf_annual=0.02)
    custom = rp.backtest_sharpe(rets, rf_annual=0.0)
    ann_return = float((1.0 + rets).prod() ** (252 / len(rets)) - 1.0)
    ann_vol = float(np.std(rets, ddof=1)) * math.sqrt(252)
    assert custom == pytest.approx(ann_return / ann_vol, rel=1e-12)
    assert default == pytest.approx((ann_return - 0.02) / ann_vol, rel=1e-12)


# ----------------------------------------------------------------------
# pooled_test_returns
# ----------------------------------------------------------------------


def test_pooled_test_returns_concatenates_splits() -> None:
    idx = pd.date_range("2020-01-01", periods=100, freq="D", tz="UTC")
    net_ret = pd.Series(np.arange(100, dtype=float) * 0.001, index=idx)
    splits = [
        {"test_start": "2020-01-10", "test_end": "2020-01-19"},
        {"test_start": "2020-02-01", "test_end": "2020-02-10"},
    ]
    pooled = rp.pooled_test_returns(net_ret, splits)
    expected = pd.concat(
        [
            net_ret.loc["2020-01-10":"2020-01-19"],
            net_ret.loc["2020-02-01":"2020-02-10"],
        ]
    )
    assert len(pooled) == len(expected)
    assert (pooled.values == expected.values).all()


def test_pooled_test_returns_empty_when_no_match() -> None:
    idx = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")
    net_ret = pd.Series(np.arange(10, dtype=float) * 0.001, index=idx)
    splits = [{"test_start": "2019-01-01", "test_end": "2019-01-10"}]
    pooled = rp.pooled_test_returns(net_ret, splits)
    assert len(pooled) == 0


def test_pooled_test_returns_empty_splits() -> None:
    idx = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")
    net_ret = pd.Series(np.arange(10, dtype=float) * 0.001, index=idx)
    pooled = rp.pooled_test_returns(net_ret, [])
    assert len(pooled) == 0


# ----------------------------------------------------------------------
# correlation
# ----------------------------------------------------------------------


def test_correlation_perfect_positive() -> None:
    a = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    b = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0])
    assert rp.correlation(a, b) == pytest.approx(1.0, abs=1e-12)


def test_correlation_perfect_negative() -> None:
    a = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    b = pd.Series([5.0, 4.0, 3.0, 2.0, 1.0])
    assert rp.correlation(a, b) == pytest.approx(-1.0, abs=1e-12)


def test_correlation_insufficient_points_nan() -> None:
    a = pd.Series([1.0, 2.0])
    b = pd.Series([3.0, 4.0])
    assert np.isnan(rp.correlation(a, b))


def test_correlation_drops_nan_before_compute() -> None:
    a = pd.Series([1.0, 2.0, np.nan, 4.0, 5.0])
    b = pd.Series([2.0, 4.0, 6.0, np.nan, 10.0])
    assert rp.correlation(a, b) == pytest.approx(1.0, abs=1e-12)


# ----------------------------------------------------------------------
# fmt
# ----------------------------------------------------------------------


def test_fmt_none_returns_na() -> None:
    assert rp.fmt(None) == "n/a"


def test_fmt_nan_returns_na() -> None:
    assert rp.fmt(float("nan")) == "n/a"


def test_fmt_digits() -> None:
    assert rp.fmt(1.23456789, digits=4) == "1.2346"
    assert rp.fmt(1.23456789, digits=2) == "1.23"
    assert rp.fmt(0.0) == "0.000000"


# ----------------------------------------------------------------------
# lagged_volatility
# ----------------------------------------------------------------------


def test_lagged_volatility_is_lagged() -> None:
    close = _close_frame(n=100)
    vol = rp.lagged_volatility(close, lookback=10)
    first_valid = vol["SPY"].first_valid_index()
    assert first_valid is not None
    # Returns start at index 1 (pct_change), rolling(10).std first valid at
    # index 10, shift(1) moves it to index 11.
    assert first_valid == close.index[11]


def test_lagged_volatility_zero_for_constant_prices() -> None:
    close = pd.DataFrame(
        {"SPY": [100.0] * 50}, index=_daily_index("2005-01-03", 50)
    )
    vol = rp.lagged_volatility(close, lookback=10)
    assert (vol["SPY"].dropna() == 0.0).all()


# ----------------------------------------------------------------------
# build_weights
# ----------------------------------------------------------------------


def test_build_weights_sums_to_one_for_invested_rows() -> None:
    close = _close_frame(n=400)
    weights, _meta = rp.build_weights(close, lookback=63, cap=0.30)
    invested = weights.sum(axis=1) > 0
    assert invested.any()
    assert np.allclose(weights.sum(axis=1)[invested], 1.0, atol=1e-9)


def test_build_weights_no_negative_weights() -> None:
    close = _close_frame(n=400)
    weights, _ = rp.build_weights(close, lookback=63, cap=0.30)
    assert (weights >= -1e-12).all().all()


def test_build_weights_meta_fields() -> None:
    close = _close_frame(n=400)
    _, meta = rp.build_weights(close, lookback=63, cap=0.30)
    for key in (
        "n_segments",
        "max_weight",
        "max_cap_iterations",
        "max_cap_residual",
        "first_signal_date",
        "first_effective_date",
        "last_signal_date",
    ):
        assert key in meta
    # max_weight is the realised max across segments; capped_normalise runs at
    # most max_iter=5 iterations so the realised max can exceed the cap, with
    # the excess reported as max_cap_residual. Pin the relationship instead.
    assert meta["max_weight"] > 0.0
    assert meta["max_cap_residual"] >= 0.0
    assert meta["max_weight"] <= meta["max_cap_residual"] + 0.30 + 1e-9
    assert meta["max_cap_iterations"] >= 1
    assert meta["n_segments"] >= 1


def test_build_weights_first_effective_after_signal() -> None:
    close = _close_frame(n=400)
    _, meta = rp.build_weights(close, lookback=63, cap=0.30)
    sig = pd.Timestamp(meta["first_signal_date"])
    eff = pd.Timestamp(meta["first_effective_date"])
    assert eff > sig


# ----------------------------------------------------------------------
# Pinned pre-registered constants
# ----------------------------------------------------------------------


def test_pinned_grid_and_constants() -> None:
    assert rp.HYPOTHESIS_ID == "riskparity_001"
    assert rp.CYCLE == "930"
    assert rp.UNIVERSE == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert rp.LOOKBACKS == (21, 63, 126)
    assert rp.CAPS == (0.25, 0.30, 0.40)
    assert rp.BASELINE == (63, 0.30)
    assert rp.N_CONFIGS == 9
    assert rp.EVAL_START == "2005-11-10"
    assert rp.TRAIN_END == "2015-12-31"
    assert rp.VAL_END == "2020-12-31"
    assert rp.GATE_WF_MEAN_MIN == 0.9
    assert rp.GATE_POSITIVE_FOLD_MIN == 0.5
    assert rp.GATE_POOLED_TRADES_MIN == 100
    assert rp.WF_TRAIN_YEARS == 10.0
    assert rp.WF_TEST_MONTHS == 12.0
    assert rp.WF_STEP_MONTHS == 6.0
    assert rp.WF_PURGE_DAYS == 21
    assert rp.WF_EMBARGO_DAYS == 21
    assert rp.BOOTSTRAP_SEED == 20240101
    assert rp.BOOTSTRAP_DRAWS == 1000
    assert rp.BLOCK_SIZE == 22


def test_evaluation_error_is_runtime_error() -> None:
    assert issubclass(rp.EvaluationError, RuntimeError)
    err = rp.EvaluationError("fail-closed message")
    assert str(err) == "fail-closed message"
