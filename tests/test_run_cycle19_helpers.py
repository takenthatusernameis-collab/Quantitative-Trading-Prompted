"""Offline tests for pure helpers in research/run_cycle19.py."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.run_cycle19 as r19


def test_fmt_none_and_nan():
    assert r19._fmt(None) == "N/A"
    assert r19._fmt(float("nan")) == "N/A"
    assert r19._fmt("abc") == "abc"
    assert r19._fmt(1.23456, 2) == "1.23"


def test_tail_metrics_empty():
    out = r19._tail_metrics(pd.Series([], dtype=float))
    assert all(np.isnan(v) for v in out.values())


def test_tail_metrics_basic():
    s = pd.Series([0.01, -0.02, 0.03, -0.01, 0.0])
    out = r19._tail_metrics(s)
    assert np.isfinite(out["var_95_daily"])
    assert np.isfinite(out["cvar_95_daily"])
    assert out["worst_day"] == s.min()


def test_apply_monthly_schedule_ffills():
    idx = pd.date_range("2024-01-29", "2024-02-02", freq="B")
    w = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=idx)
    out = r19._apply_monthly_schedule(w)
    assert out.shape == w.shape
    # month-end rows preserved; non-month-end forward-filled from prior month-end
    assert (out.index == w.index).all()


def test_frame_hash_deterministic():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0]})
    h1 = r19._frame_hash(df)
    h2 = r19._frame_hash(df.copy())
    assert h1 == h2
    assert len(h1) == 16


def test_evaluate_gates_all_pass():
    wf = {"mean_test_sharpe": 1.2, "pct_positive_sharpe": 0.75, "total_test_trades": 150}
    grid = {"n_thresholds_within": 3}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate1_wf_sharpe"] is True
    assert g["gate2_positive_rate"] is True
    assert g["gate3_pooled_trades"] is True
    assert g["gate4_plateau"] is True
    assert g["label"] == "Credible candidate for further validation"
    assert g["falsified"] is False


def test_evaluate_gates_gate1_fail():
    wf = {"mean_test_sharpe": 0.5, "pct_positive_sharpe": 0.75, "total_test_trades": 150}
    grid = {"n_thresholds_within": 3}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate1_wf_sharpe"] is False
    assert g["label"] == "Rejected/Failed"
    assert g["falsified"] is True


def test_evaluate_gates_gate2_fail():
    wf = {"mean_test_sharpe": 1.2, "pct_positive_sharpe": 0.4, "total_test_trades": 150}
    grid = {"n_thresholds_within": 3}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate2_positive_rate"] is False
    assert g["label"] == "Rejected/Failed"


def test_evaluate_gates_gate3_fail():
    wf = {"mean_test_sharpe": 1.2, "pct_positive_sharpe": 0.75, "total_test_trades": 50}
    grid = {"n_thresholds_within": 3}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate3_pooled_trades"] is False
    assert g["label"] == "Exploratory signal"


def test_evaluate_gates_gate4_fail():
    wf = {"mean_test_sharpe": 1.2, "pct_positive_sharpe": 0.75, "total_test_trades": 150}
    grid = {"n_thresholds_within": 1}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate4_plateau"] is False
    assert g["label"] == "Exploratory signal"


def test_evaluate_gates_nan_mean_sharpe():
    wf = {"mean_test_sharpe": float("nan"), "pct_positive_sharpe": 0.75, "total_test_trades": 150}
    grid = {"n_thresholds_within": 3}
    g = r19.evaluate_gates(wf, grid)
    assert g["gate1_wf_sharpe"] is False
    assert g["label"] == "Rejected/Failed"


def test_net_returns_basic():
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    close = pd.DataFrame({"A": [100.0 + i for i in range(10)], "B": [200.0 + i * 2 for i in range(10)]}, index=dates)
    weights = pd.DataFrame({"A": [0.5] * 10, "B": [0.5] * 10}, index=dates)
    net_ret, w_a, gross_ret, turnover = r19._net_returns(close, weights)
    assert len(net_ret) == 10
    assert len(w_a) == 10
    assert len(gross_ret) == 10
    assert len(turnover) == 10
    assert (turnover == 0.0).all()


def test_net_returns_zero_turnover():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 103.0, 104.0]}, index=dates)
    weights = pd.DataFrame({"A": [1.0] * 5}, index=dates)
    _net_ret, _w_a, _gross_ret, turnover = r19._net_returns(close, weights)
    assert (turnover == 0.0).all()


def test_net_returns_cost_applied():
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0]}, index=dates)
    weights = pd.DataFrame({"A": [0.0, 0.5, 1.0]}, index=dates)
    net_ret, _w_a, gross_ret, turnover = r19._net_returns(close, weights)
    assert turnover.iloc[1] > 0.0
    assert net_ret.iloc[1] < gross_ret.iloc[1]


def test_incumbent_overlay_basic():
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    gated = pd.DataFrame({"A": [0.5] * 10, "B": [0.5] * 10}, index=dates)
    asset_ret = pd.DataFrame({"A": [0.01] * 10, "B": [-0.01] * 10}, index=dates)
    out = r19._incumbent_overlay(gated, asset_ret)
    assert out.shape == gated.shape


def test_build_trade_log_empty():
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    weights = pd.DataFrame({"A": [0.5, 0.5, 0.5], "B": [0.5, 0.5, 0.5]}, index=dates)
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0], "B": [200.0, 201.0, 202.0]}, index=dates)
    log = r19._build_trade_log(weights, close)
    assert len(log) == 0


def test_build_trade_log_basic():
    dates = pd.date_range("2024-01-01", periods=4, freq="D")
    weights = pd.DataFrame({"A": [0.0, 0.5, 0.5, 0.0], "B": [0.0, 0.5, 0.5, 0.0]}, index=dates)
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 103.0], "B": [200.0, 201.0, 202.0, 203.0]}, index=dates)
    log = r19._build_trade_log(weights, close)
    assert len(log) > 0
    assert list(log.columns) == ["trade_id", "date", "symbol", "side", "weight_before", "weight_after", "weight_change", "price", "cost"]


def test_wf_table_basic():
    wf_df = pd.DataFrame([{
        "fold": 1, "train_start": "2024-01-01", "train_end": "2024-06-01",
        "test_start": "2024-06-02", "test_end": "2024-12-01",
        "train_sharpe": 1.0, "test_sharpe": 0.8, "test_ann_return": 0.05,
        "test_max_dd": -0.1, "test_trades": 10,
    }])
    table = r19._wf_table(wf_df)
    assert "2024-01-01" in table
    assert "0.8" in table


def test_grid_table_basic():
    grid_df = pd.DataFrame([{
        "vix_threshold": 30, "vix_exposure": 0.5, "train_sharpe": 1.0,
        "val_sharpe": 0.9, "test_sharpe": 0.8, "test_ann_return": 0.05,
        "test_max_dd": -0.1, "test_trades": 10, "test_turnover": 0.5,
        "test_sortino": 1.2, "rank": 1,
    }])
    table = r19._grid_table(grid_df)
    assert "30" in table
    assert "0.5" in table


def test_grid_heatmap_basic():
    grid_df = pd.DataFrame([{
        "vix_threshold": 30, "vix_exposure": 0.5, "test_sharpe": 0.8,
    }])
    heat = r19._grid_heatmap(grid_df)
    assert "30" in heat


def test_tail_metrics_single_value():
    s = pd.Series([0.05], dtype=float)
    out = r19._tail_metrics(s)
    assert np.isfinite(out["var_95_daily"])
    assert np.isfinite(out["cvar_95_daily"])
    assert out["worst_day"] == 0.05


def test_tail_metrics_constant():
    s = pd.Series([0.01, 0.01, 0.01, 0.01], dtype=float)
    out = r19._tail_metrics(s)
    assert np.isfinite(out["var_95_daily"])
    assert np.isfinite(out["cvar_95_daily"])
