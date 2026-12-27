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
    evaluate_walkforward,
    generate_walkforward_splits,
    run_walkforward,
    summarize_walkforward,
)

FOLD_COLUMNS = {
    "fold", "train_start", "train_end", "test_start", "test_end",
    "train_sharpe", "train_ann_return", "test_sharpe", "test_ann_return",
    "test_max_dd", "test_turnover", "test_trades", "test_profit_factor",
}


def _metrics(sharpe: float, ann_return: float, max_dd: float,
             turnover: float, trades: int, pf: float) -> dict:
    return {
        "sharpe_ratio": sharpe,
        "annualized_return": ann_return,
        "max_drawdown": max_dd,
        "annualized_turnover": turnover,
        "trade_count": trades,
        "profit_factor": pf,
    }


def _config_fn(metrics: dict):
    """Stub config_fn: fixed returns/weights for every (symbols, start, end)."""

    def cfg(symbols, start, end):
        returns = pd.Series([0.01, -0.005, 0.008, 0.002], index=range(4))
        weights = pd.DataFrame(
            {"AAA": [1.0, 0.0, 1.0, 0.0], "BBB": [0.0, 1.0, 0.0, 1.0]},
            index=range(4),
        )
        return returns, weights
    return cfg


def test_evaluate_walkforward_fold_rows_and_fixed_params(monkeypatch) -> None:
    calls = []

    def cfg(symbols, start, end):
        calls.append((list(symbols), start, end))
        return pd.Series([0.01, -0.005, 0.008, 0.002], index=range(4)), \
            pd.DataFrame({"AAA": [1.0, 0.0, 1.0, 0.0],
                          "BBB": [0.0, 1.0, 0.0, 1.0]}, index=range(4))

    monkeypatch.setattr(
        "src.evaluation.walkforward.period_metrics",
        lambda returns, weights: _metrics(0.5, 0.06, -0.08, 1.5, 40, 1.4),
    )
    df = evaluate_walkforward(
        ["AAA", "BBB"], "2010-01-01", "2022-12-31", cfg,
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-12-31", train_years=10.0, test_months=12.0,
        step_months=6.0, purge_days=21, embargo_days=21,
    )
    assert len(df) == len(splits) > 0
    assert set(df.columns) == FOLD_COLUMNS
    assert df["fold"].tolist() == list(range(1, len(splits) + 1))
    # config_fn sees exactly the chronological train/test windows per fold,
    # with the same parameter semantics (no re-optimization), twice per fold.
    expected = []
    for sp in splits:
        expected.append((["AAA", "BBB"], sp["train_start"], sp["train_end"]))
        expected.append((["AAA", "BBB"], sp["test_start"], sp["test_end"]))
    assert calls == expected
    # Rows carry the period_metrics values for the matching fold.
    assert (df["train_sharpe"] == 0.5).all()
    assert (df["test_sharpe"] == 0.5).all()
    assert (df["test_ann_return"] == 0.06).all()
    assert (df["test_max_dd"] == -0.08).all()
    assert (df["test_turnover"] == 1.5).all()
    assert (df["test_trades"] == 40).all()
    assert (df["test_profit_factor"] == 1.4).all()


def test_evaluate_walkforward_continues_after_fold_failure(monkeypatch) -> None:
    calls = []
    n = {"value": 0}

    def cfg(symbols, start, end):
        calls.append((list(symbols), start, end))
        n["value"] += 1
        if n["value"] > 2:  # first fold (train+test) ok; every later fold fails
            raise RuntimeError("synthetic per-fold failure")
        return pd.Series([0.01] * 4, index=range(4)), \
            pd.DataFrame({"AAA": [1.0] * 4, "BBB": [0.0] * 4}, index=range(4))

    monkeypatch.setattr(
        "src.evaluation.walkforward.period_metrics",
        lambda returns, weights: _metrics(1.0, 0.1, -0.05, 0.5, 10, 2.0),
    )
    df = evaluate_walkforward(
        ["AAA"], "2010-01-01", "2022-12-31", cfg,
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-12-31", train_years=10.0, test_months=12.0,
        step_months=6.0, purge_days=21, embargo_days=21,
    )
    assert len(df) == len(splits) > 1
    # The failing fold is present with NaN metrics, and later folds survive.
    failed = df[df["test_sharpe"].isna()]
    assert len(failed) == len(splits) - 1
    assert failed["fold"].tolist() == list(range(2, len(splits) + 1))
    ok = df[df["test_sharpe"] == 1.0]
    assert len(ok) == 1
    assert ok.iloc[0]["fold"] == 1
    # Dates are still populated for failed folds (row schema preserved).
    assert failed["test_start"].notna().all()


