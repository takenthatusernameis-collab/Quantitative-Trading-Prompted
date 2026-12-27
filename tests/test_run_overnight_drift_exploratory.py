"""First regression tests for ``research/run_overnight_drift_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read (``load_symbol`` is only exercised against a monkeypatched tmp
``RAW_DIR``), no network. ``main`` is not invoked (it reads ``data/raw``
and writes the committed exploratory report).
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


def test_asset_groups_exact_mapping():
    assert mod.ASSET_GROUPS == {
        "Equity (US Broad)": ["SPY", "QQQ", "IWM"],
        "Equity (Sectors)": [
            "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY",
        ],
        "International": ["EFA", "EEM"],
        "Bonds": ["TLT"],
        "Commodities": ["DBC", "GLD"],
        "REITs": ["VNQ"],
        "Volatility Index": ["^VIX"],
    }
    assert mod.OUTPUT_PATH == Path(
        "research/experiments/overnight_drift_exploratory_001.md"
    )


def test_compute_session_returns_columns_passthrough_and_logs():
    frame = _frame()
    out = mod.compute_session_returns(frame)
    assert out.columns.tolist() == [
        "close", "open", "prev_close", "r_overnight", "r_intraday",
        "r_total", "log_overnight", "log_intraday", "log_total",
        "decomp_check", "overnight_share",
    ]
    assert out.index.equals(frame.index[1:])
    row = out.iloc[0]
    assert row["close"] == 101.0
    assert row["open"] == 102.0
    assert row["prev_close"] == 101.0
    assert row["log_overnight"] == pytest.approx(np.log(102.0 / 101.0))
    assert row["log_intraday"] == pytest.approx(np.log(101.0 / 102.0))
    assert row["log_total"] == pytest.approx(0.0)
    assert out.iloc[1]["prev_close"] == 101.0
    assert out.iloc[2]["prev_close"] == 103.0


def test_compute_session_returns_single_row_is_empty():
    frame = pd.DataFrame(
        {"Open": [100.0], "High": [101.0], "Low": [99.0],
         "Close": [100.5], "Volume": [1.0]},
        index=pd.date_range("2020-01-01", periods=1, freq="B", tz="UTC"),
    )
    out = mod.compute_session_returns(frame)
    assert len(out) == 0
    assert "r_total" in out.columns
    assert "overnight_share" in out.columns


def test_annualize_negative_std_and_zero_mean():
    ann_mean, ann_std, ann_sharpe = mod.annualize(0.01, -0.02)
    assert ann_mean == pytest.approx(2.52)
    assert ann_std == pytest.approx(-0.02 * np.sqrt(252))
    assert np.isnan(ann_sharpe)  # guard is ann_std > 0, not ann_std != 0
    mean0, std0, sharpe0 = mod.annualize(0.0, 0.02)
    assert mean0 == 0.0
    assert std0 == pytest.approx(0.02 * np.sqrt(252))
    assert sharpe0 == 0.0


def test_t_test_empty_and_constant_series():
    import warnings

    t_stat, p_val, n_obs = mod.t_test_vs_zero(pd.Series([], dtype=float))
    assert np.isnan(t_stat) and np.isnan(p_val) and n_obs == 0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        t_inf, p_inf, n_inf = mod.t_test_vs_zero(
            pd.Series([0.01, 0.01, 0.01])
        )
        t_zero, p_zero, n_zero = mod.t_test_vs_zero(
            pd.Series([0.0, 0.0, 0.0])
        )
    assert np.isinf(t_inf) and p_inf == 0.0 and n_inf == 3
    assert np.isnan(t_zero) and np.isnan(p_zero) and n_zero == 3


def test_paired_t_test_identical_and_index_alignment():
    t_stat, p_val, n_obs = mod.paired_t_test(
        pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 2.0, 3.0])
    )
    assert np.isnan(t_stat) and np.isnan(p_val) and n_obs == 3
    # DataFrame alignment keeps only the shared index labels {1, 2};
    # diffs [0.01, 0.02] -> mean 0.015, sample std ~0.007071, t == 3.0.
    a = pd.Series([10.0, 0.02, 0.03], index=[0, 1, 2])
    b = pd.Series([0.01, 0.01, 0.01], index=[1, 2, 3])
    t2, _p2, n2 = mod.paired_t_test(a, b)
    assert n2 == 2
    assert t2 == pytest.approx(3.0)


def test_binomial_all_negative_zeros_and_single():
    prop, p_val, n_obs = mod.binomial_test_positive_share(
        pd.Series([-1.0, -2.0])
    )
    assert (prop, n_obs) == (0.0, 2)
    assert p_val == pytest.approx(0.5)  # 2 * 0.5**2
    # Zeros are not > 0.
    prop_z, p_z, n_z = mod.binomial_test_positive_share(
        pd.Series([0.0, 0.0, 1.0])
    )
    assert prop_z == pytest.approx(1 / 3)
    assert p_z == pytest.approx(1.0)
    assert n_z == 3
    prop1, p1, n1 = mod.binomial_test_positive_share(pd.Series([1.0]))
    assert (prop1, n1) == (1.0, 1)
    assert p1 == pytest.approx(1.0)


def test_summarize_series_single_observation_and_label():
    out = mod.summarize_series(pd.Series([0.05]), "x")
    assert out["x_n"] == 1
    assert out["x_mean_daily"] == pytest.approx(0.05)
    assert np.isnan(out["x_std_daily"])  # ddof=1 on one obs
    assert out["x_ann_mean"] == pytest.approx(0.05 * 252)
    assert np.isnan(out["x_ann_std"])
    assert np.isnan(out["x_ann_sharpe"])
    assert np.isnan(out["x_t_stat"]) and np.isnan(out["x_p_val"])
    assert np.isnan(out["x_skew"]) and np.isnan(out["x_kurtosis"])
    assert out["x_min"] == pytest.approx(0.05)
    assert out["x_max"] == pytest.approx(0.05)
    assert set(out) == {
        "x_n", "x_mean_daily", "x_std_daily", "x_ann_mean", "x_ann_std",
        "x_ann_sharpe", "x_t_stat", "x_p_val", "x_skew", "x_kurtosis",
        "x_min", "x_max",
    }


def test_summarize_symbol_flat_has_no_share_keys():
    flat = pd.DataFrame(
        {"Open": [100.0] * 3, "High": [100.0] * 3, "Low": [100.0] * 3,
         "Close": [100.0] * 3, "Volume": [1.0] * 3},
        index=pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC"),
    )
    out = mod.summarize_symbol("SPY", flat)
    # overnight_share is all-NaN on flat prices, so no share_* keys at all.
    assert "share_mean" not in out
    assert "share_median" not in out
    assert "share_std" not in out
    assert out["paired_n"] == 2
    assert out["binomial_n"] == 2
    assert out["cum_log_overnight"] == 0.0
    assert out["cum_log_intraday"] == 0.0
    assert out["cum_log_total"] == 0.0
    assert np.isnan(out["r_total_ann_sharpe"])


def test_summarize_subperiod_all_nan_and_single_day():
    idx = pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
    rets = pd.DataFrame(
        {"r_overnight": [np.nan] * 2, "r_intraday": [np.nan] * 2,
         "r_total": [np.nan] * 2},
        index=idx,
    )
    # Rows exist but every session is all-NaN: only the count is reported.
    assert mod.summarize_subperiod(rets, "2020-01-01", "2020-01-02") == {"n": 2}
    returns = mod.compute_session_returns(_frame())
    single = mod.summarize_subperiod(returns, "2020-01-03", "2020-01-03")
    assert single["n"] == 1
    assert single["r_total_ann_mean"] == pytest.approx(
        returns.loc["2020-01-03", "r_total"] * 252
    )
    assert np.isnan(single["r_total_ann_sharpe"])


def test_format_helpers_negative_zero_and_none():
    assert mod.format_pct(0.0) == "0.00%"
    assert mod.format_pct(-0.1234) == "-12.34%"
    assert mod.format_pct(None) == "N/A"
    assert mod.format_num(None) == "N/A"
    assert mod.format_num(0.0) == "0.0000"
    assert mod.format_num(-1.5, 0) == "-2"
    assert mod.format_num(2.5, 2) == "2.50"


def test_load_symbol_success_sorts_and_drops_extra_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    idx = pd.to_datetime(["2020-01-03", "2020-01-01", "2020-01-02"])
    frame = pd.DataFrame(
        {
            "Open": [103.0, 101.0, 102.0],
            "High": [104.0, 102.0, 103.0],
            "Low": [102.0, 100.0, 101.0],
            "Close": [104.0, 102.0, 103.0],
            "Volume": [3.0, 1.0, 2.0],
            "Extra": [30.0, 10.0, 20.0],
        },
        index=idx,
    )
    frame.to_parquet(tmp_path / "^VIX.parquet")
    out = mod.load_symbol("^VIX")
    assert out is not None
    assert out.columns.tolist() == ["Open", "High", "Low", "Close", "Volume"]
    assert out.index.is_monotonic_increasing
    assert out["Close"].tolist() == [102.0, 103.0, 104.0]


def test_generate_report_vix_branch_default_dates_and_groups():
    spy = mod.summarize_symbol("SPY", _frame())
    vix = mod.summarize_symbol("^VIX", _frame())
    returns = mod.compute_session_returns(_frame())
    sub = {"SPY": {"2020+": mod.summarize_subperiod(
        returns, "2020-01-01", "2026-12-31"
    )}}
    report = mod.generate_report({"SPY": spy, "^VIX": vix}, sub, {})
    assert "| ^VIX | Index (Non-tradeable) | 3 | N/A to N/A |" in report
    assert "| SPY | ETF | 3 | N/A to N/A |" in report
    assert "### 2020+ (2020-01-01 to 2026-12-31)" in report
    assert "| SPY | Total |" in report
    assert "| Equity (US Broad) | 1 | Total |" in report
    assert "| Volatility Index | 1 | Overnight |" in report
    cum_line = (
        f"| SPY | {mod.format_num(spy['cum_log_overnight'], 4)}"
        f" | {mod.format_num(spy['cum_log_intraday'], 4)}"
        f" | {mod.format_num(spy['cum_log_total'], 4)} |"
    )
    assert cum_line in report


def test_generate_report_empty_results():
    report = mod.generate_report({}, {}, {})
    assert report.startswith("# Overnight Drift Exploratory Diagnostic")
    for section in (
        "## 1. Data Inventory",
        "## 2. Per-Symbol Session Return Decomposition (Full History)",
        "## 3. Sub-Period Stability Analysis",
        "## 4. Cross-Asset Group Comparison (Full History)",
        "## 5. Limitations and Bias Disclosures",
        "## 6. Conclusion",
    ):
        assert section in report
    assert "| SPY |" not in report
    assert "| Equity (US Broad) |" not in report


def test_main_synthetic_writes_report_and_handles_missing(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(mod, "SYMBOLS", ["SPY", "QQQ"])

    def fake_load(symbol):
        return _frame() if symbol == "SPY" else None

    monkeypatch.setattr(mod, "load_symbol", fake_load)
    out_path = tmp_path / "nested" / "report.md"
    monkeypatch.setattr(mod, "OUTPUT_PATH", out_path)
    assert mod.main() == 0
    text = out_path.read_text()
    assert "| SPY | ETF | 3 |" in text
    captured = capsys.readouterr().out
    assert "FAILED TO LOAD" in captured
    assert "Report written to:" in captured
