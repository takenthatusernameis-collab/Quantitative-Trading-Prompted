"""Synthetic unit tests for pure helpers in research/riskparity_001_eval.py."""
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

from research.riskparity_001_eval import (
    BASELINE,
    EVAL_START,
    backtest_sharpe,
    breakeven_cost,
    build_weights,
    capped_normalise,
    correlation,
    evaluate_config,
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
    # fewer than three overlapping observations is also degenerate
    assert math.isnan(correlation(pd.Series([1.0, 2.0]), pd.Series([3.0, 4.0])))


def test_fmt_none_and_nan():
    assert fmt(None) == "n/a"
    assert fmt(float("nan")) == "n/a"
    assert fmt(1.234567, 2) == "1.23"


def _synthetic_close(n_days=220, n_assets=3, seed=7):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n_days, tz="UTC")
    rets = rng.normal(0.0005, 0.01, size=(n_days, n_assets))
    close = 100.0 * np.exp(np.cumsum(rets, axis=0))
    return pd.DataFrame(close, index=dates, columns=[f"A{i}" for i in range(n_assets)])


def test_build_weights_sums_to_one_and_respects_cap():
    close = _synthetic_close()
    w, meta = build_weights(close, lookback=21, cap=0.4)
    invested = w.sum(axis=1) > 0
    assert invested.any()
    assert np.allclose(w.sum(axis=1)[invested], 1.0, atol=1e-9)
    assert (w <= 0.4 + 1e-9).all().all()
    assert meta["max_weight"] <= 0.4 + 1e-9
    assert meta["n_segments"] >= 1


def test_build_weights_lagged_from_next_session():
    close = _synthetic_close()
    w, meta = build_weights(close, lookback=21, cap=0.4)
    first_signal = pd.Timestamp(meta["first_signal_date"], tz="UTC")
    first_effective = pd.Timestamp(meta["first_effective_date"], tz="UTC")
    assert first_effective > first_signal
    sig_pos = close.index.get_loc(first_signal)
    assert close.index[sig_pos + 1] == first_effective
    # weights only become nonzero at the first effective date (lagged book)
    assert (w.loc[:first_signal].sum(axis=1) == 0).all()
    assert (w.loc[first_effective:].sum(axis=1) > 0).any()


def test_build_weights_nonfinite_fails_closed():
    close = _synthetic_close()
    close.loc[:, :] = np.nan
    with pytest.raises(RuntimeError):
        build_weights(close, lookback=21, cap=0.4)


def test_build_weights_empty_fails_closed():
    empty = pd.DataFrame(
        index=pd.DatetimeIndex([], tz="UTC"), columns=["A0", "A1", "A2"]
    )
    with pytest.raises(RuntimeError):
        build_weights(empty, lookback=21, cap=0.4)


def test_build_weights_zero_volatility_asset_invested():
    close = _synthetic_close()
    close["A1"] = 100.0  # zero volatility -> clipped vol, still investable
    w, _ = build_weights(close, lookback=21, cap=0.4)
    invested = w.sum(axis=1) > 0
    assert invested.any()
    assert np.allclose(w.sum(axis=1)[invested], 1.0, atol=1e-9)
def test_breakeven_cost_returns_structure():
    close = _synthetic_close(n_days=260)
    splits = [{"test_start": "2020-06-01", "test_end": "2020-12-31"}]
    out = breakeven_cost(close, lookback=21, cap=0.4, splits=splits)
    assert isinstance(out, dict)
    assert "erosion_bps" in out
    assert "gate1_flip_bps" in out
    assert "sharpe_at_0bps" in out
    assert isinstance(out["grid_bps"], list) and len(out["grid_bps"]) > 0


def test_breakeven_cost_empty_splits_yields_empty_curve():
    close = _synthetic_close(n_days=260)
    out = breakeven_cost(close, lookback=21, cap=0.4, splits=[])
    assert out["grid_bps"] == []
    assert out["erosion_bps"] == 0.0
    assert out["gate1_flip_bps"] is None
    assert out["gate2_flip_bps"] is None


def test_breakeven_cost_internal_consistency():
    close = _synthetic_close(n_days=260)
    splits = [{"test_start": "2020-06-01", "test_end": "2020-12-31"}]
    out = breakeven_cost(close, lookback=21, cap=0.4, splits=splits)
    grid = out["grid_bps"]
    sharpes = out["grid_mean_sharpe"]
    assert len(grid) == len(sharpes)
    if out["erosion_bps"] == 0.0:
        assert all(s <= 0 for s in sharpes)
    else:
        expected = max(b for b, s in zip(grid, sharpes) if s > 0)
        assert out["erosion_bps"] == expected
    for key in ("gate1_flip_bps", "gate2_flip_bps"):
        flip = out[key]
        assert flip is None or flip in grid


