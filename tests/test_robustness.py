"""Offline regression tests for src.evaluation.robustness.

Pure grid-summary functions only: synthetic DataFrames, no state, no network,
no data/raw, no backtest execution.
"""

from __future__ import annotations

import pandas as pd
import pytest

from src.evaluation.robustness import build_heatmap, summarize_plateau


def _sensitivity_df(values: dict[tuple[int, int, float], float]) -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        list(values), names=["lookback", "skip", "top_fraction"]
    )
    return pd.DataFrame({"test_sharpe": list(values.values())}, index=index)


def test_summarize_plateau_baseline_on_plateau():
    df = _sensitivity_df(
        {
            (252, 21, 0.5): 0.90,
            (200, 21, 0.5): 0.88,
            (300, 21, 0.5): 0.89,
            (252, 10, 0.5): 0.94,
            (252, 42, 0.5): 0.87,
        }
    )
    summary = summarize_plateau(df)
    assert summary["baseline_test_sharpe"] == pytest.approx(0.90)
    assert summary["mean_test_sharpe"] == pytest.approx(0.896)
    assert summary["n_better"] == 1
    assert summary["n_worse"] == 3
    assert summary["n_within_0.05_sharpe"] == 5
    assert summary["plateau_fraction"] == pytest.approx(1.0)
    assert summary["is_plateau"] is True


def test_summarize_plateau_isolated_peak_is_not_plateau():
    # Nine configs: the baseline is the only point within 0.05 Sharpe, so the
    # plateau fraction (1/9) is below the 0.2 threshold.
    df = _sensitivity_df(
        {
            (252, 21, 0.5): 0.90,
            (200, 21, 0.5): 0.70,
            (300, 21, 0.5): 0.72,
            (252, 10, 0.5): 0.74,
            (252, 42, 0.5): 0.76,
            (200, 10, 0.5): 0.78,
            (300, 10, 0.5): 0.71,
            (200, 42, 0.5): 0.73,
            (300, 42, 0.5): 0.75,
        }
    )
    summary = summarize_plateau(df)
    assert summary["n_better"] == 0
    assert summary["n_worse"] == 8
    assert summary["n_within_0.05_sharpe"] == 1
    assert summary["plateau_fraction"] == pytest.approx(1 / 9)
    assert summary["is_plateau"] is False


def test_summarize_plateau_empty_returns_empty_dict():
    df = pd.DataFrame({"test_sharpe": []})
    assert summarize_plateau(df) == {}


def test_summarize_plateau_custom_baseline():
    df = _sensitivity_df(
        {
            (252, 21, 0.5): 0.90,
            (200, 21, 0.5): 0.95,
            (300, 21, 0.5): 0.85,
        }
    )
    summary = summarize_plateau(df, baseline=(200, 21, 0.5))
    assert summary["baseline_test_sharpe"] == pytest.approx(0.95)
    assert summary["n_better"] == 0
    assert summary["n_worse"] == 2


def test_build_heatmap_pivots_by_top_fraction():
    df = _sensitivity_df(
        {
            (200, 10, 0.5): 0.10,
            (200, 21, 0.5): 0.20,
            (252, 10, 0.5): 0.30,
            (252, 21, 0.5): 0.40,
            (200, 10, 1.0): 0.50,
            (200, 21, 1.0): 0.60,
            (252, 10, 1.0): 0.70,
            (252, 21, 1.0): 0.80,
        }
    )
    heatmaps = build_heatmap(df, value_col="test_sharpe")
    assert set(heatmaps) == {0.5, 1.0}
    assert heatmaps[0.5].shape == (2, 2)
    assert heatmaps[0.5].loc[252, 21] == pytest.approx(0.40)
    assert heatmaps[1.0].loc[252, 21] == pytest.approx(0.80)
    assert heatmaps[1.0].loc[200, 10] == pytest.approx(0.50)


def test_build_heatmap_respects_value_column():
    df = _sensitivity_df(
        {
            (252, 21, 0.5): 0.40,
            (252, 21, 1.0): 0.80,
        }
    )
    df["val"] = [1.0, 2.0]
    heatmaps = build_heatmap(df, value_col="val")
    assert heatmaps[0.5].loc[252, 21] == pytest.approx(1.0)
    assert heatmaps[1.0].loc[252, 21] == pytest.approx(2.0)