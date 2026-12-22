"""Regression guard for src/evaluation/risk.py.

Risk management overlays (volatility targeting, drawdown control, combined)
had zero test coverage despite being cited by
research/tsmomentum_rolling63_weakness_diagnosis.py for the same-session
volatility-estimate feedback finding. These tests pin, on synthetic data only:

- realized_vol_scale closed form (scale in (0,1], zero on zero vol, lag
  shifts estimate by one session, clip at 1.0 never exceeded);
- volatility_target_overlay returns net_ret Series and metrics dict, costs
  applied on weight changes;
- drawdown_control_overlay reduces exposure when drawdown exceeds threshold;
- combined_risk_overlay applies vol targeting then DD control;
- format_risk_summary / format_combined_risk_summary produce markdown tables;
- run_risk_overlays / run_combined_risk_overlays return dicts keyed by config.

The tests never read the canonical state, never write anything, and never
touch data/raw or the network.
"""

from __future__ import annotations

import sys
from datetime import UTC
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.backtest.engine import get_cost_params, get_risk_free_rate
from src.evaluation.risk import (
    combined_risk_overlay,
    drawdown_control_overlay,
    format_combined_risk_summary,
    format_risk_summary,
    realized_vol_scale,
    run_combined_risk_overlays,
    run_risk_overlays,
    volatility_target_overlay,
)


def _index(n: int = 120) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D", tz=UTC)


def _rets(
    n: int = 120, seed: int = 7, mu: float = 0.001, sigma: float = 0.01
) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mu, sigma, n), index=_index(n))