def test_evaluate_walkforward_empty_when_range_too_short() -> None:
    def cfg(symbols, start, end):
        return pd.Series([0.01] * 4, index=range(4)), \
            pd.DataFrame({"AAA": [1.0] * 4, "BBB": [0.0] * 4}, index=range(4))

    df = evaluate_walkforward(
        ["AAA"], "2020-01-01", "2020-01-05", cfg,
    )
    assert df.empty


def test_run_walkforward_delegates_and_skips_failed_fold(monkeypatch) -> None:
    calls = []

    def rb(symbols, start, end, lookback, skip, top_fraction):
        calls.append((list(symbols), start, end, lookback, skip, top_fraction))
        if start == "2010-01-01":
            raise RuntimeError("synthetic backtest failure")
        return (pd.Series([0.01, -0.005, 0.008, 0.002], index=range(4)),
                pd.DataFrame({"AAA": [1.0, 0.0, 1.0, 0.0],
                              "BBB": [0.0, 1.0, 0.0, 1.0]}, index=range(4)),
                {})

    monkeypatch.setattr(
        "src.evaluation.walkforward.run_backtest_for_config", rb,
    )
    monkeypatch.setattr(
        "src.evaluation.walkforward.period_metrics",
        lambda returns, weights: _metrics(0.7, 0.07, -0.06, 1.2, 30, 1.3),
    )
    df = run_walkforward(
        ["AAA", "BBB"], "2010-01-01", "2022-12-31",
        lookback=60, skip=10, top_fraction=0.4,
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-12-31", train_years=10.0, test_months=12.0,
        step_months=6.0, purge_days=21, embargo_days=21,
    )
    assert len(df) == len(splits) > 1
    assert set(df.columns) == FOLD_COLUMNS
    # First fold raised on its train window -> NaN metrics but a valid row;
    # subsequent folds ran and produced metrics.
    assert df.iloc[0]["test_sharpe"] != df.iloc[0]["test_sharpe"]  # NaN
    assert df.iloc[0]["fold"] == 1
    assert df.iloc[1]["test_sharpe"] == 0.7
    # run_backtest_for_config receives the fixed params and each window; the
    # failed fold's train call is recorded but its test call is never made.
    expected = []
    for sp in splits:
        expected.append((["AAA", "BBB"], sp["train_start"], sp["train_end"],
                         60, 10, 0.4))
        if sp["train_start"] != "2010-01-01":
            expected.append((["AAA", "BBB"], sp["test_start"], sp["test_end"],
                             60, 10, 0.4))
    assert calls == expected


def test_run_walkforward_empty_when_range_too_short() -> None:
    df = run_walkforward(["AAA"], "2020-01-01", "2020-01-05")
    assert df.empty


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


def test_generate_splits_short_range_still_yields_valid_fold() -> None:
    splits = generate_walkforward_splits(
        "2010-01-01", "2021-03-01",
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    assert 1 <= len(splits) <= 2
    for sp in splits:
        assert set(sp) == {"train_start", "train_end", "test_start", "test_end",
                           "train_start_idx", "train_end_idx",
                           "test_start_idx", "test_end_idx"}
        assert sp["train_start"] <= sp["train_end"] < sp["test_start"] <= sp["test_end"]
        assert sp["test_start_idx"] - sp["train_end_idx"] - 1 >= 21


def test_generate_splits_test_window_clamped_at_panel_end() -> None:
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-06-01",
        train_years=10.0, test_months=12.0, purge_days=600,
    )
    assert len(splits) >= 1
    panel_end = pd.bdate_range("2010-01-01", "2022-06-01")[-1]
    assert all(sp["test_end"] == panel_end.strftime("%Y-%m-%d") for sp in splits)
    assert all(sp["test_start"] <= sp["test_end"] for sp in splits)


