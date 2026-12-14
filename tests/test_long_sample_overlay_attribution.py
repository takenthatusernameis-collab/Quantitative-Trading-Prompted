"""Offline tests for the long-sample overlay attribution helpers.

No network, no data mutation: every test uses synthetic frames or reads the
committed configuration read-only.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.long_sample_overlay_attribution as tool
from src.evaluation.sharpe import sharpe_ratio


def _weights(rows):
    return pd.DataFrame(
        rows,
        index=pd.date_range("2020-01-01", periods=len(rows), freq="B", tz="UTC"),
        columns=["AAA", "BBB"],
    )


def test_own_cost_net_path_charges_own_turnover():
    weights = _weights([[0.5, 0.5], [0.5, 0.5], [0.25, 0.25]])
    asset_ret = _weights([[0.01, 0.0], [-0.02, 0.01], [0.03, -0.01]])
    path = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.0003)

    gross = [0.005, 0.5 * -0.02 + 0.5 * 0.01, 0.25 * 0.03 + 0.25 * -0.01]
    turnover = [0.0, 0.0, 0.5]
    expected = [g - t * 0.0003 for g, t in zip(gross, turnover)]
    assert np.allclose(path.to_numpy(), expected)


def test_decompose_chain_telescopes_exactly():
    comp = {
        "base": 1.0,
        "gated": 2.0,
        "vol_targeted": 1.5,
        "dd_scaled": 1.5,
        "combined": 1.5,
    }
    result = tool.decompose_chain(comp)
    assert result["effects"]["filter_effect"] == 1.0
    assert result["effects"]["vol_overlay_effect"] == -0.5
    assert result["effects"]["drawdown_overlay_effect"] == 0.0
    assert result["effects"]["gross_exposure_cap_effect"] == 0.0
    assert result["residual"] == 0.0


def test_rolling_compounded_matches_brute_force():
    returns = np.array([0.01, -0.02, 0.005, 0.03, -0.01, 0.002])
    window = 3
    rolled = tool.rolling_compounded(returns, window)
    expected = [
        float(np.prod(1.0 + returns[i : i + window]) - 1.0)
        for i in range(len(returns) - window + 1)
    ]
    assert np.allclose(rolled, expected, atol=1e-15)
    assert len(rolled) == len(returns) - window + 1


def test_percentile_rank_is_inclusive():
    values = np.array([0.0, 1.0, 2.0, 3.0])
    assert tool.percentile_rank(values, 3.0) == 100.0
    assert tool.percentile_rank(values, 0.0) == 25.0
    assert tool.percentile_rank(values, 1.0) == 50.0
    assert tool.percentile_rank(np.array([]), 0.0) != tool.percentile_rank(values, 0.0)


def test_annualised_turnover_matches_manual_sum():
    weights = _weights([[0.5, 0.5], [0.5, 0.5], [0.25, 0.25]])
    turnover = tool.annualised_turnover(weights)
    expected = (0.0 + 0.0 + 0.5) / 3 * 252
    assert abs(turnover - expected) < 1e-12


def test_cost_model_matches_frozen_config():
    with open(tool.CONFIG_CAND) as fh:
        cfg = yaml.safe_load(fh)
    assert float(cfg["cost_model"]["total_round_trip_bps"]) == tool.COST_BPS
    assert tool.COST_PER_UNIT == tool.COST_BPS / 10000.0


def test_layer_chain_metrics_uses_canonical_sharpe():
    net_paths = {
        "base": pd.Series([0.001, -0.002, 0.003, 0.001]),
        "gated": pd.Series([0.001, -0.002, 0.003, 0.001]),
        "vol_targeted": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
        "dd_scaled": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
        "combined": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
    }
    metrics = tool.layer_chain_metrics(net_paths)
    assert metrics["sharpe"]["base"] == sharpe_ratio(net_paths["base"])
    assert abs(metrics["residual"]) <= 1e-12


def test_compounded_empty_returns_zeroish():
    assert tool.compounded([]) == 0.0
    assert tool.compounded([0.01, -0.01]) == (1.01 * 0.99 - 1.0)


def test_rolling_compounded_window_one_identity():
    returns = np.array([0.01, -0.02, 0.03])
    rolled = tool.rolling_compounded(returns, 1)
    assert np.allclose(rolled, returns, atol=1e-15)
    assert len(rolled) == len(returns)


def test_percentile_rank_empty_nan():
    import math
    assert math.isnan(tool.percentile_rank(np.array([]), 1.0))


def test_decompose_chain_residual_zero():
    comp = {"base": 0.05, "gated": 0.04, "vol_targeted": 0.045, "dd_scaled": 0.045, "combined": 0.046}
    out = tool.decompose_chain(comp)
    assert abs(out["residual"]) <= 1e-15
    assert abs(sum(out["effects"].values()) + comp["base"] - comp["combined"]) <= 1e-15


def test_distribution_shape_and_bounds():
    vals = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    d = tool.distribution(vals)
    assert d["count"] == 5
    assert d["min"] == 0.0
    assert d["max"] == 4.0
    assert d["negative_fraction"] == 0.0


def test_own_cost_net_path_zero_cost_equals_gross():
    weights = _weights([[0.5, 0.5], [0.25, 0.25]])
    asset_ret = _weights([[0.01, 0.0], [0.02, -0.01]])
    path = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.0)
    gross = (weights * asset_ret).sum(axis=1)
    assert np.allclose(path.to_numpy(), gross.to_numpy())


def test_layer_chain_metrics_window_slice():
    net_paths = {
        "base": pd.Series([0.001, -0.002, 0.003, 0.001, 0.002]),
        "gated": pd.Series([0.001, -0.002, 0.003, 0.001, 0.002]),
        "vol_targeted": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
        "dd_scaled": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
        "combined": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
    }
    m = tool.layer_chain_metrics(net_paths, window=3)
    assert len(m["compounded"]) == 5
    assert abs(m["residual"]) <= 1e-12
