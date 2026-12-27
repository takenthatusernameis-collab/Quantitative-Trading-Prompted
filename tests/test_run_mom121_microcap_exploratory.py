"""First regression tests for ``research/run_mom121_microcap_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read (``load_test_basket`` is only exercised against a monkeypatched tmp
``DATA_DIR``, and ``main`` only with a monkeypatched synthetic basket),
no network. The module is an exploratory code-mechanics diagnostic with
no alpha claims; these tests pin mechanics only, not performance.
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


def test_imported_seams_are_canonical_momentum_functions():
    from src.features import momentum as momentum_mod

    assert mod.compute_momentum is momentum_mod.compute_momentum
    assert mod.build_weights is momentum_mod.build_weights
    assert mod.select_top_decile is momentum_mod.select_top_decile
    assert mod.rank_assets is momentum_mod.rank_assets
    from pathlib import Path

    expected = Path(mod.__file__).resolve().parent.parent / "data" / "raw"
    assert mod.DATA_DIR.resolve() == expected


def test_compute_monthly_momentum_declining_closed_form():
    idx = pd.to_datetime(MONTH_ENDS)
    prices = pd.DataFrame(
        {"A": [100.0 * 0.9**k for k in range(len(idx))]}, index=idx
    )
    mom = mod.compute_monthly_momentum(prices)
    assert mom["A"].iloc[12:].tolist() == pytest.approx(
        [0.9**11 - 1.0] * 3
    )


def test_compute_monthly_momentum_nan_poisons_only_numerator_row():
    idx = pd.to_datetime(MONTH_ENDS)
    prices = pd.DataFrame(
        {"A": [100.0 * 0.9**k for k in range(len(idx))]}, index=idx
    )
    prices.iloc[12] = np.nan  # 2021-01-31 month-end price missing
    defined = mod.compute_monthly_momentum(prices)["A"].iloc[12:]
    # Row 12 is unaffected (Jan-21 is neither its t-1 nor t-12 base);
    # row 13 uses Jan-21 as numerator -> NaN; row 14 is unaffected.
    assert defined.iloc[0] == pytest.approx(0.9**11 - 1.0)
    assert np.isnan(defined.iloc[1])
    assert defined.iloc[2] == pytest.approx(0.9**11 - 1.0)


def test_compute_monthly_momentum_missing_month_counts_in_shift():
    idx = pd.to_datetime(MONTH_ENDS)
    prices = pd.DataFrame(
        {"A": [100.0 * 0.9**k for k in range(len(idx))]}, index=idx
    )
    mom = mod.compute_monthly_momentum(prices.drop(index=idx[1]))
    # Resampling still creates the empty 2020-02 row, so the 12-row
    # shift counts it: only 2 defined rows instead of 3.
    assert [str(d)[:7] for d in mom.index[:3]] == [
        "2020-01", "2020-02", "2020-03",
    ]
    assert int(mom["A"].notna().sum()) == 2
    assert mom["A"].dropna().tolist() == pytest.approx(
        [0.9**11 - 1.0] * 2
    )


def test_compute_monthly_momentum_midmonth_inputs_get_month_end_labels():
    idx = pd.to_datetime(
        ["2020-01-15", "2020-02-15", "2020-03-15", "2020-04-15",
         "2020-05-15", "2020-06-15", "2020-07-15", "2020-08-15",
         "2020-09-15", "2020-10-15", "2020-11-15", "2020-12-15",
         "2021-01-15", "2021-02-15", "2021-03-15"]
    )
    prices = pd.DataFrame(
        {"A": [100.0 * 1.1**k for k in range(len(idx))]}, index=idx
    )
    mom = mod.compute_monthly_momentum(prices)
    assert [str(d.date()) for d in mom.index[:2]] == [
        "2020-01-31", "2020-02-29",
    ]
    assert str(mom.index[-1].date()) == "2021-03-31"
    assert mom["A"].iloc[12:].tolist() == pytest.approx(
        [1.1**11 - 1.0] * 3
    )


def test_compute_monthly_momentum_preserves_columns_and_empty_frame():
    idx = pd.to_datetime(MONTH_ENDS)
    prices = pd.DataFrame({"B": [2.0] * len(idx), "A": [100.0] * len(idx)},
                          index=idx)
    assert list(mod.compute_monthly_momentum(prices).columns) == ["B", "A"]
    empty = pd.DataFrame(
        {"A": pd.Series(dtype=float)}, index=pd.DatetimeIndex([])
    )
    out = mod.compute_monthly_momentum(empty)
    assert out.shape == (0, 1)
    assert list(out.columns) == ["A"]


def test_load_test_basket_fixed_symbol_order_and_ignores_decoys(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
    # EEM parquet created first: output order must follow the fixed
    # symbol list in load_test_basket, not filesystem creation order.
    pd.DataFrame({"Close": [1.0, 2.0]}, index=dates).to_parquet(
        tmp_path / "EEM.parquet"
    )
    pd.DataFrame({"Close": [3.0, 4.0]}, index=dates).to_parquet(
        tmp_path / "SPY.parquet"
    )
    (tmp_path / "notes.txt").write_text("decoy")
    out = mod.load_test_basket()
    assert list(out.columns) == ["SPY", "EEM"]
    assert out["SPY"].tolist() == [3.0, 4.0]


def test_load_test_basket_missing_close_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    dates = pd.to_datetime(["2024-01-02", "2024-01-03"])
    pd.DataFrame({"Open": [1.0, 2.0]}, index=dates).to_parquet(
        tmp_path / "SPY.parquet"
    )
    with pytest.raises(KeyError, match="Close"):
        mod.load_test_basket()


def _short_basket(n: int = 60) -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame(
        {
            "SPY": np.linspace(100.0, 110.0, n),
            "QQQ": np.linspace(100.0, 90.0, n),
            "IWM": np.full(n, 50.0),
        },
        index=idx,
    )


def test_main_short_basket_completes_with_empty_signal_shapes(
    monkeypatch, capsys
):
    monkeypatch.setattr(mod, "load_test_basket", _short_basket)
    assert mod.main() is None
    out = capsys.readouterr().out
    assert "Test universe: ['SPY', 'QQQ', 'IWM']" in out
    assert "Date range: 2020-01-01 to 2020-03-24" in out
    assert "Observations: 60 trading days" in out
    # 60 days < 273-day daily span and < 13 month-ends: no signals.
    assert "Shape (after dropna): (0, 3)" in out
    assert "Weights shape (periods with active weights): (0, 3)" in out
    assert "Small universe test: passed" in out
    assert "DIAGNOSTIC COMPLETE - CODE MECHANICS VERIFIED" in out


def test_main_missing_spy_column_raises_keyerror(monkeypatch):
    basket = _short_basket().drop(columns=["SPY"])
    monkeypatch.setattr(mod, "load_test_basket", lambda: basket)
    with pytest.raises(KeyError, match="SPY"):
        mod.main()