def test_generate_splits_purge_too_large_yields_none() -> None:
    assert generate_walkforward_splits(
        "2010-01-01", "2012-01-01",
        train_years=1.0, test_months=1.0, purge_days=100000,
    ) == []


def test_summarize_walkforward_single_fold() -> None:
    df = pd.DataFrame({"test_sharpe": [1.5],
                       "test_ann_return": [0.1],
                       "test_max_dd": [-0.05],
                       "test_turnover": [1.0],
                       "test_trades": [10]})
    s = summarize_walkforward(df)
    assert s["n_folds"] == 1
    assert s["mean_test_sharpe"] == 1.5
    assert s["median_test_sharpe"] == 1.5
    assert s["min_test_sharpe"] == 1.5
    assert s["max_test_sharpe"] == 1.5
    assert s["pct_positive_sharpe"] == 1.0
    assert s["mean_test_ann_return"] == 0.1
    assert s["mean_test_max_dd"] == -0.05
    assert s["mean_test_trades"] == 10.0
    assert s["total_test_trades"] == 10


def test_summarize_walkforward_non_sharpe_columns_all_nan() -> None:
    df = pd.DataFrame({"test_sharpe": [1.0, 2.0],
                       "test_ann_return": [np.nan, np.nan],
                       "test_max_dd": [np.nan, np.nan],
                       "test_turnover": [np.nan, np.nan],
                       "test_trades": [np.nan, np.nan]})
    s = summarize_walkforward(df)
    assert s["n_folds"] == 2
    assert s["mean_test_sharpe"] == pytest.approx(1.5)
    assert math.isnan(s["mean_test_ann_return"])
    assert math.isnan(s["mean_test_max_dd"])
    assert math.isnan(s["mean_test_trades"])
    assert s["total_test_trades"] == 0


def test_summarize_walkforward_does_not_mutate_input() -> None:
    df = pd.DataFrame({"test_sharpe": [1.0, 2.0, np.nan],
                       "test_ann_return": [0.1, 0.2, 0.3],
                       "test_max_dd": [-0.1, -0.2, -0.3],
                       "test_turnover": [1.0, 2.0, 3.0],
                       "test_trades": [10, 20, 30]})
    before = df.copy()
    summarize_walkforward(df)
    assert df.equals(before)


def test_evaluate_walkforward_all_folds_fail_preserves_schema(monkeypatch) -> None:
    def cfg(symbols, start, end):
        raise RuntimeError("synthetic per-fold failure")
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-12-31",
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    df = evaluate_walkforward(
        ["AAA"], "2010-01-01", "2022-12-31", cfg,
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    assert len(df) == len(splits) > 0
    assert set(df.columns) == FOLD_COLUMNS
    assert df["test_sharpe"].isna().all()
    assert df["train_sharpe"].isna().all()
    assert df["test_start"].notna().all()
    assert df["train_start"].notna().all()
    assert df["fold"].tolist() == list(range(1, len(splits) + 1))


def test_run_walkforward_all_backtest_calls_fail_preserves_schema(monkeypatch) -> None:
    def rb(symbols, start, end, lookback, skip, top_fraction):
        raise RuntimeError("synthetic backtest failure")
    monkeypatch.setattr(
        "src.evaluation.walkforward.run_backtest_for_config", rb,
    )
    splits = generate_walkforward_splits(
        "2010-01-01", "2022-12-31",
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    df = run_walkforward(
        ["AAA", "BBB"], "2010-01-01", "2022-12-31",
        lookback=60, skip=10, top_fraction=0.4,
        train_years=10.0, test_months=12.0, step_months=6.0,
        purge_days=21, embargo_days=21,
    )
    assert len(df) == len(splits) > 1
    assert set(df.columns) == FOLD_COLUMNS
    assert df["test_sharpe"].isna().all()
    assert df["test_start"].notna().all()
