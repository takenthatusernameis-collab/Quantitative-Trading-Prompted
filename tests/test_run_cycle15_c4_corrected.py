"""Regression tests for the pure helper contracts of research/run_cycle15_c4_corrected.py.

That module is the corrected Cycle-15 C4 sector-rotation re-execution runner. It
has zero dedicated test coverage (no test file and no references from tests/),
despite being cited in several experiment reports. These tests exercise only its
pure helpers (formatting, hashing, the month-end schedule, and the net-return /
turnover decomposition) with synthetic data; no canonical state, ``data/raw``,
or report is read or written.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import run_cycle15_c4_corrected as rc


def test_fmt_handles_none_strings_and_nonfinite():
    assert rc._fmt(None) == "N/A"
    assert rc._fmt("12.5") == "12.5"
    assert rc._fmt(float("nan")) == "N/A"
    assert rc._fmt(float("inf")) == "N/A"
    assert rc._fmt(float("-inf")) == "N/A"


def test_fmt_formats_finite_values_with_requested_precision():
    assert rc._fmt(1.23456, 2) == "1.23"
    assert rc._fmt(0.0, 4) == "0.0000"
    assert rc._fmt(-1.5, 1) == "-1.5"


def test_frame_hash_is_deterministic_and_index_sensitive():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    h1 = rc._frame_hash(df)
    h2 = rc._frame_hash(df.copy())
    assert h1 == h2
    assert len(h1) == 16
    assert all(c in "0123456789abcdef" for c in h1)

    reordered = df.iloc[::-1]
    assert rc._frame_hash(reordered) != h1


def test_frame_hash_changes_with_values():
    df = pd.DataFrame({"a": [1.0, 2.0]})
    changed = pd.DataFrame({"a": [1.0, 2.5]})
    assert rc._frame_hash(changed) != rc._frame_hash(df)


def test_config_hash_is_twelve_hex_chars_and_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "REPO_ROOT", tmp_path)
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg = cfg_dir / "sectorrotation_candidate_001.yaml"
    cfg.write_text("universe: [XLK, XLC]\nlookback: 252\n")

    h1 = rc._config_hash()
    h2 = rc._config_hash()
    assert h1 == h2
    assert len(h1) == 12
    assert all(c in "0123456789abcdef" for c in h1)

    cfg.write_text("universe: [XLK, XLC]\nlookback: 189\n")
    assert rc._config_hash() != h1


def test_apply_monthly_schedule_carries_forward_and_zeroes_lead():
    idx = pd.to_datetime(
        ["2024-01-01", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"]
    )
    weights = pd.DataFrame(
        [[100.0, 200.0], [1.0, 2.0], [3.0, 4.0], [7.0, 8.0], [9.0, 10.0]],
        index=idx,
        columns=["A", "B"],
    )
    out = rc._apply_monthly_schedule(weights)

    assert list(out.columns) == ["A", "B"]
    # Before the first month-end there is no schedule to carry: zero.
    assert out.loc["2024-01-01"].tolist() == [0.0, 0.0]
    # Month-end rows are kept verbatim.
    assert out.loc["2024-01-31"].tolist() == [1.0, 2.0]
    assert out.loc["2024-02-29"].tolist() == [7.0, 8.0]
    # Intra-month rows are carried forward from the prior month-end.
    assert out.loc["2024-02-01"].tolist() == [1.0, 2.0]
    assert out.loc["2024-03-01"].tolist() == [7.0, 8.0]
    # Input is not mutated.
    assert weights.loc["2024-02-01"].tolist() == [3.0, 4.0]


def test_apply_monthly_schedule_handles_single_row_month_end():
    idx = pd.DatetimeIndex(["2024-02-29"])
    weights = pd.DataFrame([[5.0, 6.0]], index=idx, columns=["A", "B"])
    out = rc._apply_monthly_schedule(weights)
    assert out.loc["2024-02-29"].tolist() == [5.0, 6.0]


def test_net_returns_decomposes_gross_turnover_and_cost():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame(
        {
            "A": [110.0, 121.0],
            "B": [45.0, 54.0],
        },
        index=idx,
    )
    weights = pd.DataFrame(
        {
            "A": [0.0, 1.0],
            "B": [1.0, 1.0],
        },
        index=idx,
    )

    net_ret, weights_a, gross_ret, turnover = rc._net_returns(close, weights)

    assert list(weights_a.index) == list(idx)
    # First row: no prior weights, and pandas sum skips the NaN diff -> 0.
    assert turnover.iloc[0] == pytest.approx(0.0)
    assert gross_ret.iloc[0] == pytest.approx(0.0)
    assert net_ret.iloc[0] == pytest.approx(0.0)
    # Second row: gross = 1*0.10 + 1*0.20 = 0.30; turnover = |1-0| + |1-1| = 1.
    assert gross_ret.iloc[1] == pytest.approx(0.30)
    assert turnover.iloc[1] == pytest.approx(1.0)
    assert net_ret.iloc[1] == pytest.approx(0.30 - 1.0 * rc.TOTAL_COST)
    assert net_ret.iloc[1] == pytest.approx(0.2997)


def test_net_returns_intersects_close_and_weights_index():
    close_idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    weights_idx = pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 110.0, 121.0]}, index=close_idx)
    weights = pd.DataFrame({"A": [0.0, 0.0, 1.0]}, index=weights_idx)

    net_ret, weights_a, _, _ = rc._net_returns(close, weights)
    assert weights_a.index.equals(
        pd.DatetimeIndex(["2024-01-03", "2024-01-04"])
    )
    assert len(net_ret) == 2


def test_net_returns_handles_single_asset_and_zero_weight():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 105.0]}, index=idx)
    weights = pd.DataFrame({"A": [0.0, 0.0]}, index=idx)

    net_ret, _, gross_ret, turnover = rc._net_returns(close, weights)
    assert gross_ret.iloc[1] == pytest.approx(0.0)
    assert turnover.iloc[1] == pytest.approx(0.0)
    assert net_ret.iloc[1] == pytest.approx(0.0)


def test_net_returns_constant_prices_produce_zero_returns():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [50.0, 50.0], "B": [20.0, 20.0]}, index=idx)
    weights = pd.DataFrame({"A": [1.0, 1.0], "B": [0.0, 0.0]}, index=idx)

    net_ret, _, gross_ret, turnover = rc._net_returns(close, weights)
    assert gross_ret.iloc[1] == pytest.approx(0.0)
    assert turnover.iloc[1] == pytest.approx(0.0)
    assert net_ret.iloc[1] == pytest.approx(0.0)


def test_net_returns_returns_frame_matching_common_calendar():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 101.0], "B": [10.0, 11.0]}, index=idx)
    weights = pd.DataFrame({"A": [0.5, 0.5], "B": [0.5, 0.5]}, index=idx)

    net_ret, weights_a, gross_ret, turnover = rc._net_returns(close, weights)
    assert isinstance(net_ret, pd.Series)
    assert isinstance(weights_a, pd.DataFrame)
    assert isinstance(gross_ret, pd.Series)
    assert isinstance(turnover, pd.Series)
    assert net_ret.index.equals(weights_a.index)
    assert gross_ret.index.equals(turnover.index)
    # Identity: net == gross - cost * turnover, row-wise (excluding leading row).
    expected = gross_ret - turnover * rc.TOTAL_COST
    assert net_ret.iloc[1] == pytest.approx(expected.iloc[1])


def test_config_hash_matches_independent_sha256_prefix(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "REPO_ROOT", tmp_path)
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg = cfg_dir / "sectorrotation_candidate_001.yaml"
    payload = b"lookback: 315\nskip: 42\n"
    cfg.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()[:12]
    assert rc._config_hash() == expected


# --- Synthetic tests for pure helpers lacking prior coverage (this extension) ---


def test_tail_metrics_empty_and_all_nan_return_nan_dict() -> None:
    # Empty or all-NaN input -> all-NaN tail dict (no exception, no crash).
    for series in (pd.Series(dtype=float), pd.Series([float("nan"), float("nan")])):
        out = rc._tail_metrics(series)
        assert set(out) == {"var_95_daily", "cvar_95_daily", "worst_day"}
        assert all(np.isnan(out[k]) for k in out)


def test_tail_metrics_closed_form_n21_exact_percentile() -> None:
    # n=21 -> (n-1)*0.05 == 1 exactly, so the 5th percentile is the sorted
    # 2nd element (-0.05) with no interpolation. tail = both elements <= -0.05.
    values = np.array([-0.10, -0.05] + [0.001] * 19)
    out = rc._tail_metrics(pd.Series(values))
    assert out["var_95_daily"] == pytest.approx(0.05)          # -percentile = -(-0.05)
    assert out["cvar_95_daily"] == pytest.approx(0.075)        # -(-0.075)
    assert out["worst_day"] == pytest.approx(-0.10)


def test_tail_metrics_drops_nan_and_reports_true_worst_day() -> None:
    series = pd.Series([0.01, float("nan"), -0.03, 0.005])
    out = rc._tail_metrics(series)
    clean = series.dropna()
    assert out["var_95_daily"] == pytest.approx(-np.percentile(clean, 5))
    assert out["worst_day"] == pytest.approx(clean.min())      # -0.03, NaN ignored


def test_build_trade_log_no_changes_returns_empty_typed_frame() -> None:
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    weights = pd.DataFrame({"A": [1.0, 1.0], "B": [0.5, 0.5]}, index=idx)
    close = pd.DataFrame({"A": [100.0, 101.0], "B": [50.0, 50.5]}, index=idx)
    log = rc._build_trade_log(weights, close)
    assert log.empty
    assert list(log.columns) == [
        "trade_id", "date", "symbol", "side",
        "weight_before", "weight_after", "weight_change", "price", "cost",
    ]


def test_build_trade_log_sides_costs_and_ids() -> None:
    idx = pd.to_datetime(["2024-01-03", "2024-01-04", "2024-01-05"])
    weights = pd.DataFrame(
        {"A": [0.0, 1.0, 0.5], "B": [1.0, 0.0, 0.0]}, index=idx
    )
    close = pd.DataFrame({"A": [100.0, 110.0, 121.0], "B": [50.0, 51.0, 52.0]}, index=idx)
    log = rc._build_trade_log(weights, close)
    # Day 1 first-row diffs are NaN -> excluded. Day 2: A 0->1 (buy), B 1->0 (sell).
    # Day 3: A 1->0.5 (sell), B 0->0 (none).
    assert len(log) == 3
    assert list(log["trade_id"]) == [1, 2, 3]
    assert list(log["side"]) == ["buy", "sell", "sell"]
    # cost == abs(weight_change) * TOTAL_COST on every row.
    assert (log["cost"] == log["weight_change"].abs() * rc.TOTAL_COST).all()
    # price is the close of the changed symbol on that date.
    prices = log.set_index(["date", "symbol"])["price"]
    assert prices.loc[(idx[1], "A")] == 110.0
    assert prices.loc[(idx[1], "B")] == 51.0
    assert prices.loc[(idx[2], "A")] == 121.0
    # weight_before/after bracket the change.
    row = log[log["symbol"] == "A"].iloc[0]
    assert row["weight_before"] == 0.0 and row["weight_after"] == 1.0


def test_evaluate_gates_labels_all_branches() -> None:
    wf_ok = {"mean_test_sharpe": 1.0, "pct_positive_sharpe": 1.0, "total_test_trades": 150}
    grid_ok = {"n_lookbacks_within": 2}

    # All four gates pass -> credible candidate, not falsified.
    all_pass = rc.evaluate_gates(wf_ok, grid_ok)
    assert all_pass["falsified"] is False
    assert all_pass["label"] == "Credible candidate for further validation"
    assert all_pass["gate1_wf_sharpe"] and all_pass["gate2_positive_rate"]
    assert all_pass["gate3_pooled_trades"] and all_pass["gate4_plateau"]

    # Any of gates 1/2 false -> Rejected/Failed (pre-registered falsification).
    for wf in (
        {"mean_test_sharpe": 0.89, "pct_positive_sharpe": 1.0, "total_test_trades": 150},
        {"mean_test_sharpe": 1.0, "pct_positive_sharpe": 0.49, "total_test_trades": 150},
    ):
        r = rc.evaluate_gates(wf, grid_ok)
        assert r["falsified"] is True
        assert r["label"] == "Rejected/Failed"

    # Gate 3 false (pooled == 100, must be strictly > 100) but 1/2/4 pass.
    r = rc.evaluate_gates(
        {"mean_test_sharpe": 1.0, "pct_positive_sharpe": 1.0, "total_test_trades": 100},
        grid_ok,
    )
    assert r["gate3_pooled_trades"] is False and r["falsified"] is False
    assert r["label"] == "Exploratory signal"

    # Gate 4 false (1 lookback within) but 1/2/3 pass.
    r = rc.evaluate_gates(wf_ok, {"n_lookbacks_within": 1})
    assert r["gate4_plateau"] is False and r["falsified"] is False
    assert r["label"] == "Exploratory signal"

    # Boundary: pooled == 101 passes gate 3 (strictly greater).
    r = rc.evaluate_gates(
        {"mean_test_sharpe": 1.0, "pct_positive_sharpe": 1.0, "total_test_trades": 101},
        grid_ok,
    )
    assert r["gate3_pooled_trades"] is True


def test_benchmark_comparison_zero_excess_vol_guarded_and_alignment() -> None:
    idx = pd.date_range("2024-01-02", periods=5, freq="B")
    bench = pd.Series([0.01, -0.005, 0.02, 0.001, -0.01], index=idx)
    # Identical series -> zero excess vol -> excess_sharpe guarded to 0.0 (not NaN),
    # correlation 1.0, relative DD 0.0.
    cmp = rc._benchmark_comparison("same", bench, bench)
    assert cmp["n_days"] == 5
    assert cmp["excess_ann_return"] == pytest.approx(0.0)
    assert cmp["excess_sharpe"] == 0.0
    assert cmp["correlation"] == pytest.approx(1.0)
    assert cmp["relative_max_dd"] == pytest.approx(0.0)

    # Asymmetric series on a COMMON index: intersection keeps the common 5 rows,
    # and the excess is cs - bench exactly.
    cs = pd.Series([0.02, 0.0, 0.03, 0.01, 0.0], index=idx)
    cmp2 = rc._benchmark_comparison("asym", cs, bench)
    excess = cs - bench
    assert cmp2["n_days"] == 5
    assert cmp2["excess_ann_return"] == pytest.approx(rc.annualize_return(excess))
    assert cmp2["excess_sharpe"] == pytest.approx(
        rc.annualize_return(excess) / (excess.std() * np.sqrt(252))
    )

    # bench has an extra date outside cs -> intersection drops it.
    bench_extra = pd.concat([bench, pd.Series([0.99], index=[idx[-1] + pd.Timedelta(days=1)])])
    cmp3 = rc._benchmark_comparison("extra", cs, bench_extra)
    assert cmp3["n_days"] == 5  # extra date not in cs is dropped