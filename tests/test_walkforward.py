"""Regression guard for src/evaluation/walkforward.py.

Pins the deterministic walk-forward split construction and aggregation used
by the pre-registered candidate evaluations. Synthetic inputs only; no state
reads, no writes, no ``data/raw``, no network.
"""

from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd
import pytest

from src.evaluation.walkforward import (
    generate_walkforward_splits,
    summarize_walkforward,
)


def test_generate_splits_returns_expected_keys() -> None:
    splits = generate_walkforward_splits("2010-01-01", "2022-12-31")
    assert len(splits) > 0
    for sp in splits:
        assert set(sp) == {"train_start", "train_end", "test_start", "test_end",
                           "train_start_idx", "train_end_idx",
                           "test_start_idx", "test_end_idx"}
        assert all(isinstance(sp[k], str) for k in
                   ("train_start", "train_end", "test_start", "test_end"))
        assert all(isinstance(sp[k], int) for k in
                   ("train_start_idx", "train_end_idx",
                    "test_start_idx", "test_end_idx"))


def test_generate_splits_chronological_order() -> None:
    splits = generate_walkforward_splits("2010-01-01", "2022-12-31")
    for sp in splits:
        assert sp["train_start"] <= sp["train_end"]
        assert sp["train_end"] < sp["test_start"]
        assert sp["test_start"] <= sp["test_end"]
    for prev, cur in itertools.pairwise(splits):
        assert cur["train_start"] > prev["train_start"]
        assert cur["test_start"] > prev["test_start"]


def test_generate_splits_respects_purge_gap() -> None:
    purge = 21
    splits = generate_walkforward_splits("2010-01-01", "2022-12-31",
                                         purge_days=purge)
    for sp in splits:
        gap = sp["test_start_idx"] - sp["train_end_idx"] - 1
        assert gap >= purge


def test_generate_splits_step_advances() -> None:
    step = 6 * 21
    splits = generate_walkforward_splits("2010-01-01", "2022-12-31",
                                         step_months=6)
    for prev, cur in itertools.pairwise(splits):
        assert cur["train_start_idx"] - prev["train_start_idx"] == step


def test_generate_splits_empty_when_range_too_short() -> None:
    assert generate_walkforward_splits("2020-01-01", "2020-01-05") == []
    assert generate_walkforward_splits("2020-01-01", "2020-01-01") == []


def test_generate_splits_deterministic() -> None:
    a = generate_walkforward_splits("2010-01-01", "2022-12-31")
    b = generate_walkforward_splits("2010-01-01", "2022-12-31")
    assert a == b


def test_generate_splits_parameter_changes_windows() -> None:
    base = generate_walkforward_splits("2010-01-01", "2022-12-31",
                                       train_years=10.0, test_months=12.0)
    altered = generate_walkforward_splits("2010-01-01", "2022-12-31",
                                          train_years=5.0, test_months=6.0)
    assert len(altered) > len(base)
    for sp in altered:
        train_len = sp["train_end_idx"] - sp["train_start_idx"] + 1
        assert train_len <= int(5.0 * 252)


def test_summarize_walkforward_empty_returns_dict() -> None:
    assert summarize_walkforward(pd.DataFrame(columns=["test_sharpe"])) == {}


def test_summarize_walkforward_all_nan_returns_dict() -> None:
    df = pd.DataFrame({"test_sharpe": [np.nan, np.nan],
                       "test_ann_return": [np.nan, np.nan],
                       "test_max_dd": [np.nan, np.nan],
                       "test_turnover": [np.nan, np.nan],
                       "test_trades": [np.nan, np.nan]})
    assert summarize_walkforward(df) == {}


def test_summarize_walkforward_aggregates() -> None:
    df = pd.DataFrame({"test_sharpe": [1.0, 2.0, 3.0],
                       "test_ann_return": [0.1, 0.2, 0.3],
                       "test_max_dd": [-0.1, -0.2, -0.3],
                       "test_turnover": [1.0, 2.0, 3.0],
                       "test_trades": [10, 20, 30]})
    s = summarize_walkforward(df)
    assert s["n_folds"] == 3
    assert s["mean_test_sharpe"] == pytest.approx(2.0)
    assert s["median_test_sharpe"] == pytest.approx(2.0)
    assert s["min_test_sharpe"] == pytest.approx(1.0)
    assert s["max_test_sharpe"] == pytest.approx(3.0)
    assert s["pct_positive_sharpe"] == pytest.approx(1.0)
    assert s["mean_test_ann_return"] == pytest.approx(0.2)
    assert s["mean_test_max_dd"] == pytest.approx(-0.2)
    assert s["mean_test_trades"] == pytest.approx(20.0)
    assert s["total_test_trades"] == 60


def test_summarize_walkforward_drops_nan_sharpe() -> None:
    df = pd.DataFrame({"test_sharpe": [1.0, np.nan, 3.0],
                       "test_ann_return": [0.1, 0.2, 0.3],
                       "test_max_dd": [-0.1, -0.2, -0.3],
                       "test_turnover": [1.0, 2.0, 3.0],
                       "test_trades": [10, 20, 30]})
    s = summarize_walkforward(df)
    assert s["n_folds"] == 3
    assert s["mean_test_sharpe"] == pytest.approx(2.0)
    assert not math.isnan(s["mean_test_ann_return"])
