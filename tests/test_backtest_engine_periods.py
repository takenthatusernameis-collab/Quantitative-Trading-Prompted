"""Regression guard for src/backtest/engine.py::split_periods.

The train/validation/test period splitter had no direct test reference -- only
indirect coverage through backtest/simulation integration tests. These synthetic
tests pin, on synthetic data only:

- boundary inclusivity (train_end and val_end inclusive, test strictly after
  val_end) and an exact, ordered, non-overlapping partition of the inputs;
- empty early/late periods still returning all three keys with matching empty
  weights slices;
- custom train_end/val_end boundaries;
- no mutation of the caller's returns/weights;
- weights sliced with the same index as their returns;
- ``format_metrics_table`` empty-period placeholder rows and float/string
  profit-factor formatting;
- ``compute_metrics`` closed forms for empty input, non-positive
  ``periods_per_year``, exact zero volatility, single observation, all-negative
  and mixed returns, the trade-count threshold, average exposure, the
  ``periods_per_year`` scaling, and input non-mutation; a strict-xfail contract
  pins the constant-series numerical gap (floating-point std instead of the
  fail-closed zero).

The tests never read the canonical state, never write anything, never touch
data/raw, and never use the network.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.backtest.engine import compute_metrics, format_metrics_table, split_periods

TRAIN_END = "2009-12-31"
VAL_END = "2017-12-31"
UTC = "UTC"


def _frames(start: str = "2009-01-01", end: str = "2018-01-02"):
    idx = pd.date_range(start, end, freq="D", tz=UTC)
    returns = pd.Series(0.01, index=idx)
    weights = pd.DataFrame(0.5, index=idx, columns=["A"])
    return returns, weights


def _metric_inputs(returns_values, weight_rows):
    index = pd.date_range("2020-01-01", periods=len(returns_values), freq="D", tz=UTC)
    returns = pd.Series(returns_values, index=index)
    weights = pd.DataFrame(weight_rows, index=index, columns=["A", "B"])
    return returns, weights


def test_split_periods_boundaries_are_inclusive_and_partition_inputs():
    returns, weights = _frames()
    periods = split_periods(returns, weights)

    train = periods["train"]
    validation = periods["validation"]
    test = periods["test"]

    assert train["returns"].index.max() == pd.Timestamp(TRAIN_END, tz=UTC)
    assert validation["returns"].index.min() == pd.Timestamp("2010-01-01", tz=UTC)
    assert validation["returns"].index.max() == pd.Timestamp(VAL_END, tz=UTC)
    assert test["returns"].index.min() == pd.Timestamp("2018-01-01", tz=UTC)

    combined_returns = pd.concat(
        [train["returns"], validation["returns"], test["returns"]]
    )
    combined_weights = pd.concat(
        [train["weights"], validation["weights"], test["weights"]]
    )
    pd.testing.assert_series_equal(combined_returns, returns)
    pd.testing.assert_frame_equal(combined_weights, weights)

    disjoint = (
        train["returns"].index.isin(validation["returns"].index).sum()
        + train["returns"].index.isin(test["returns"].index).sum()
        + validation["returns"].index.isin(test["returns"].index).sum()
    )
    assert disjoint == 0


def test_split_periods_empty_periods_retain_all_keys():
    returns, weights = _frames(start="2018-01-01", end="2018-01-05")
    periods = split_periods(returns, weights)

    assert periods["train"]["returns"].empty
    assert periods["train"]["weights"].empty
    assert periods["validation"]["returns"].empty
    assert periods["validation"]["weights"].empty
    assert len(periods["test"]["returns"]) == 5
    pd.testing.assert_frame_equal(periods["test"]["weights"], weights)


def test_split_periods_custom_boundaries():
    returns, weights = _frames(start="2020-01-01", end="2020-12-31")
    periods = split_periods(
        returns, weights, train_end="2020-06-30", val_end="2020-12-31"
    )

    assert periods["train"]["returns"].index.max() == pd.Timestamp(
        "2020-06-30", tz=UTC
    )
    assert periods["validation"]["returns"].index.min() == pd.Timestamp(
        "2020-07-01", tz=UTC
    )
    assert periods["validation"]["returns"].index.max() == pd.Timestamp(
        "2020-12-31", tz=UTC
    )
    assert periods["test"]["returns"].empty


def test_split_periods_does_not_mutate_inputs():
    returns, weights = _frames()
    returns_before = returns.copy(deep=True)
    weights_before = weights.copy(deep=True)

    split_periods(returns, weights)

    pd.testing.assert_series_equal(returns, returns_before)
    pd.testing.assert_frame_equal(weights, weights_before)


def test_split_periods_slices_weights_with_matching_index():
    returns, weights = _frames()
    periods = split_periods(returns, weights)

    for name in ("train", "validation", "test"):
        assert periods[name]["weights"].index.equals(
            periods[name]["returns"].index
        )
        assert len(periods[name]["weights"]) == len(periods[name]["returns"])


def test_format_metrics_table_empty_period_placeholder():
    metrics = {"empty": {}}
    output = format_metrics_table(metrics)

    assert "| Period | Total Return | Ann. Return | Ann. Vol | Sharpe | Sortino | " in output
    assert "| empty | - | - | - | - | - | - | - | - | - | - |" in output


def test_format_metrics_table_float_profit_factor_formatted():
    metrics = {
        "p": {
            "total_return": 0.1,
            "annualized_return": 0.2,
            "annualized_volatility": 0.3,
            "sharpe_ratio": 0.4,
            "sortino_ratio": 0.5,
            "max_drawdown": 0.6,
            "annualized_turnover": 1.5,
            "trade_count": 42,
            "profit_factor": 1.234,
        }
    }
    output = format_metrics_table(metrics)

    assert (
        "| p | 0.1000 | 0.2000 | 0.3000 | 0.4000 | 0.5000 | 0.6000 | 1.50 | 42 | 1.23 |"
        in output
    )


def test_format_metrics_table_string_profit_factor_passthrough():
    metrics = {
        "p": {
            "total_return": 0.0,
            "annualized_return": 0.0,
            "annualized_volatility": 0.0,
            "sharpe_ratio": 0.0,
            "sortino_ratio": 0.0,
            "max_drawdown": 0.0,
            "annualized_turnover": 0.0,
            "trade_count": 0,
            "profit_factor": "N/A",
        }
    }
    output = format_metrics_table(metrics)

    assert "| p | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.00 | 0 | N/A |" in output

def test_split_periods_single_row_on_train_boundary():
    returns, weights = _frames()
    only = returns.iloc[[0]].copy()
    only_weights = weights.iloc[[0]].copy()
    periods = split_periods(
        only, only_weights, train_end="2009-01-01", val_end="2017-12-31"
    )

    assert len(periods["train"]["returns"]) == 1
    assert len(periods["validation"]["returns"]) == 0
    assert len(periods["test"]["returns"]) == 0
    pd.testing.assert_series_equal(
        periods["train"]["returns"], only
    )
    pd.testing.assert_frame_equal(periods["train"]["weights"], only_weights)


def test_split_periods_duplicate_index_preserves_all_rows():
    returns, weights = _frames()
    duplicated_index = returns.index.append(returns.index[:2])
    duplicated_values = np.concatenate(
        [returns.to_numpy(), returns.to_numpy()[:2]]
    )
    returns_dup = pd.Series(duplicated_values, index=duplicated_index)
    duplicated_weights = np.concatenate(
        [weights.to_numpy(), weights.to_numpy()[:2]]
    )
    weights_dup = pd.DataFrame(
        duplicated_weights,
        index=duplicated_index,
        columns=weights.columns,
    )

    periods = split_periods(returns_dup, weights_dup)

    assert (
        len(periods["train"]["returns"])
        + len(periods["validation"]["returns"])
        + len(periods["test"]["returns"])
    ) == len(returns_dup)
    assert len(periods["train"]["returns"]) == len(
        returns_dup[returns_dup.index <= pd.Timestamp(TRAIN_END, tz=UTC)]
    )
    assert len(periods["validation"]["returns"]) == len(
        returns_dup[
            (returns_dup.index > pd.Timestamp(TRAIN_END, tz=UTC))
            & (returns_dup.index <= pd.Timestamp(VAL_END, tz=UTC))
        ]
    )
    assert len(periods["test"]["returns"]) == len(
        returns_dup[returns_dup.index > pd.Timestamp(VAL_END, tz=UTC)]
    )


def test_split_periods_unsorted_index_preserves_relative_order():
    returns, weights = _frames()
    order = [100, 3, 57, 91, 2, 88, 41, 66, 12, 77, 29, 54, 8, 95, 17, 63]
    ordered_index = returns.index[order]
    returns_unsorted = returns.loc[ordered_index]
    weights_unsorted = weights.loc[ordered_index]

    periods = split_periods(returns_unsorted, weights_unsorted)

    pd.testing.assert_series_equal(
        periods["train"]["returns"], returns_unsorted.loc[returns_unsorted.index <= pd.Timestamp(TRAIN_END, tz=UTC)]
    )
    pd.testing.assert_series_equal(
        periods["validation"]["returns"],
        returns_unsorted.loc[
            (returns_unsorted.index > pd.Timestamp(TRAIN_END, tz=UTC))
            & (returns_unsorted.index <= pd.Timestamp(VAL_END, tz=UTC))
        ],
    )
    pd.testing.assert_series_equal(
        periods["test"]["returns"],
        returns_unsorted.loc[returns_unsorted.index > pd.Timestamp(VAL_END, tz=UTC)],
    )
    assert len(periods["train"]["weights"]) == len(periods["train"]["returns"])


def test_format_metrics_table_missing_profit_factor_defaults_to_na():
    metrics = {
        "p": {
            "total_return": 0.1,
            "annualized_return": 0.2,
            "annualized_volatility": 0.3,
            "sharpe_ratio": 0.4,
            "sortino_ratio": 0.5,
            "max_drawdown": 0.6,
            "annualized_turnover": 1.5,
            "trade_count": 7,
        }
    }
    output = format_metrics_table(metrics)

    assert "| p | 0.1000 | 0.2000 | 0.3000 | 0.4000 | 0.5000 | 0.6000 | 1.50 | 7 | N/A |" in output


def test_format_metrics_table_empty_metrics_returns_header_only():
    output = format_metrics_table({})

    assert output.startswith("| Period | Total Return |")
    assert "|--------|-------------|" in output
    lines = output.splitlines()
    assert len(lines) == 2


def test_compute_metrics_empty_returns_returns_empty_dict():
    empty_returns = pd.Series([], dtype=float, index=pd.DatetimeIndex([], tz=UTC))

    assert compute_metrics(empty_returns, pd.DataFrame(), 1e-4, 2e-4, 0.0) == {}


def test_compute_metrics_rejects_nonpositive_periods_per_year():
    returns, weights = _metric_inputs([0.01, 0.02], [[1.0, 0.0], [1.0, 0.0]])

    for invalid in (0, -1, -252):
        with pytest.raises(ValueError, match="periods_per_year must be positive"):
            compute_metrics(returns, weights, 1e-4, 2e-4, 0.0, periods_per_year=invalid)


def test_compute_metrics_exact_zero_volatility_fails_closed():
    returns, weights = _metric_inputs([0.0] * 10, [[0.5, 0.0]] * 10)

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0)

    assert metrics["total_return"] == 0.0
    assert metrics["annualized_volatility"] == 0.0
    assert metrics["sharpe_ratio"] == 0.0
    assert metrics["sortino_ratio"] == 0.0
    assert metrics["max_drawdown"] == 0.0
    assert metrics["avg_daily_turnover"] == 0.0
    assert metrics["trade_count"] == 0
    assert metrics["profit_factor"] == "inf"
    assert metrics["avg_exposure"] == pytest.approx(0.5)


def test_compute_metrics_single_observation_fails_closed():
    returns, weights = _metric_inputs([0.02], [[1.0, 0.0]])

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0)

    assert metrics["total_return"] == pytest.approx(0.02)
    assert metrics["annualized_volatility"] == 0.0
    assert metrics["sharpe_ratio"] == 0.0
    assert metrics["sortino_ratio"] == 0.0
    assert metrics["max_drawdown"] == 0.0
    assert metrics["avg_daily_turnover"] == 0.0
    assert metrics["trade_count"] == 0
    assert metrics["profit_factor"] == "inf"
    assert metrics["avg_exposure"] == pytest.approx(1.0)


def test_compute_metrics_all_negative_returns_profit_factor_zero_and_sortino_matches_sharpe():
    returns_values = [-0.02, -0.01, -0.03, -0.015, -0.025]
    returns, weights = _metric_inputs(returns_values, [[1.0, 0.0]] * 5)

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0)

    total_return = float(np.prod(1.0 + returns) - 1.0)
    ann_return = (1.0 + total_return) ** (252 / len(returns)) - 1.0
    ann_vol = float(returns.std() * np.sqrt(252))
    downside_vol = float(returns[returns < 0].std() * np.sqrt(252))

    assert metrics["total_return"] == pytest.approx(total_return)
    assert metrics["annualized_return"] == pytest.approx(ann_return)
    assert metrics["annualized_volatility"] == pytest.approx(ann_vol)
    assert metrics["sharpe_ratio"] == pytest.approx(ann_return / ann_vol)
    assert metrics["sortino_ratio"] == pytest.approx(ann_return / downside_vol)
    assert metrics["sortino_ratio"] == pytest.approx(metrics["sharpe_ratio"])
    assert metrics["max_drawdown"] == pytest.approx(
        (1.0 + total_return) / (1.0 + returns_values[0]) - 1.0
    )
    assert metrics["profit_factor"] == 0.0
    assert metrics["avg_daily_turnover"] == 0.0
    assert metrics["trade_count"] == 0
    assert metrics["avg_exposure"] == pytest.approx(1.0)


def test_compute_metrics_mixed_returns_closed_form():
    returns_values = [0.02, -0.01, 0.03, -0.005, 0.015, -0.02]
    returns, weights = _metric_inputs(returns_values, [[1.0, 0.0]] * 6)
    rf, ppy = 0.02, 252

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, rf, periods_per_year=ppy)

    total_return = float(np.prod(1.0 + returns) - 1.0)
    ann_return = (1.0 + total_return) ** (ppy / len(returns)) - 1.0
    ann_vol = float(returns.std() * np.sqrt(ppy))
    downside_vol = float(returns[returns < 0].std() * np.sqrt(ppy))

    cumulative, peak, max_drawdown = 1.0, 1.0, 0.0
    for value in returns:
        cumulative *= 1.0 + float(value)
        peak = max(peak, cumulative)
        max_drawdown = min(max_drawdown, cumulative / peak - 1.0)

    assert metrics["total_return"] == pytest.approx(total_return)
    assert metrics["annualized_return"] == pytest.approx(ann_return)
    assert metrics["annualized_volatility"] == pytest.approx(ann_vol)
    assert metrics["sharpe_ratio"] == pytest.approx((ann_return - rf) / ann_vol)
    assert metrics["sortino_ratio"] == pytest.approx((ann_return - rf) / downside_vol)
    assert metrics["max_drawdown"] == pytest.approx(max_drawdown)
    assert metrics["profit_factor"] == pytest.approx(
        float(returns[returns > 0].sum() / -returns[returns < 0].sum())
    )
    assert metrics["avg_daily_turnover"] == 0.0
    assert metrics["trade_count"] == 0
    assert metrics["avg_exposure"] == pytest.approx(1.0)


def test_compute_metrics_trade_count_threshold_and_turnover():
    returns_values = [0.01, -0.01, 0.02, -0.02, 0.01]
    weight_rows = [
        [0.5, 0.0],
        [0.5, 0.0],
        [0.500000000001, 0.0],
        [0.500000001, 0.0],
        [0.500000001, 0.0],
    ]
    returns, weights = _metric_inputs(returns_values, weight_rows)

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0)

    assert metrics["trade_count"] == 1
    assert metrics["avg_daily_turnover"] == pytest.approx((1e-12 + 1e-9) / 5, rel=1e-2)
    assert metrics["annualized_turnover"] == pytest.approx(
        metrics["avg_daily_turnover"] * 252
    )


def test_compute_metrics_average_exposure_uses_abs_weight_mean():
    clean_returns, clean_weights = _metric_inputs(
        [0.01] * 6,
        [[0.5, 0.0], [0.0, 0.5], [0.6, 0.3], [0.0, 0.0], [0.4, 0.4], [0.5, 0.5]],
    )
    clean = compute_metrics(clean_returns, clean_weights, 1e-4, 2e-4, 0.0)
    assert clean["avg_exposure"] == pytest.approx(3.7 / 6)

    signed_returns, signed_weights = _metric_inputs(
        [0.01, 0.02], [[0.6, -0.2], [0.0, 0.0]]
    )
    signed = compute_metrics(signed_returns, signed_weights, 1e-4, 2e-4, 0.0)
    assert signed["avg_exposure"] == pytest.approx(0.4)


def test_compute_metrics_periods_per_year_scales_annualization():
    returns_values = [0.02, -0.01, 0.03, -0.005, 0.015, -0.02]
    weight_rows = [
        [0.5, 0.0],
        [0.0, 0.5],
        [0.6, 0.3],
        [0.0, 0.0],
        [0.4, 0.4],
        [0.5, 0.5],
    ]
    returns, weights = _metric_inputs(returns_values, weight_rows)

    m252 = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0, periods_per_year=252)
    m365 = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0, periods_per_year=365)

    total_return = float(np.prod(1.0 + returns) - 1.0)
    assert m365["annualized_return"] == pytest.approx(
        (1.0 + total_return) ** (365 / len(returns)) - 1.0
    )
    assert m365["annualized_volatility"] == pytest.approx(
        m252["annualized_volatility"] * np.sqrt(365 / 252)
    )
    assert m365["annualized_turnover"] == pytest.approx(
        m252["annualized_turnover"] * (365 / 252)
    )
    assert m365["avg_daily_turnover"] == pytest.approx(m252["avg_daily_turnover"])
    assert m365["trade_count"] == m252["trade_count"]


def test_compute_metrics_does_not_mutate_inputs():
    returns, weights = _metric_inputs(
        [0.02, -0.01, 0.03], [[1.0, 0.0], [0.5, 0.5], [0.2, 0.8]]
    )
    returns_before = returns.copy(deep=True)
    weights_before = weights.copy(deep=True)

    compute_metrics(returns, weights, 1e-4, 2e-4, 0.02)

    pd.testing.assert_series_equal(returns, returns_before)
    pd.testing.assert_frame_equal(weights, weights_before)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "compute_metrics lacks the exact-constant-series guard present in "
        "src/evaluation/sharpe.py: a perfectly constant positive return series "
        "has std ~1e-17 from floating-point summation, so ann_vol is ~2.9e-17 "
        "instead of 0.0 and sharpe is ~3.9e17 instead of the fail-closed 0.0"
    ),
)
def test_compute_metrics_constant_positive_returns_fail_closed_zero_sharpe():
    returns, weights = _metric_inputs([0.01] * 10, [[1.0, 0.0]] * 10)

    metrics = compute_metrics(returns, weights, 1e-4, 2e-4, 0.0)

    assert metrics["annualized_volatility"] == 0.0
    assert metrics["sharpe_ratio"] == 0.0
