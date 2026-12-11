"""First regression tests for ``research/run_overnight_drift_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read (``load_symbol`` is only exercised against a monkeypatched tmp
``RAW_DIR``), no network. ``main`` is not invoked (it reads ``data/raw``
and writes the committed exploratory report).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research import run_overnight_drift_exploratory as mod


def _frame() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=4, freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "Open": [100.0, 102.0, 101.0, 105.0],
            "High": [103.0, 103.0, 102.0, 106.0],
            "Low": [99.0, 101.0, 100.0, 104.0],
            "Close": [101.0, 101.0, 103.0, 104.0],
            "Volume": [1.0] * 4,
        },
        index=idx,
    )


def test_pinned_constants_cover_symbol_universe_once():
    assert len(mod.SYMBOLS) == 19
    assert mod.SYMBOLS[0] == "SPY"
    assert mod.SYMBOLS[-1] == "^VIX"
    grouped = [s for syms in mod.ASSET_GROUPS.values() for s in syms]
    assert sorted(grouped) == sorted(mod.SYMBOLS)
    assert len(grouped) == len(set(grouped))
    assert mod.SUB_PERIODS == {
        "Pre-2008": ("1993-01-01", "2007-12-31"),
        "2008-2020": ("2008-01-01", "2019-12-31"),
        "2020+": ("2020-01-01", "2026-12-31"),
    }
    assert mod.RAW_DIR == Path("data/raw")
    assert mod.OUTPUT_PATH.name == "overnight_drift_exploratory_001.md"


def test_compute_session_returns_decomposition_and_first_row_drop():
    out = mod.compute_session_returns(_frame())
    assert len(out) == 3  # first row has no prev_close
    # Multiplicative decomposition holds exactly on every kept row.
    assert out["decomp_check"].abs().max() == pytest.approx(0.0, abs=1e-15)
    # (1+overnight)(1+intraday) == 1+total, and log legs add to log total.
    assert (
        out["log_overnight"] + out["log_intraday"] - out["log_total"]
    ).abs().max() == pytest.approx(0.0, abs=1e-12)
    row = out.iloc[0]
    assert row["r_overnight"] == pytest.approx(102.0 / 101.0 - 1.0)
    assert row["r_intraday"] == pytest.approx(101.0 / 102.0 - 1.0)
    assert row["r_total"] == pytest.approx(0.0)
    # overnight_share is NaN (not inf/0) when the total return is exactly 0.
    assert np.isnan(row["overnight_share"])
    assert out["overnight_share"].iloc[1] == pytest.approx(0.0)
    assert out["overnight_share"].iloc[2] == pytest.approx(2.0)


def test_compute_session_returns_flat_prices_are_all_zero():
    flat = pd.DataFrame(
        {"Open": [100.0] * 3, "Close": [100.0] * 3},
        index=pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC"),
    )
    out = mod.compute_session_returns(flat)
    for col in ("r_overnight", "r_intraday", "r_total", "log_total"):
        assert out[col].tolist() == [0.0, 0.0]
    assert out["overnight_share"].isna().all()


def test_annualize_closed_form_and_zero_std_guard():
    ann_mean, ann_std, ann_sharpe = mod.annualize(0.01, 0.02)
    assert ann_mean == pytest.approx(0.01 * 252)
    assert ann_std == pytest.approx(0.02 * np.sqrt(252))
    assert ann_sharpe == pytest.approx(ann_mean / ann_std)
    # Zero dispersion fails closed to NaN Sharpe, not division by zero.
    mean0, std0, sharpe0 = mod.annualize(0.01, 0.0)
    assert (mean0, std0) == (2.52, 0.0)
    assert np.isnan(sharpe0)


def test_t_test_vs_zero_closed_form_and_degenerate_guard():
    t_stat, p_val, n_obs = mod.t_test_vs_zero(pd.Series([0.01, 0.02, 0.03]))
    # mean 0.02, sample std 0.01 -> t = 0.02 / (0.01/sqrt(3)).
    assert t_stat == pytest.approx(0.02 / (0.01 / np.sqrt(3)))
    assert 0.0 < p_val < 1.0
    assert n_obs == 3
    # NaNs dropped; <2 clean obs -> (nan, nan, n_clean).
    t2, p2, n2 = mod.t_test_vs_zero(pd.Series([0.01, np.nan]))
    assert np.isnan(t2) and np.isnan(p2) and n2 == 1
    t3, p3, n3 = mod.t_test_vs_zero(pd.Series([np.nan, np.nan]))
    assert np.isnan(t3) and np.isnan(p3) and n3 == 0


def test_paired_t_test_pairwise_dropna_and_degenerate_guard():
    a = pd.Series([0.02, 0.03, 0.04, np.nan])
    b = pd.Series([0.01, 0.01, 0.01, 0.01])
    t_stat, p_val, n_obs = mod.paired_t_test(a, b)
    # Clean pairs have constant diff 0.01/0.02/0.03: same t as the 1-sample case above
    # shifted by b's constant 0.01 -> diffs [0.01,0.02,0.03].
    assert t_stat == pytest.approx(0.02 / (0.01 / np.sqrt(3)))
    assert 0.0 < p_val < 1.0
    assert n_obs == 3
    t2, p2, n2 = mod.paired_t_test(pd.Series([1.0]), pd.Series([np.nan]))
    assert np.isnan(t2) and np.isnan(p2) and n2 == 0


def test_binomial_test_positive_share_known_p_values():
    prop, p_val, n_obs = mod.binomial_test_positive_share(
        pd.Series([1.0, 1.0, 1.0, 1.0])
    )
    assert (prop, n_obs) == (1.0, 4)
    assert p_val == pytest.approx(0.125)  # 2 * 0.5**4, two-sided
    prop3, p3, _ = mod.binomial_test_positive_share(
        pd.Series([1.0, 1.0, 1.0, -1.0])
    )
    assert prop3 == pytest.approx(0.75)
    assert p3 == pytest.approx(0.625)
    prop0, p0, n0 = mod.binomial_test_positive_share(pd.Series([np.nan]))
    assert np.isnan(prop0) and np.isnan(p0) and n0 == 0


def test_summarize_series_empty_and_known_series():
    assert mod.summarize_series(pd.Series([np.nan, np.nan]), "r") == {"r_n": 0}
    out = mod.summarize_series(pd.Series([0.01, 0.02, 0.03]), "r")
    assert out["r_n"] == 3
    assert out["r_mean_daily"] == pytest.approx(0.02)
    assert out["r_std_daily"] == pytest.approx(0.01)
    assert out["r_ann_mean"] == pytest.approx(0.02 * 252)
    assert out["r_ann_std"] == pytest.approx(0.01 * np.sqrt(252))
    assert out["r_ann_sharpe"] == pytest.approx(
        out["r_ann_mean"] / out["r_ann_std"]
    )
    assert out["r_min"] == pytest.approx(0.01)
    assert out["r_max"] == pytest.approx(0.03)


def test_summarize_symbol_log_telescoping_and_share_stats():
    out = mod.summarize_symbol("SPY", _frame())
    assert out["symbol"] == "SPY"
    assert out["r_overnight_n"] == 3
    # Cumulative log legs telescope exactly.
    assert out["cum_log_overnight"] + out["cum_log_intraday"] == pytest.approx(
        out["cum_log_total"], abs=1e-12
    )
    # overnight_share values are [NaN, 0, 2] -> stats over [0, 2].
    assert out["share_mean"] == pytest.approx(1.0)
    assert out["share_median"] == pytest.approx(1.0)
    assert out["share_std"] == pytest.approx(np.sqrt(2.0))
    assert out["paired_n"] == 3
    assert out["binomial_n"] == 3
    assert out["binomial_prop_overnight_gt_zero"] == pytest.approx(2 / 3)


def test_summarize_subperiod_inclusive_bounds_and_empty():
    returns = mod.compute_session_returns(_frame())
    out = mod.summarize_subperiod(returns, "2020-01-02", "2020-01-03")
    assert out["n"] == 2  # both boundary dates included
    assert out["r_total_ann_mean"] == pytest.approx(
        returns.loc["2020-01-02":"2020-01-03", "r_total"].mean() * 252
    )
    assert mod.summarize_subperiod(returns, "1999-01-01", "1999-01-02") == {
        "n": 0
    }


def test_format_helpers_and_nan_guard():
    assert mod.format_pct(0.1234) == "12.34%"
    assert mod.format_pct(np.nan) == "N/A"
    assert mod.format_num(1.23456) == "1.2346"
    assert mod.format_num(1.23456, 2) == "1.23"
    assert mod.format_num(np.nan) == "N/A"


def test_load_symbol_missing_file_and_missing_columns_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    assert mod.load_symbol("SPY") is None  # missing file -> None, no raise
    bad = tmp_path / "SPY.parquet"
    pd.DataFrame({"Close": [1.0]}).to_parquet(bad)
    assert mod.load_symbol("SPY") is None  # missing required columns -> None


def test_generate_report_on_synthetic_symbol_result():
    result = mod.summarize_symbol("SPY", _frame())
    result["date_start"] = "2020-01-02"
    result["date_end"] = "2020-01-06"
    report = mod.generate_report({"SPY": result}, {}, {})
    assert report.startswith("# Overnight Drift Exploratory Diagnostic")
    assert "EXPLORATORY DIAGNOSTIC ONLY" in report
    assert "| SPY | ETF | 3 | 2020-01-02 to 2020-01-06 |" in report
    assert "## 5. Limitations and Bias Disclosures" in report
    assert "No investment decisions should be based on this analysis." in report
