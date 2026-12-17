"""Offline regression tests for src.evaluation.robustness.

Pure grid-summary functions only: synthetic DataFrames, no state, no network,
no data/raw, no backtest execution.
"""

from __future__ import annotations

import sys
import types

import pandas as pd
import pytest

from src.evaluation.robustness import (
    build_heatmap,
    format_heatmap_markdown,
    summarize_plateau,
)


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


class _FakeTabulate:
    def __init__(self) -> None:
        self.calls: list[tuple[pd.DataFrame, dict]] = []

    def __call__(self, frame: pd.DataFrame, **kwargs) -> str:
        self.calls.append((frame.copy(), kwargs))
        return "TABBED"


def _install_fake_tabulate(monkeypatch, fake: _FakeTabulate) -> None:
    module = types.ModuleType("tabulate")
    module.tabulate = fake
    monkeypatch.setitem(sys.modules, "tabulate", module)


def _single_cell_heatmap(value: float) -> pd.DataFrame:
    return pd.DataFrame(
        [[value]],
        index=pd.Index([252], name="lookback"),
        columns=pd.Index([21], name="skip"),
    )


def test_format_heatmap_markdown_tabulate_branch(monkeypatch):
    fake = _FakeTabulate()
    _install_fake_tabulate(monkeypatch, fake)
    heatmaps = {
        0.5: pd.DataFrame(
            [[0.123456, 0.654321], [0.987654, 0.111111]],
            index=pd.Index([252, 200], name="lookback"),
            columns=pd.Index([10, 21], name="skip"),
        )
    }
    out = format_heatmap_markdown(heatmaps, "Test Sharpe")
    assert "### Top Fraction = 50% (Test Sharpe)" in out
    assert "TABBED" in out
    assert len(fake.calls) == 1
    frame, kwargs = fake.calls[0]
    assert kwargs == {"headers": "keys", "tablefmt": "github"}
    assert frame.values.tolist() == [[0.123, 0.654], [0.988, 0.111]]


def test_format_heatmap_markdown_fallback_without_tabulate(monkeypatch):
    monkeypatch.setitem(sys.modules, "tabulate", None)
    captured: dict[str, object] = {}

    def fake_to_markdown(self, **kwargs):
        captured["frame"] = self
        captured["kwargs"] = kwargs
        return "MARKDOWN"

    monkeypatch.setattr(pd.DataFrame, "to_markdown", fake_to_markdown)
    out = format_heatmap_markdown({1.0: _single_cell_heatmap(0.5)}, "Sharpe")
    assert "### Top Fraction = 100% (Sharpe)" in out
    assert "MARKDOWN" in out
    assert list(captured) == ["frame", "kwargs"]
    assert captured["frame"].values.tolist() == [[0.5]]  # type: ignore[union-attr]


def test_format_heatmap_markdown_empty_heatmaps_returns_empty_string():
    assert format_heatmap_markdown({}, "Sharpe") == ""


def test_format_heatmap_markdown_multiple_fractions_in_order(monkeypatch):
    fake = _FakeTabulate()
    _install_fake_tabulate(monkeypatch, fake)
    heatmaps = {
        1.0: _single_cell_heatmap(0.1),
        0.5: _single_cell_heatmap(0.2),
    }
    out = format_heatmap_markdown(heatmaps, "Sharpe")
    assert len(fake.calls) == 2
    assert out.index("100%") < out.index("50%")


def test_format_heatmap_markdown_value_label_passthrough(monkeypatch):
    fake = _FakeTabulate()
    _install_fake_tabulate(monkeypatch, fake)
    out = format_heatmap_markdown(
        {0.5: _single_cell_heatmap(0.1)},
        "Test-Period Sharpe (ann.)",
    )
    assert "(Test-Period Sharpe (ann.))" in out


def test_format_heatmap_markdown_tabulate_present_skips_to_markdown(monkeypatch):
    fake = _FakeTabulate()
    _install_fake_tabulate(monkeypatch, fake)

    def boom(self, **kwargs):
        raise AssertionError("to_markdown must not be called when tabulate is available")

    monkeypatch.setattr(pd.DataFrame, "to_markdown", boom)
    out = format_heatmap_markdown({0.5: _single_cell_heatmap(0.1)}, "Sharpe")
    assert out == "### Top Fraction = 50% (Sharpe)\n\nTABBED\n"


def test_build_heatmap_empty_returns_empty_dict():
    assert build_heatmap(_sensitivity_df({})) == {}


def test_build_heatmap_duplicate_rows_keep_first():
    df = pd.DataFrame(
        {"test_sharpe": [0.10, 0.99]},
        index=pd.MultiIndex.from_tuples(
            [(252, 21, 0.5), (252, 21, 0.5)],
            names=["lookback", "skip", "top_fraction"],
        ),
    )
    heatmaps = build_heatmap(df)
    assert heatmaps[0.5].loc[252, 21] == pytest.approx(0.10)


def test_build_heatmap_single_top_fraction_shape():
    df = _sensitivity_df(
        {
            (200, 10, 0.5): 0.10,
            (200, 21, 0.5): 0.20,
            (252, 10, 0.5): 0.30,
            (252, 21, 0.5): 0.40,
        }
    )
    heatmaps = build_heatmap(df)
    assert list(heatmaps) == [0.5]
    assert heatmaps[0.5].shape == (2, 2)


def test_build_heatmap_missing_value_column_raises_keyerror():
    df = _sensitivity_df({(252, 21, 0.5): 0.5})
    with pytest.raises(KeyError):
        build_heatmap(df, value_col="missing")