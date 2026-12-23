"""Regression guard for src/evaluation/utils.py.

Shared evaluation utilities had zero test coverage despite being imported by
multiple evaluation modules. These tests pin, on synthetic data only:

- ``annualize_return`` closed form (empty -> 0.0, exact compounding);
- ``max_drawdown`` (empty -> 0.0, all-gains -> 0.0, declining -> negative,
  drawdown measured from the running peak);
- ``compute_running_drawdown`` (non-positive peak resets to current NAV,
  running peak is all-time high, new drawdown is min of previous and current);
- ``split_by_periods`` partitions returns and weights into non-overlapping
  train / validation / test slices that cover the full index.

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

from src.backtest.engine import compute_metrics, get_cost_params, get_risk_free_rate
from src.evaluation import utils as utils_mod
from src.evaluation.utils import (
    annualize_return,
    compute_running_drawdown,
    load_settings,
    max_drawdown,
    period_metrics,
    split_by_periods,
)


def _index(n: int = 100) -> pd.DatetimeIndex:
    return pd.date_range("2008-01-01", periods=n, freq="D", tz=UTC)


def _rets(n: int = 100, seed: int = 7, mu: float = 0.001, sigma: float = 0.01) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(mu, sigma, n), index=_index(n))


def test_annualize_return_empty_is_zero() -> None:
    assert annualize_return(pd.Series(dtype=float)) == 0.0


def test_annualize_return_closed_form() -> None:
    rets = pd.Series([0.01] * 252, index=_index(252))
    result = annualize_return(rets, periods=252)
    expected = (1.01 ** 252) - 1.0
    assert abs(result - expected) < 1e-9


def test_annualize_return_single_period() -> None:
    rets = pd.Series([0.05], index=_index(1))
    assert annualize_return(rets, periods=252) == (1.05 ** 252) - 1.0


def test_max_drawdown_empty_is_zero() -> None:
    assert max_drawdown(pd.Series(dtype=float)) == 0.0


def test_max_drawdown_all_gains_is_zero() -> None:
    rets = pd.Series([0.01, 0.02, 0.03], index=_index(3))
    assert max_drawdown(rets) == 0.0


def test_max_drawdown_declining_is_negative() -> None:
    rets = pd.Series([-0.01, -0.02, -0.03], index=_index(3))
    dd = max_drawdown(rets)
    assert dd < 0.0


def test_max_drawdown_measured_from_running_peak() -> None:
    # 10% gain then 10% loss: NAV 1.0 -> 1.1 -> 0.99, DD = 0.99/1.1 - 1 = -0.1
    rets = pd.Series([0.10, -0.10], index=_index(2))
    dd = max_drawdown(rets)
    expected = 0.99 / 1.10 - 1.0
    assert abs(dd - expected) < 1e-12


def test_compute_running_drawdown_nonpositive_peak_resets() -> None:
    peak, dd = compute_running_drawdown(0.0, 100.0, -0.5)
    assert peak == 100.0
    assert dd == 0.0


def test_compute_running_drawdown_running_peak_is_all_time_high() -> None:
    peak, dd = compute_running_drawdown(100.0, 120.0, -0.05)
    assert peak == 120.0
    assert dd == min(-0.05, 120.0 / 120.0 - 1.0)


def test_compute_running_drawdown_new_peak_then_fall() -> None:
    peak1, dd1 = compute_running_drawdown(100.0, 120.0, -0.05)
    assert peak1 == 120.0
    peak2, dd2 = compute_running_drawdown(peak1, 90.0, dd1)
    assert peak2 == 120.0
    expected_dd = min(-0.05, 90.0 / 120.0 - 1.0)
    assert abs(dd2 - expected_dd) < 1e-12


def test_split_by_periods_partitions_full_index() -> None:
    rets = _rets(100)
    wts = pd.DataFrame({"a": range(100)}, index=rets.index)
    result = split_by_periods(rets, wts, train_end="2008-01-31", val_end="2008-02-29")
    assert set(result.keys()) == {"train", "validation", "test"}
    for key in ("train", "validation", "test"):
        assert set(result[key].keys()) == {"returns", "weights"}
        assert len(result[key]["returns"]) == len(result[key]["weights"])
    n_split = sum(len(result[k]["returns"]) for k in result)
    assert n_split == len(rets)
    assert all(len(v["returns"]) > 0 for v in result.values())


def test_split_by_periods_returns_and_weights_aligned() -> None:
    rets = _rets(100)
    wts = pd.DataFrame({"a": range(100)}, index=rets.index)
    result = split_by_periods(rets, wts, train_end="2008-01-31", val_end="2008-02-29")
    for key in ("train", "validation", "test"):
        assert result[key]["returns"].index.equals(result[key]["weights"].index)


def test_annualize_return_all_zeros_is_zero() -> None:
    rets = pd.Series([0.0] * 252, index=_index(252))
    assert annualize_return(rets, periods=252) == 0.0


def test_max_drawdown_single_element_is_zero() -> None:
    rets = pd.Series([0.05], index=_index(1))
    assert max_drawdown(rets) == 0.0


def test_compute_running_drawdown_unchanged_peak() -> None:
    peak, dd = compute_running_drawdown(120.0, 120.0, -0.05)
    assert peak == 120.0
    assert dd == -0.05


def test_period_metrics_matches_compute_metrics_closed_form() -> None:
    rets = pd.Series([0.01, -0.02, 0.03, -0.01, 0.02], index=_index(5))
    wts = pd.DataFrame({"SPY": [0.5, 0.5, 1.0, 0.0, 0.5]}, index=rets.index)
    result = period_metrics(rets, wts)
    commission, slippage = get_cost_params()
    rf = get_risk_free_rate()
    expected = compute_metrics(rets, wts, commission, slippage, rf)
    assert set(result) == set(expected)
    for key in expected:
        assert result[key] == expected[key], key


def test_period_metrics_empty_returns_fail_closed_empty_dict() -> None:
    assert period_metrics(pd.Series(dtype=float), pd.DataFrame()) == {}


def test_period_metrics_flat_series_zero_vol_and_sharpe() -> None:
    rets = pd.Series([0.0] * 5, index=_index(5))
    wts = pd.DataFrame({"SPY": [0.5] * 5}, index=rets.index)
    result = period_metrics(rets, wts)
    assert result["annualized_volatility"] == 0.0
    assert result["sharpe_ratio"] == 0.0
    assert result["sortino_ratio"] == 0.0
    assert result["max_drawdown"] == 0.0
    assert result["total_return"] == 0.0


def test_load_settings_reads_committed_defaults() -> None:
    settings = load_settings()
    assert isinstance(settings, dict)
    assert settings["backtest"]["default_commission_bps"] == 1.0
    assert settings["backtest"]["default_slippage_bps"] == 2.0
    assert settings["evaluation"]["risk_free_rate_annual"] == 0.02


def test_load_settings_missing_config_raises(tmp_path, monkeypatch) -> None:
    empty_root = tmp_path / "empty_repo"
    empty_root.mkdir()
    monkeypatch.setattr(utils_mod, "_project_root", lambda: empty_root)
    with pytest.raises(FileNotFoundError):
        utils_mod.load_settings()


def test_annualize_return_negative_returns_closed_form() -> None:
    rets = pd.Series([-0.01] * 252, index=_index(252))
    assert abs(annualize_return(rets, periods=252) - ((0.99 ** 252) - 1.0)) < 1e-12


def test_max_drawdown_measured_from_all_time_peak_after_recovery() -> None:
    rets = pd.Series([0.10, -0.05, 0.20, -0.30], index=_index(4))
    dd = max_drawdown(rets)
    peak = 1.10 * 0.95 * 1.20
    trough = peak * 0.70
    expected = trough / peak - 1.0
    assert abs(dd - expected) < 1e-12


def test_compute_running_drawdown_negative_peak_resets() -> None:
    peak, dd = compute_running_drawdown(-1.0, 50.0, -0.3)
    assert peak == 50.0
    assert dd == 0.0


def test_compute_running_drawdown_zero_peak_resets() -> None:
    peak, dd = compute_running_drawdown(0.0, 0.0, -0.2)
    assert peak == 0.0
    assert dd == 0.0


def test_compute_running_drawdown_keeps_more_negative_prev() -> None:
    peak, dd = compute_running_drawdown(100.0, 99.0, -0.20)
    assert peak == 100.0
    assert dd == -0.20
