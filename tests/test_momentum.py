"""Regression guard for src/features/momentum.py.

Time-series momentum feature engineering (12-month momentum, ranking,
top-decile selection, equal-weight construction, signal summary) had no
dedicated test file -- only indirect coverage via imports in other test
modules. These synthetic tests pin, on synthetic data only:

- compute_momentum closed form (shift/lookback, NaN where insufficient
  history, empty input passes through);
- rank_assets cross-sectional ranking (higher momentum = higher rank,
  NaN kept, same shape as input);
- select_top_decile boolean mask (threshold selection, small-universe
  single-best fallback, all-NA rows -> all False, empty input);
- build_weights equal-weight long-only construction (point-in-time shift
  by one session, zero selection -> zero weights, rows sum to 1);
- signal_summary tidy n_long / allocation summary per date.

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

from src.features.momentum import (
    build_weights,
    compute_momentum,
    rank_assets,
    select_top_decile,
    signal_summary,
)


def _index(n: int = 120) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D", tz=UTC)


def _prices(n: int = 120, n_assets: int = 4, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    data = 100.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, size=(n, n_assets)), axis=0))
    return pd.DataFrame(data, index=_index(n), columns=[f"A{i}" for i in range(n_assets)])


# --- compute_momentum ---


def test_compute_momentum_closed_form() -> None:
    prices = pd.DataFrame({"a": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]}, index=range(6))
    m = compute_momentum(prices, lookback=2, skip=1)
    # at index 3: shifted=price(2)=12, past=price(0)=10 -> 12/10 - 1 = 0.2
    assert abs(m.iloc[3, 0] - 0.2) < 1e-12
    assert m.iloc[:3].isna().all().all()


def test_compute_momentum_same_shape() -> None:
    prices = _prices(n=80, n_assets=3)
    m = compute_momentum(prices, lookback=20, skip=5)
    assert m.shape == prices.shape
    assert m.columns.equals(prices.columns)
    assert m.index.equals(prices.index)


def test_compute_momentum_empty() -> None:
    assert compute_momentum(pd.DataFrame(), lookback=252, skip=21).empty


def test_compute_momentum_lookback_exceeds_data_all_nan() -> None:
    prices = _prices(n=10, n_assets=3)
    m = compute_momentum(prices, lookback=252, skip=21)
    assert m.isna().all().all()
    assert m.shape == prices.shape


# --- rank_assets ---


def test_rank_assets_higher_momentum_higher_rank() -> None:
    m = pd.DataFrame({"a": [1.0, 5.0, 3.0], "b": [2.0, 4.0, 1.0]}, index=range(3))
    r = rank_assets(m)
    # row 0: a=1 -> rank 1, b=2 -> rank 2 (ascending=True)
    assert r.iloc[0, 0] == 1.0
    assert r.iloc[0, 1] == 2.0
    # row 1: a=5 -> rank 2, b=4 -> rank 1
    assert r.iloc[1, 0] == 2.0
    assert r.iloc[1, 1] == 1.0


def test_rank_assets_same_shape_and_index() -> None:
    m = _prices(n=60, n_assets=3)
    momentum = compute_momentum(m, lookback=10, skip=5)
    r = rank_assets(momentum)
    assert r.shape == momentum.shape
    assert r.index.equals(momentum.index)
    assert r.columns.equals(momentum.columns)


def test_rank_assets_nan_kept() -> None:
    m = pd.DataFrame({"a": [1.0, np.nan, 3.0], "b": [2.0, 4.0, np.nan]}, index=range(3))
    r = rank_assets(m)
    assert pd.isna(r.iloc[1, 0])
    assert pd.isna(r.iloc[2, 1])


# --- select_top_decile ---


def test_select_top_decile_boolean_mask() -> None:
    m = pd.DataFrame({"a": [1.0, 5.0, 3.0], "b": [2.0, 4.0, 1.0]}, index=range(3))
    mask = select_top_decile(m, top_fraction=0.5)
    assert mask.dtypes.apply(lambda d: d == bool).all()
    assert mask.shape == m.shape


def test_select_top_decile_small_universe_single_best() -> None:
    # 3 assets < 5 -> single best asset per period
    m = pd.DataFrame({"a": [1.0, 5.0, 3.0], "b": [2.0, 4.0, 1.0], "c": [3.0, 1.0, 2.0]}, index=range(3))
    mask = select_top_decile(m, top_fraction=0.5)
    assert mask.sum(axis=1).tolist() == [1.0, 1.0, 1.0]


def test_select_top_decile_all_na_row_all_false() -> None:
    m = pd.DataFrame({"a": [1.0, np.nan, 3.0], "b": [2.0, np.nan, 1.0]}, index=range(3))
    mask = select_top_decile(m, top_fraction=0.5)
    assert mask.iloc[1].tolist() == [False, False]


def test_select_top_decile_empty() -> None:
    mask = select_top_decile(pd.DataFrame(), top_fraction=0.5)
    assert mask.empty


def test_select_top_decile_top_fraction_zero_selects_max_only() -> None:
    # top_fraction=0.0: threshold = max * 1.0 = max, only the max asset selected
    m = pd.DataFrame(
        {
            "a": [1.0, 5.0, 3.0],
            "b": [2.0, 4.0, 1.0],
            "c": [3.0, 1.0, 2.0],
            "d": [0.0, 0.0, 4.0],
            "e": [2.0, 3.0, 1.0],
        },
        index=range(3),
    )
    mask = select_top_decile(m, top_fraction=0.0)
    assert mask.sum(axis=1).tolist() == [1.0, 1.0, 1.0]
    selected = [mask.columns[mask.loc[d]].tolist() for d in mask.index]
    assert selected == [["c"], ["a"], ["d"]]


# --- build_weights ---


def test_build_weights_equal_weight_and_sums_to_one() -> None:
    prices = _prices(n=100, n_assets=4)
    w = build_weights(prices, lookback=20, skip=5, top_fraction=0.5)
    nonzero = w[w > 0]
    if not nonzero.empty:
        row_sums = w.sum(axis=1)
        active = row_sums > 0
        np.testing.assert_allclose(row_sums[active], 1.0, atol=1e-12)


def test_build_weights_point_in_time_shift() -> None:
    prices = _prices(n=60, n_assets=3)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=0.5)
    # First row must be all zeros (shifted by one, no prior signal)
    assert (w.iloc[0] == 0.0).all()


def test_build_weights_all_assets_selected_top_fraction_one() -> None:
    # top_fraction=1.0 with n_assets >= 5: threshold = max * 0 = 0, all valid
    # momentum values selected -> every column has a weight on active rows
    prices = _prices(n=60, n_assets=6)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=1.0)
    active = w.sum(axis=1) > 0
    assert active.any()
    # On active rows every column has equal positive weight
    sub = w.loc[active]
    assert (sub > 0).all().all()
    np.testing.assert_allclose(sub.sum(axis=1), 1.0, atol=1e-12)


def test_build_weights_no_negative() -> None:
    prices = _prices(n=60, n_assets=3)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=0.5)
    assert (w >= 0.0).all().all()


# --- signal_summary ---


def test_signal_summary_columns_and_index() -> None:
    prices = _prices(n=60, n_assets=3)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=0.5)
    summary = signal_summary(w)
    assert list(summary.columns) == ["n_long", "allocation"]
    assert summary.index.equals(w.index)


def test_signal_summary_n_long_matches_positive_weights() -> None:
    prices = _prices(n=60, n_assets=3)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=0.5)
    summary = signal_summary(w)
    expected_n_long = (w > 0).sum(axis=1)
    pd.testing.assert_series_equal(summary["n_long"], expected_n_long, check_names=False)


def test_signal_summary_allocation_matches_weight_sum() -> None:
    prices = _prices(n=60, n_assets=3)
    w = build_weights(prices, lookback=10, skip=5, top_fraction=0.5)
    summary = signal_summary(w)
    expected_allocation = w.sum(axis=1)
    pd.testing.assert_series_equal(summary["allocation"], expected_allocation, check_names=False)


def test_signal_summary_zero_weights() -> None:
    weights = pd.DataFrame(0.0, index=range(5), columns=["a", "b", "c"])
    summary = signal_summary(weights)
    assert list(summary.columns) == ["n_long", "allocation"]
    assert summary.index.equals(weights.index)
    assert (summary["n_long"] == 0).all()
    assert (summary["allocation"] == 0.0).all()