def _weights(n_assets: int = 3, n_sessions: int = 120, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    data = rng.uniform(0.0, 1.0, size=(n_sessions, n_assets))
    data = data / data.sum(axis=1, keepdims=True)
    return pd.DataFrame(
        data, index=_index(n_sessions), columns=[f"A{i}" for i in range(n_assets)]
    )


def _rets_df(
    n: int = 120, seed: int = 7, mu: float = 0.001, sigma: float = 0.01
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    data = rng.normal(mu, sigma, size=(n, 3))
    return pd.DataFrame(data, index=_index(n), columns=["A0", "A1", "A2"])


def _const_rets_df(n: int = 120, value: float = -0.02) -> pd.DataFrame:
    return pd.DataFrame(
        np.full((n, 3), value), index=_index(n), columns=["A0", "A1", "A2"]
    )


def test_realized_vol_scale_basic_range() -> None:
    rets = _rets()
    scale = realized_vol_scale(rets, target_vol=0.15, lookback=21)
    assert isinstance(scale, pd.Series)
    assert scale.index.equals(rets.index)
    nonzero = scale[scale != 0.0]
    assert (nonzero > 0).all()
    assert (nonzero <= 1.0).all()


def test_realized_vol_scale_zero_vol() -> None:
    constant = pd.Series(np.ones(100), index=_index(100))
    scale = realized_vol_scale(constant, target_vol=0.15, lookback=21)
    dropped = scale.dropna()
    assert (dropped == 0.0).all()


def test_realized_vol_scale_lag_shifts() -> None:
    rets = _rets(n=100)
    base = realized_vol_scale(
        rets, target_vol=0.15, lookback=21, lag_vol_estimate=False
    )
    lagged = realized_vol_scale(
        rets, target_vol=0.15, lookback=21, lag_vol_estimate=True
    )
    base_nonzero = base[base != 0.0]
    lag_nonzero = lagged[lagged != 0.0]
    assert len(lag_nonzero) == len(base_nonzero) - 1
    assert np.allclose(lag_nonzero.values, base_nonzero.values[:-1], atol=1e-12)


def test_realized_vol_scale_clip_upper() -> None:
    rets = _rets(sigma=0.0001)
    scale = realized_vol_scale(rets, target_vol=0.15, lookback=21)
    dropped = scale.dropna()
    assert (dropped <= 1.0 + 1e-12).all()


def test_volatility_target_overlay_returns() -> None:
    rets = _rets()
    weights = _weights()
    net_ret, metrics = volatility_target_overlay(
        rets, weights, target_vol=0.15, vol_lookback=21
    )
    assert isinstance(net_ret, pd.Series)
    assert net_ret.index.equals(rets.index)
    assert isinstance(metrics, dict)
    assert "sharpe_ratio" in metrics
    assert "max_drawdown" in metrics


def test_drawdown_control_overlay_reduces_exposure() -> None:
    rets = pd.Series(-0.02, index=_index(100))
    weights = _weights(n_sessions=100)
    net_ret, metrics = drawdown_control_overlay(
        rets, weights, dd_threshold=0.05, reduction_factor=0.5
    )
    assert isinstance(net_ret, pd.Series)
    assert isinstance(metrics, dict)


def test_combined_risk_overlay_returns() -> None:
    rets = _rets()
    weights = _weights()
    net_ret, metrics = combined_risk_overlay(
        rets, weights, target_vol=0.15, vol_lookback=21, dd_threshold=0.15
    )
    assert isinstance(net_ret, pd.Series)
    assert net_ret.index.equals(rets.index)
    assert isinstance(metrics, dict)


def test_format_risk_summary_markdown() -> None:
    results = {
        "vol_target_0.15": {
            "net_ret": pd.Series([0.001] * 10, index=_index(10)),
            "metrics": {
                "sharpe_ratio": 1.0,
                "annualized_return": 0.1,
                "max_drawdown": -0.05,
                "sortino_ratio": 1.2,
                "profit_factor": 1.5,
                "trade_count": 5,
            },
        },
    }
    baseline = {
        "sharpe_ratio": 0.8,
        "annualized_return": 0.08,
        "max_drawdown": -0.08,
        "sortino_ratio": 1.0,
        "profit_factor": 1.2,
        "trade_count": 4,
    }
    out = format_risk_summary(results, baseline)
    assert "Risk Overlay Results" in out
    assert "| Overlay | Sharpe |" in out
    assert "| **Baseline** |" in out
    assert "| vol_target_0.15 |" in out


def test_format_combined_risk_summary_markdown() -> None:
    results = {
        "combined_vol_0.15_dd_0.15": {
            "net_ret": pd.Series([0.001] * 10, index=_index(10)),
            "metrics": {
                "sharpe_ratio": 1.0,
                "annualized_return": 0.1,
                "max_drawdown": -0.05,
                "sortino_ratio": 1.2,
                "profit_factor": 1.5,
                "trade_count": 5,
            },
        },
    }
    baseline = {
        "sharpe_ratio": 0.8,
        "annualized_return": 0.08,
        "max_drawdown": -0.08,
        "sortino_ratio": 1.0,
        "profit_factor": 1.2,
        "trade_count": 4,
    }
    out = format_combined_risk_summary(results, baseline, lookback=21)
    assert "Combined Risk Overlay Results" in out
    assert "| Overlay | Sharpe |" in out
    assert "| **Baseline** |" in out
    assert "| combined_vol_0.15_dd_0.15 |" in out
    assert "DD < -30%?" in out


def test_run_risk_overlays_keys() -> None:
    rets = _rets()
    weights = _weights()
    results = run_risk_overlays(
        rets, weights, vol_targets=(0.10, 0.15), dd_thresholds=(0.15, 0.20)
    )
    assert "vol_target_0.1" in results
    assert "vol_target_0.15" in results
    assert "dd_control_0.15" in results
    assert "dd_control_0.2" in results
    for data in results.values():
        assert "net_ret" in data
        assert "metrics" in data


def test_run_combined_risk_overlays_keys() -> None:
    rets = _rets()
    weights = _weights()
    results = run_combined_risk_overlays(
        rets, weights, vol_targets=(0.10, 0.15), dd_thresholds=(0.15, 0.20)
    )
    assert "combined_vol_0.1_dd_0.15" in results
    assert "combined_vol_0.15_dd_0.2" in results
    for data in results.values():
        assert "net_ret" in data
        assert "metrics" in data


def test_realized_vol_scale_flat_then_volatile_segments() -> None:
    n_flat, n_vol = 40, 60
    rets = pd.Series(
        np.concatenate(
            [np.zeros(n_flat), np.random.default_rng(3).normal(0.0, 0.02, n_vol)]
        ),
        index=_index(n_flat + n_vol),
    )
    scale = realized_vol_scale(rets, target_vol=0.15, lookback=21)
    assert len(scale) == n_flat + n_vol
    assert (scale.iloc[:n_flat] == 0.0).all()
    assert scale.iloc[n_flat - 1] == 0.0
    assert scale.iloc[n_flat] > 0.0
    assert (scale.iloc[n_flat:] > 0.0).all()
    assert (scale.iloc[n_flat:] <= 1.0).all()


def test_realized_vol_scale_lookback_longer_than_series_is_zero() -> None:
    rets = _rets(n=10)
    scale = realized_vol_scale(rets, target_vol=0.15, lookback=252)
    assert len(scale) == 10
    assert (scale == 0.0).all()


def test_realized_vol_scale_single_observation_is_zero() -> None:
    scale = realized_vol_scale(_rets(n=1), target_vol=0.15, lookback=21)
    assert len(scale) == 1
    assert scale.iloc[0] == 0.0


def test_volatility_target_overlay_matches_manual_composition() -> None:
    rets = _rets_df(n=120, seed=5, sigma=0.01)
    weights = _weights(n_sessions=120, seed=9)
    net_ret, metrics = volatility_target_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    port = (weights * rets).sum(axis=1)
    scale = realized_vol_scale(port, 0.15, 21)
    scaled = weights.mul(scale, axis=0)
    changes = scaled.diff().abs().sum(axis=1)
    expected = (scaled * rets).sum(axis=1) - changes * 0.0003
    pd.testing.assert_series_equal(
        net_ret.iloc[1:], expected.iloc[1:], check_names=False, rtol=0, atol=1e-12
    )
    assert metrics["avg_exposure"] == pytest.approx(float(scale.mean()), abs=1e-12)
    assert metrics["trade_count"] == int((changes.iloc[1:] > 1e-10).sum())


def test_volatility_target_overlay_zero_volatility_flat_portfolio() -> None:
    rets = pd.Series(np.zeros(60), index=_index(60))
    weights = _weights(n_sessions=60, seed=2)
    net_ret, metrics = volatility_target_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    assert (net_ret.iloc[1:] == 0.0).all()
    assert metrics["avg_exposure"] == 0.0
    assert metrics["trade_count"] == 0
    assert metrics["annualized_volatility"] == 0.0
    assert metrics["avg_daily_turnover"] == 0.0


def test_volatility_target_overlay_matches_manual_composition_including_first_row() -> (
    None
):
    rets = _rets_df(n=60, seed=21)
    weights = _weights(n_sessions=60, seed=22)
    net_ret, metrics = volatility_target_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    port = (weights * rets).sum(axis=1)
    scale = realized_vol_scale(port, 0.15, 21)
    scaled = weights.mul(scale, axis=0)
    changes = scaled.diff().abs().sum(axis=1)
    expected = (scaled * rets).sum(axis=1) - changes * 0.0003
    pd.testing.assert_series_equal(
        net_ret, expected, check_names=False, rtol=0, atol=1e-12
    )
    assert metrics["avg_exposure"] == pytest.approx(float(scale.mean()), abs=1e-12)


def test_drawdown_control_overlay_no_breach_exposure_unity() -> None:
    rets = pd.DataFrame(
        np.tile(np.array([[0.01], [-0.005]]), (50, 3)),
        index=_index(100),
        columns=["A0", "A1", "A2"],
    )
    weights = _weights(n_sessions=100, seed=4)
    net_ret, metrics = drawdown_control_overlay(
        rets,
        weights,
        dd_threshold=0.05,
        reduction_factor=0.5,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    expected = (weights * rets).sum(axis=1) - weights.diff().abs().sum(axis=1) * 0.0003
    port = (weights * rets).sum(axis=1)
    pd.testing.assert_series_equal(
        net_ret.iloc[1:], expected.iloc[1:], check_names=False, rtol=0, atol=1e-12
    )
    assert metrics["avg_exposure"] == pytest.approx(1.0, abs=1e-12)
    cum = (1 + port).cumprod()
    assert float((cum / cum.expanding().max() - 1.0).min()) > -0.05


def test_drawdown_control_overlay_breach_closed_form() -> None:
    rets = _const_rets_df(80, -0.02)
    weights = _weights(n_sessions=80, seed=6)
    net_ret, metrics = drawdown_control_overlay(
        rets,
        weights,
        dd_threshold=0.05,
        reduction_factor=0.5,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    port = (weights * rets).sum(axis=1)
    cum = (1 + port).cumprod()
    dd = cum / cum.expanding().max() - 1.0
    scale = pd.Series(1.0, index=rets.index)
    scale[dd < -0.05] = 0.5
    scaled = weights.mul(scale, axis=0)
    expected = (scaled * rets).sum(axis=1) - scaled.diff().abs().sum(axis=1) * 0.0003
    pd.testing.assert_series_equal(
        net_ret.iloc[1:], expected.iloc[1:], check_names=False, rtol=0, atol=1e-12
    )
    assert (scale.iloc[10:] == 0.5).all()
    assert metrics["avg_exposure"] < 1.0
    dd = net_ret.iloc[1:].cumprod() / net_ret.iloc[1:].cumprod().cummax() - 1.0
    assert float(dd.min()) < -0.05


def test_combined_risk_overlay_matches_vol_when_no_drawdown() -> None:
    rets = pd.DataFrame(
        np.tile(np.array([[0.01], [-0.005]]), (50, 3)),
        index=_index(100),
        columns=["A0", "A1", "A2"],
    )
    weights = _weights(n_sessions=100, seed=8)
    combined_net, combined_metrics = combined_risk_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        dd_threshold=0.999,
        reduction_factor=0.5,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    vol_net, vol_metrics = volatility_target_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    pd.testing.assert_series_equal(
        combined_net.iloc[1:], vol_net.iloc[1:], check_names=False, rtol=0, atol=1e-12
    )
    assert combined_metrics == vol_metrics


def test_format_risk_summary_defaults_and_nonfinite_profit_factor() -> None:
    results = {
        "missing_keys": {"net_ret": _rets(n=10), "metrics": {}},
        "inf_pf": {
            "net_ret": _rets(n=10),
            "metrics": {
                "sharpe_ratio": 0.5,
                "annualized_return": 0.05,
                "max_drawdown": -0.02,
                "sortino_ratio": 0.6,
                "profit_factor": np.inf,
                "trade_count": 3,
            },
        },
        "str_pf": {"net_ret": _rets(n=10), "metrics": {"profit_factor": "-"}},
    }
    out = format_risk_summary(results, {})
    assert "## Risk Overlay Results" in out
    assert "| **Baseline** | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.00 | 0 |" in out
    assert "| missing_keys | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.00 | 0 |" in out
    assert "| inf_pf | 0.5000 | 0.0500 | -0.0200 | 0.6000 | inf | 3 |" in out
    assert "| str_pf | 0.0000 | 0.0000 | 0.0000 | 0.0000 | - | 0 |" in out


def test_format_risk_summary_empty_results_only_baseline() -> None:
    out = format_risk_summary(
        {}, {"sharpe_ratio": 1.0, "annualized_return": 0.1, "max_drawdown": -0.05}
    )
    data_rows = [
        line
        for line in out.splitlines()
        if line.startswith("| ")
        and not line.startswith("| Overlay")
        and not line.startswith("|---")
        and not line.startswith("| **Baseline**")
    ]
    assert data_rows == []
    assert "| **Baseline** | 1.0000 | 0.1000 | -0.0500 | 0.0000 | 0.00 | 0 |" in out


def test_format_combined_risk_summary_drawdown_boundary() -> None:
    def metrics(dd: float) -> dict:
        return {
            "sharpe_ratio": 1.0,
            "annualized_return": 0.1,
            "max_drawdown": dd,
            "sortino_ratio": 1.2,
            "profit_factor": 1.5,
            "trade_count": 5,
        }

    results = {
        "at_threshold": {"net_ret": _rets(n=10), "metrics": metrics(-0.30)},
        "inside": {"net_ret": _rets(n=10), "metrics": metrics(-0.29)},
        "below": {"net_ret": _rets(n=10), "metrics": metrics(-0.31)},
    }
    out = format_combined_risk_summary(results, metrics(-0.30), lookback=21)
    assert "## Combined Risk Overlay Results (Lookback=21)" in out
    assert (
        "| at_threshold | 1.0000 | 0.1000 | -0.3000 | 1.2000 | 1.50 | 5 | No |" in out
    )
    assert "| inside | 1.0000 | 0.1000 | -0.2900 | 1.2000 | 1.50 | 5 | Yes |" in out
    assert "| below | 1.0000 | 0.1000 | -0.3100 | 1.2000 | 1.50 | 5 | No |" in out
    assert (
        "| **Baseline** | 1.0000 | 0.1000 | -0.3000 | 1.2000 | 1.50 | 5 | No |" in out
    )


def test_run_risk_overlays_empty_sequences_and_lag_pass_through() -> None:
    rets = _rets_df(n=120, seed=13)
    weights = _weights(n_sessions=120, seed=14)
    assert run_risk_overlays(rets, weights, vol_targets=(), dd_thresholds=()) == {}
    plain = run_risk_overlays(rets, weights, vol_targets=(0.15,), dd_thresholds=(0.20,))
    lagged = run_risk_overlays(
        rets, weights, vol_targets=(0.15,), dd_thresholds=(0.20,), lag_vol_estimate=True
    )
    assert list(plain) == list(lagged)
    assert not plain["vol_target_0.15"]["net_ret"].equals(
        lagged["vol_target_0.15"]["net_ret"]
    )


def test_run_combined_risk_overlays_single_combo_equals_direct() -> None:
    rets = _rets_df(n=100, seed=17)
    weights = _weights(n_sessions=100, seed=18)
    commission_bps, slippage_bps = get_cost_params()
    rf_annual = get_risk_free_rate()
    results = run_combined_risk_overlays(
        rets, weights, vol_targets=(0.15,), dd_thresholds=(0.10,)
    )
    assert list(results) == ["combined_vol_0.15_dd_0.1"]
    direct_net, direct_metrics = combined_risk_overlay(
        rets,
        weights,
        target_vol=0.15,
        dd_threshold=0.10,
        commission_bps=commission_bps,
        slippage_bps=slippage_bps,
        rf_annual=rf_annual,
    )
    pd.testing.assert_series_equal(
        results["combined_vol_0.15_dd_0.1"]["net_ret"],
        direct_net,
        check_names=False,
        rtol=0,
        atol=0,
    )
    assert results["combined_vol_0.15_dd_0.1"]["metrics"] == direct_metrics


def test_series_returns_with_string_weight_columns_is_aligned() -> None:
    """Regression test for the Series-returns + string-column-weights alignment defect.

    The documented input shape is a date-indexed ``pd.Series`` of returns with
    string-column (asset-name) weights.  Previously ``weights * daily_ret``
    aligned the Series index with the weight *columns*, yielding an all-NaN
    frame whose row sum was 0.0, so the overlay silently returned a flat
    zero-return book with zero exposure.  Row-wise alignment via
    ``weights.mul(daily_ret, axis=0)`` makes the documented contract work.
    """
    rets = _rets(n=80, seed=31)
    weights = _weights(n_sessions=80, seed=32)
    net_ret, metrics = volatility_target_overlay(
        rets,
        weights,
        target_vol=0.15,
        vol_lookback=21,
        commission_bps=1.0,
        slippage_bps=2.0,
    )
    port = weights.mul(rets, axis=0).sum(axis=1)
    scale = realized_vol_scale(port, 0.15, 21)
    scaled = weights.mul(scale, axis=0)
    changes = scaled.diff().abs().sum(axis=1)
    expected = scaled.mul(rets, axis=0).sum(axis=1) - changes * 0.0003
    pd.testing.assert_series_equal(
        net_ret.iloc[1:], expected.iloc[1:], check_names=False, rtol=0, atol=1e-12
    )
    assert metrics["avg_exposure"] == pytest.approx(float(scale.mean()), abs=1e-12)
    assert float(net_ret.iloc[1:].abs().sum()) > 0.0
    assert metrics["avg_exposure"] > 0.0


def test_combined_risk_overlay_dd_control_reduces_exposure_on_breach() -> None:
    # Strongly declining returns force a post-vol-targeting drawdown breach, so
    # DD control must further cut exposure versus vol-only.  The combined
    # overlay applies vol targeting first, then DD control on breach.
    rng = np.random.default_rng(5)
    rets = pd.Series(-0.003 + rng.normal(0.0, 0.002, 200), index=_index(200))
    weights = _weights(n_sessions=200, seed=9)
    vol_net, vol_metrics = volatility_target_overlay(
        rets, weights, target_vol=0.15, vol_lookback=21,
        commission_bps=1.0, slippage_bps=2.0,
    )
    comb_net, comb_metrics = combined_risk_overlay(
        rets, weights, target_vol=0.15, vol_lookback=21,
        dd_threshold=0.05, reduction_factor=0.5,
        commission_bps=1.0, slippage_bps=2.0,
    )
    assert comb_metrics["avg_exposure"] <= vol_metrics["avg_exposure"] + 1e-12
    assert float(comb_net.abs().sum()) > 0.0
    assert list(comb_net.index) == list(vol_net.index)
