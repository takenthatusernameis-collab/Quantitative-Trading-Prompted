"""Regression guard for src/evaluation/sharpe.py.

That module implements the repository's canonical Sharpe convention
(``sharpe_ratio``) used by every promotion gate, drift flag and PSR quantity,
plus the backtest-baseline scale (``backtest_sharpe_ratio``). It had no
dedicated test file -- only indirect coverage via imports in other test
modules. These synthetic tests pin the closed forms, degenerate-input
behaviour (total functions that never raise), NaN/inf cleaning, and the
pinned constants the published numbers depend on.

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.evaluation import sharpe as sh

# --- pinned constants ---

def test_sharpe_convention_constants() -> None:
    assert sh.SHARPE_CONVENTION_ID == "arithmetic_annualized_rf0"
    assert sh.SHARPE_CONVENTION_RF_ANNUAL == 0.0
    assert sh.SHARPE_PERIODS_PER_YEAR == 252
    assert sh.BACKTEST_SHARPE_SCALE_ID == "cagr_annualized_rf2"
    assert sh.BACKTEST_SHARPE_RF_ANNUAL == 0.02


# --- _clean ---

def test_clean_removes_non_finite_and_flattens() -> None:
    arr = sh._clean([[1.0, np.nan], [2.0, np.inf], [3.0, -np.inf]])
    np.testing.assert_array_equal(arr, np.array([1.0, 2.0, 3.0]))


def test_clean_empty_stays_empty() -> None:
    assert sh._clean([]).size == 0
    assert sh._clean(np.array([])).size == 0


# --- sharpe_ratio closed form ---

def test_sharpe_ratio_closed_form() -> None:
    rf_annual = 0.0
    periods = 252
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    arr = sh._clean(rets)
    expected = (float(np.mean(arr)) * periods - rf_annual) / (
        float(np.std(arr, ddof=1)) * math.sqrt(periods)
    )
    assert sh.sharpe_ratio(rets, rf_annual=rf_annual, periods_per_year=periods) == pytest.approx(expected, rel=1e-12)


def test_sharpe_ratio_returns_zero_for_less_than_two() -> None:
    assert sh.sharpe_ratio(np.array([0.01])) == 0.0
    assert sh.sharpe_ratio(np.array([])) == 0.0


def test_sharpe_ratio_returns_zero_for_constant_series() -> None:
    assert sh.sharpe_ratio(np.full(50, 0.001)) == 0.0


def test_sharpe_ratio_negative_mean_gives_negative_sharpe() -> None:
    rets = np.array([-0.001, -0.002, 0.0, 0.001, -0.0005] * 20)
    assert sh.sharpe_ratio(rets) < 0.0


def test_sharpe_ratio_with_risk_free_rate() -> None:
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    rf_annual = 0.05
    arr = sh._clean(rets)
    expected = (float(np.mean(arr)) * 252 - rf_annual) / (
        float(np.std(arr, ddof=1)) * math.sqrt(252)
    )
    assert sh.sharpe_ratio(rets, rf_annual=rf_annual) == pytest.approx(expected, rel=1e-12)


def test_sharpe_ratio_total_on_degenerate_input() -> None:
    """The function is total: never raises on any degenerate input."""
    assert sh.sharpe_ratio(None) == 0.0
    assert sh.sharpe_ratio([np.nan, np.inf, -np.inf]) == 0.0
    assert sh.sharpe_ratio([1.0, np.nan, 2.0]) == pytest.approx(
        sh.sharpe_ratio([1.0, 2.0]), rel=1e-12
    )


# --- backtest_sharpe_ratio closed form ---

def test_backtest_sharpe_ratio_closed_form() -> None:
    rf_annual = 0.02
    periods = 252
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    arr = sh._clean(rets)
    growth = float(np.prod(1.0 + arr))
    cagr = growth ** (periods / arr.size) - 1.0
    vol = float(np.std(arr, ddof=1)) * math.sqrt(periods)
    expected = (cagr - rf_annual) / vol
    assert sh.backtest_sharpe_ratio(rets, rf_annual=rf_annual, periods_per_year=periods) == pytest.approx(expected, rel=1e-12)


def test_backtest_sharpe_ratio_returns_zero_for_less_than_two() -> None:
    assert sh.backtest_sharpe_ratio(np.array([0.01])) == 0.0
    assert sh.backtest_sharpe_ratio(np.array([])) == 0.0


def test_backtest_sharpe_ratio_returns_zero_for_constant_series() -> None:
    assert sh.backtest_sharpe_ratio(np.full(50, 0.001)) == 0.0


def test_backtest_sharpe_ratio_total_on_degenerate_input() -> None:
    assert sh.backtest_sharpe_ratio(None) == 0.0
    assert sh.backtest_sharpe_ratio([np.nan, np.inf]) == 0.0


# --- convention separation ---

def test_sharpe_ratio_differs_from_backtest_scale_on_same_data() -> None:
    """The two conventions are deliberately different and must not coincide."""
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    canonical = sh.sharpe_ratio(rets)
    backtest = sh.backtest_sharpe_ratio(rets)
    assert abs(canonical - backtest) > 1e-9


def test_sharpe_ratio_periods_per_year_scales_annualisation() -> None:
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    short = sh.sharpe_ratio(rets, periods_per_year=12)
    long = sh.sharpe_ratio(rets, periods_per_year=252)
    assert short != long
    assert np.isfinite(short) and np.isfinite(long)


def test_sharpe_ratio_nan_only_returns_zero() -> None:
    assert sh.sharpe_ratio(np.array([np.nan, np.nan])) == 0.0


def test_sharpe_ratio_infinite_vol_returns_zero() -> None:
    assert sh.sharpe_ratio(np.array([1e200, -1e200])) == 0.0


def test_sharpe_ratio_input_not_mutated() -> None:
    rets = np.array([0.001, -0.0005, 0.002, np.nan, np.inf])
    before = rets.copy()
    sh.sharpe_ratio(rets)
    assert bool(np.all((rets == before) | (np.isnan(rets) & np.isnan(before))))


def test_sharpe_ratio_accepts_list_and_tuple() -> None:
    data = [0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015]
    assert sh.sharpe_ratio(data) == sh.sharpe_ratio(tuple(data))
    assert np.isfinite(sh.sharpe_ratio(data))


def test_backtest_sharpe_ratio_growth_nonpositive_returns_zero() -> None:
    assert sh.backtest_sharpe_ratio(np.array([-0.5, -1.5])) == 0.0


def test_backtest_sharpe_ratio_periods_per_year_scales() -> None:
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    short = sh.backtest_sharpe_ratio(rets, periods_per_year=12)
    long = sh.backtest_sharpe_ratio(rets, periods_per_year=252)
    assert short != long


def test_backtest_sharpe_ratio_rf_annual_changes_result() -> None:
    rets = np.array([0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015] * 40)
    low = sh.backtest_sharpe_ratio(rets, rf_annual=0.0)
    high = sh.backtest_sharpe_ratio(rets, rf_annual=0.05)
    assert low != high


def test_backtest_sharpe_ratio_input_not_mutated() -> None:
    rets = np.array([0.001, -0.0005, 0.002, np.nan])
    before = rets.copy()
    sh.backtest_sharpe_ratio(rets)
    assert bool(np.all((rets == before) | (np.isnan(rets) & np.isnan(before))))


def test_backtest_sharpe_ratio_accepts_list_and_tuple() -> None:
    data = [0.001, -0.0005, 0.002, 0.0, -0.001, 0.0015]
    assert sh.backtest_sharpe_ratio(data) == sh.backtest_sharpe_ratio(tuple(data))
    assert np.isfinite(sh.backtest_sharpe_ratio(data))


def test_clean_preserves_order_and_drops_nonfinite() -> None:
    arr = sh._clean([np.inf, 2.0, np.nan, 1.0, -np.inf, 3.0])
    np.testing.assert_array_equal(arr, np.array([2.0, 1.0, 3.0]))


def test_sharpe_ratio_too_short_returns_zero() -> None:
    assert sh.sharpe_ratio([]) == 0.0
    assert sh.sharpe_ratio([0.001]) == 0.0


def test_sharpe_ratio_zero_dispersion_returns_zero() -> None:
    assert sh.sharpe_ratio([0.001] * 5) == 0.0


def test_backtest_sharpe_ratio_zero_growth_returns_zero() -> None:
    # a total loss (-1.0) makes growth 0 -> 0.0
    assert sh.backtest_sharpe_ratio([-1.0, 0.01, -0.02]) == 0.0
