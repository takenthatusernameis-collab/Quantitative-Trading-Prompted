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