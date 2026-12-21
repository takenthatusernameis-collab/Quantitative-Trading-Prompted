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
  profit-factor formatting.

The tests never read the canonical state, never write anything, never touch
data/raw, and never use the network.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.backtest.engine import format_metrics_table, split_periods

TRAIN_END = "2009-12-31"
VAL_END = "2017-12-31"
UTC = "UTC"


def _frames(start: str = "2009-01-01", end: str = "2018-01-02"):
    idx = pd.date_range(start, end, freq="D", tz=UTC)
    returns = pd.Series(0.01, index=idx)
    weights = pd.DataFrame(0.5, index=idx, columns=["A"])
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
