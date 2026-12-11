"""First regression tests for ``research/run_mom121_microcap_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read (``load_test_basket`` is only exercised against a monkeypatched tmp
``DATA_DIR``, and ``main`` only with a monkeypatched synthetic basket),
no network. The module is an exploratory code-mechanics diagnostic with
no alpha claims; these tests pin mechanics only, not performance.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research import run_mom121_microcap_exploratory as mod

MONTH_ENDS = [
    "2020-01-31", "2020-02-29", "2020-03-31", "2020-04-30",
    "2020-05-31", "2020-06-30", "2020-07-31", "2020-08-31",
    "2020-09-30", "2020-10-31", "2020-11-30", "2020-12-31",
    "2021-01-31", "2021-02-28", "2021-03-31",
]


def _synthetic_basket(periods: int = 400) -> pd.DataFrame:
    idx = pd.bdate_range("2019-01-01", periods=periods)
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            sym: 100.0
            * np.exp(np.cumsum(rng.normal(0.0005 + i * 0.0002, 0.01, periods)))
            for i, sym in enumerate(["SPY", "QQQ", "IWM", "EFA", "EEM"])
        },
        index=idx,
    )


def test_pinned_data_dir_and_imported_momentum_seams():
    assert mod.DATA_DIR.name == "raw"
    assert mod.DATA_DIR.parent.name == "data"
    # main() relies on these src.features.momentum seams (12-1 daily convention).
    assert callable(mod.compute_momentum)
    assert callable(mod.build_weights)
    assert callable(mod.select_top_decile)
    assert callable(mod.rank_assets)


def test_compute_monthly_momentum_closed_form_geometric_and_flat():
    idx = pd.to_datetime(MONTH_ENDS)
    prices = pd.DataFrame(
        {
            "SPY": [100.0 * 1.1**k for k in range(len(idx))],
            "QQQ": [200.0] * len(idx),
        },
        index=idx,
    )
    mom = mod.compute_monthly_momentum(prices)
    # shift(1)/shift(12) - 1: first 12 month-ends are NaN (no t-12 base).
    assert mom["SPY"].iloc[:12].isna().all()
    # Geometric ratio is 1.1**11 at every defined row; flat series is 0.
    assert mom["SPY"].iloc[12:].tolist() == pytest.approx([1.1**11 - 1.0] * 3)
    assert mom["QQQ"].iloc[12:].tolist() == pytest.approx([0.0] * 3)


def test_compute_monthly_momentum_uses_last_price_in_month():
    # Two rows per month: a decoy first-of-month price and the month-end price.
    # Resampling must pick the LAST price in each month, not the first.
    month_ends = pd.to_datetime(MONTH_ENDS)
    firsts = pd.DatetimeIndex([d.replace(day=1) for d in month_ends])
    idx = pd.DatetimeIndex(sorted(set(firsts) | set(month_ends)))
    ends = set(month_ends)
    values = []
    k = -1
    for d in idx:
        if d in ends:
            k += 1
            values.append(100.0 * 1.1**k)
        else:
            values.append(9999.0)  # decoy: must never be selected
    prices = pd.DataFrame({"SPY": values}, index=idx)
    mom = mod.compute_monthly_momentum(prices)
    assert mom["SPY"].iloc[12:].tolist() == pytest.approx([1.1**11 - 1.0] * 3)


def test_load_test_basket_tmp_partial_universe_and_dropna(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    common = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    pd.DataFrame({"Close": [100.0, 101.0, 102.0, 103.0]},
                 index=common.append(pd.DatetimeIndex(["2024-01-05"]))).to_parquet(
        tmp_path / "SPY.parquet"
    )
    pd.DataFrame({"Close": [200.0, 201.0, 202.0]}, index=common).to_parquet(
        tmp_path / "QQQ.parquet"
    )
    out = mod.load_test_basket()
    # Only SPY/QQQ files exist in tmp; rows not shared by both are dropped (dropna any).
    assert list(out.columns) == ["SPY", "QQQ"]
    assert list(out.index) == list(common)
    assert out["SPY"].tolist() == [100.0, 101.0, 102.0]
    assert out["QQQ"].tolist() == [200.0, 201.0, 202.0]


def test_load_test_basket_empty_when_no_files(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    out = mod.load_test_basket()
    assert out.empty
    assert list(out.columns) == []


def test_main_empty_basket_fails_closed(monkeypatch, capsys):
    monkeypatch.setattr(mod, "load_test_basket", lambda: pd.DataFrame())
    assert mod.main() is None
    assert "ERROR: Could not load test data" in capsys.readouterr().out


def test_main_synthetic_basket_completes_mechanics_only(monkeypatch, capsys):
    monkeypatch.setattr(mod, "load_test_basket", _synthetic_basket)
    assert mod.main() is None
    out = capsys.readouterr().out
    assert "EXPLORATORY DIAGNOSTIC - CODE MECHANICS VERIFICATION ONLY" in out
    assert "Test universe: ['SPY', 'QQQ', 'IWM', 'EFA', 'EEM']" in out
    assert "Observations: 400 trading days" in out
    assert "DIAGNOSTIC COMPLETE - CODE MECHANICS VERIFIED" in out
    assert "No performance metrics reported as evidence of edge." in out
