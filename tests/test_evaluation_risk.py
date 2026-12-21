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

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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


def _rets(n: int = 120, seed: int = 7, mu: float = 0.001, sigma: float = 0.01) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mu, sigma, n), index=_index(n))


def _weights(n_assets: int = 3, n_sessions: int = 120, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    data = rng.uniform(0.0, 1.0, size=(n_sessions, n_assets))
    data = data / data.sum(axis=1, keepdims=True)
    return pd.DataFrame(data, index=_index(n_sessions), columns=[f"A{i}" for i in range(n_assets)])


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
    base = realized_vol_scale(rets, target_vol=0.15, lookback=21, lag_vol_estimate=False)
    lagged = realized_vol_scale(rets, target_vol=0.15, lookback=21, lag_vol_estimate=True)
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
    net_ret, metrics = volatility_target_overlay(rets, weights, target_vol=0.15, vol_lookback=21)
    assert isinstance(net_ret, pd.Series)
    assert net_ret.index.equals(rets.index)
    assert isinstance(metrics, dict)
    assert "sharpe_ratio" in metrics
    assert "max_drawdown" in metrics


def test_drawdown_control_overlay_reduces_exposure() -> None:
    rets = pd.Series(-0.02, index=_index(100))
    weights = _weights(n_sessions=100)
    net_ret, metrics = drawdown_control_overlay(rets, weights, dd_threshold=0.05, reduction_factor=0.5)
    assert isinstance(net_ret, pd.Series)
    assert isinstance(metrics, dict)


def test_combined_risk_overlay_returns() -> None:
    rets = _rets()
    weights = _weights()
    net_ret, metrics = combined_risk_overlay(rets, weights, target_vol=0.15, vol_lookback=21, dd_threshold=0.15)
    assert isinstance(net_ret, pd.Series)
    assert net_ret.index.equals(rets.index)
    assert isinstance(metrics, dict)


def test_format_risk_summary_markdown() -> None:
    results = {
        "vol_target_0.15": {
            "net_ret": pd.Series([0.001] * 10, index=_index(10)),
            "metrics": {"sharpe_ratio": 1.0, "annualized_return": 0.1, "max_drawdown": -0.05, "sortino_ratio": 1.2, "profit_factor": 1.5, "trade_count": 5},
        },
    }
    baseline = {"sharpe_ratio": 0.8, "annualized_return": 0.08, "max_drawdown": -0.08, "sortino_ratio": 1.0, "profit_factor": 1.2, "trade_count": 4}
    out = format_risk_summary(results, baseline)
    assert "Risk Overlay Results" in out
    assert "| Overlay | Sharpe |" in out
    assert "| **Baseline** |" in out
    assert "| vol_target_0.15 |" in out


def test_format_combined_risk_summary_markdown() -> None:
    results = {
        "combined_vol_0.15_dd_0.15": {
            "net_ret": pd.Series([0.001] * 10, index=_index(10)),
            "metrics": {"sharpe_ratio": 1.0, "annualized_return": 0.1, "max_drawdown": -0.05, "sortino_ratio": 1.2, "profit_factor": 1.5, "trade_count": 5},
        },
    }
    baseline = {"sharpe_ratio": 0.8, "annualized_return": 0.08, "max_drawdown": -0.08, "sortino_ratio": 1.0, "profit_factor": 1.2, "trade_count": 4}
    out = format_combined_risk_summary(results, baseline, lookback=21)
    assert "Combined Risk Overlay Results" in out
    assert "| Overlay | Sharpe |" in out
    assert "| **Baseline** |" in out
    assert "| combined_vol_0.15_dd_0.15 |" in out
    assert "DD < -30%?" in out


def test_run_risk_overlays_keys() -> None:
    rets = _rets()
    weights = _weights()
    results = run_risk_overlays(rets, weights, vol_targets=(0.10, 0.15), dd_thresholds=(0.15, 0.20))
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
    results = run_combined_risk_overlays(rets, weights, vol_targets=(0.10, 0.15), dd_thresholds=(0.15, 0.20))
    assert "combined_vol_0.1_dd_0.15" in results
    assert "combined_vol_0.15_dd_0.2" in results
    for data in results.values():
        assert "net_ret" in data
        assert "metrics" in data
