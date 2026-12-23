"""Synthetic unit tests for pure helpers in research/riskparity_001_eval.py."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from research.riskparity_001_eval import (
    backtest_sharpe,
    capped_normalise,
    correlation,
    fmt,
    lagged_volatility,
    pooled_test_returns,
)


def test_capped_normalise_basic():
    raw = np.array([1.0, 2.0, 3.0])
    w, _used, residual = capped_normalise(raw, cap=0.6)
    assert np.isclose(w.sum(), 1.0)
    assert (w <= 0.6 + 1e-9).all()
    assert residual >= 0.0


def test_capped_normalise_nonfinite_fails():
    with pytest.raises(RuntimeError):
        capped_normalise(np.array([1.0, np.nan]), cap=0.5)


def test_capped_normalise_zero_sum_fails():
    with pytest.raises(RuntimeError):
        capped_normalise(np.array([0.0, 0.0]), cap=0.5)


def test_lagged_volatility_shift():
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 103.0, 104.0]})
    vol = lagged_volatility(close, lookback=2)
    # first valid at index 2 (rolling 2 on returns then shift 1)
    assert vol.iloc[0].isna().all() or pd.isna(vol.iloc[0]["A"])
    assert not pd.isna(vol.iloc[-1]["A"])


def test_backtest_sharpe_short():
    assert math.isnan(backtest_sharpe(pd.Series([0.01])))


def test_backtest_sharpe_zero_vol():
    s = pd.Series([0.0, 0.0, 0.0])
    assert backtest_sharpe(s) == 0.0


def test_pooled_test_returns_empty():
    net = pd.Series([0.01, 0.02], index=pd.date_range("2020-01-01", periods=2, freq="D", tz="UTC"))
    out = pooled_test_returns(net, [])
    assert len(out) == 0


def test_correlation_degenerate():
    a = pd.Series([1.0, 1.0, 1.0])
    b = pd.Series([2.0, 2.0, 2.0])
    assert math.isnan(correlation(a, b))


def test_fmt_none_and_nan():
    assert fmt(None) == "n/a"
    assert fmt(float("nan")) == "n/a"
    assert fmt(1.234567, 2) == "1.23"