def _long_close(start="2000-01-03", end="2024-12-31", n_assets=7, seed=11):
    """A long panel spanning the pre-registered train/validation/test boundary."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end, tz="UTC")
    rets = rng.normal(0.0004, 0.012, size=(len(dates), n_assets))
    close = 100.0 * np.exp(np.cumsum(rets, axis=0))
    return pd.DataFrame(close, index=dates, columns=[f"S{i}" for i in range(n_assets)])


def _three_folds():
    return [
        {"test_start": "2021-01-01", "test_end": "2022-06-30"},
        {"test_start": "2022-07-01", "test_end": "2023-06-30"},
        {"test_start": "2023-07-01", "test_end": "2024-12-31"},
    ]


def test_evaluate_config_happy_path_structure_and_gates():
    close = _long_close()
    splits = _three_folds()
    result = evaluate_config(
        close, lookback=63, cap=0.30, splits=splits, cost=0.0003
    )

    assert result["lookback"] == 63
    assert result["cap"] == 0.30
    assert result["is_baseline"] is ((63, 0.30) == BASELINE)
    assert result["n_folds"] == len(splits)
    assert len(result["folds"]) == len(splits)

    # net returns cover exactly the pre-registered evaluation window
    window = close.loc[close.index >= pd.Timestamp(EVAL_START, tz="UTC")]
    assert result["net_ret"].index.equals(window.index)
    assert result["oos_returns"].index.isin(result["net_ret"].index).all()
    assert len(result["oos_returns"]) > 0

    # the constructed book is fully invested and sums to one where invested
    invested = result["weights"].sum(axis=1) > 0
    assert invested.any()
    assert np.allclose(result["weights"].sum(axis=1)[invested], 1.0, atol=1e-9)
    assert result["weight_meta"]["invested_sessions"] == int(invested.sum())

    # the three pre-registered gates are present and aggregate consistently
    assert set(result["gates"]) == {
        "wf_mean_oos_sharpe",
        "positive_fold_rate",
        "pooled_oos_trades",
    }
    assert result["gates_passed"] == all(g["passed"] for g in result["gates"].values())
    assert result["gates"]["wf_mean_oos_sharpe"]["value"] == pytest.approx(
        result["wf_mean_test_sharpe"]
    )

    # per-split metrics exist for train/validation/test and the test split is non-empty
    assert set(result["split_metrics"]) == {"train", "validation", "test"}
    assert result["split_metrics"]["test"]["sessions"] > 0
    assert result["split_metrics"]["train"]["sessions"] > 0
    assert result["split_metrics"]["validation"]["sessions"] > 0


def test_evaluate_config_fails_when_window_precedes_eval_start():
    # Entire panel predates the pre-registered evaluation start, so no book
    # can be formed and the evaluation must fail closed.
    close = _long_close(start="1998-01-01", end="2004-12-31")
    with pytest.raises(RuntimeError):
        evaluate_config(
            close, lookback=63, cap=0.30, splits=_three_folds(), cost=0.0003
        )


def test_evaluate_config_skips_folds_with_fewer_than_two_sessions():
    close = _long_close()
    splits = _three_folds() + [{"test_start": "2021-03-01", "test_end": "2021-03-01"}]
    result = evaluate_config(
        close, lookback=63, cap=0.30, splits=splits, cost=0.0003
    )
    assert result["n_folds"] == len(splits) - 1
    assert len(result["folds"]) == len(splits) - 1


def test_capped_normalise_cap_too_low_fails():
    with pytest.raises(RuntimeError):
        capped_normalise(np.array([1.0, 1.0]), cap=0.4)


def test_backtest_sharpe_positive():
    s = pd.Series([0.01] * 10)
    v = backtest_sharpe(s)
    assert isinstance(v, float)


def test_correlation_short():
    a = pd.Series([1.0, 2.0])
    b = pd.Series([3.0, 4.0])
    assert math.isnan(correlation(a, b))


def test_fmt_nan():
    assert fmt(float("nan")) == "n/a"


def test_fmt_precision():
    assert fmt(1.23456789, digits=3) == "1.235"
