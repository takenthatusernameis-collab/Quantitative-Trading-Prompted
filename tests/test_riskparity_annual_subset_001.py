"""First regression tests for ``research/riskparity_annual_subset_001.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``,
no network. The module's ``main``/report-writing paths are not invoked.
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import riskparity_annual_subset_001 as mod


def _rows() -> list[dict]:
    return [
        {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-12-31"},
        {"fold": 2, "test_start": "2020-07-01", "test_end": "2021-06-30"},
        {"fold": 3, "test_start": "2021-01-01", "test_end": "2021-12-31"},
        {"fold": 4, "test_start": "2022-01-01", "test_end": "2022-12-31"},
    ]


def test_pinned_constants_and_self_outputs():
    assert mod.CANDIDATE_ID == "riskparity_001"
    assert mod.CYCLE == "932"
    assert mod.BOOTSTRAP_SEED == 20240101
    assert mod.BOOTSTRAP_DRAWS == (2000, 1000)
    assert mod.C931_RISKPARITY_MEAN == 0.642829
    assert mod.C931_ONE_OVER_N_MEAN == 0.603562
    assert mod.C931_EXCESS == 0.039267
    assert mod.C931_CI_LOW == 0.006458
    assert mod.C931_CI_HIGH == 0.079121
    assert mod.C931_DRAWS == 2000
    assert mod.C931_TOLERANCE == 1e-6
    assert mod.RISKPARITY_LOOKBACK == 63
    assert mod.RISKPARITY_CAP == 0.3
    assert mod.UNIVERSE == list(mod.SYMBOLS)
    assert mod.SELF_OUTPUTS == {
        "research/reports/riskparity_annual_subset_001.md",
        "research/experiments/riskparity_annual_subset_001.md",
    }
    assert mod.OUT_REPORT.name == "riskparity_annual_subset_001.md"


def test_fail_raises_annual_subset_error():
    assert issubclass(mod.AnnualSubsetError, RuntimeError)
    with pytest.raises(mod.AnnualSubsetError, match="boom"):
        mod.fail("boom")


def test_disjoint_annual_subset_keeps_earliest_disjoint_per_window():
    kept, info = mod.disjoint_annual_subset(_rows())
    assert [r["fold"] for r in kept] == [1, 3, 4]
    assert info["n_kept"] == 3
    assert info["folds"] == [1, 3, 4]
    assert info["years"] == [2020, 2021, 2022]
    assert info["test_windows"][0] == {
        "fold": 1,
        "start": "2020-01-01",
        "end": "2020-12-31",
    }
    # Kept windows share no session: each start is after the previous end.
    for prev, cur in itertools.pairwise(kept):
        assert pd.Timestamp(cur["test_start"], tz="UTC") > pd.Timestamp(
            prev["test_end"], tz="UTC"
        )


def test_disjoint_annual_subset_sorts_and_boundary_is_overlap():
    shuffled = [_rows()[3], _rows()[0], _rows()[2], _rows()[1]]
    kept, _ = mod.disjoint_annual_subset(shuffled)
    assert [r["fold"] for r in kept] == [1, 3, 4]
    # A window starting exactly at the previous end is treated as overlapping.
    boundary = [
        {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-12-31"},
        {"fold": 2, "test_start": "2020-12-31", "test_end": "2021-12-31"},
    ]
    kept2, info2 = mod.disjoint_annual_subset(boundary)
    assert [r["fold"] for r in kept2] == [1]
    assert info2["years"] == [2020]


def test_disjoint_annual_subset_empty():
    kept, info = mod.disjoint_annual_subset([])
    assert kept == []
    assert info == {"n_kept": 0, "folds": [], "years": [], "test_windows": []}


def test_aggregate_closed_form():
    rows = [
        {
            "fold": 1,
            "test_sharpe": 1.0,
            "test_sharpe_canonical": 0.9,
            "test_trades": 10,
        },
        {
            "fold": 2,
            "test_sharpe": -1.0,
            "test_sharpe_canonical": -0.9,
            "test_trades": 5,
        },
    ]
    out = mod.aggregate(rows, "bench")
    assert out["label"] == "bench"
    assert out["n_folds"] == 2
    assert out["folds"] == [1, 2]
    assert out["mean_test_sharpe"] == pytest.approx(0.0)
    assert out["median_test_sharpe"] == pytest.approx(0.0)
    assert out["min_test_sharpe"] == -1.0
    assert out["max_test_sharpe"] == 1.0
    assert out["mean_test_sharpe_canonical"] == pytest.approx(0.0)
    assert out["pct_positive_sharpe"] == pytest.approx(0.5)
    assert out["total_test_trades"] == 15
    assert out["sharpe_std"] == pytest.approx(float(np.std([1.0, -1.0], ddof=1)))


def test_aggregate_single_row_std_is_nan():
    rows = [
        {
            "fold": 7,
            "test_sharpe": 2.0,
            "test_sharpe_canonical": 1.5,
            "test_trades": 3,
        }
    ]
    out = mod.aggregate(rows, "solo")
    assert out["mean_test_sharpe"] == 2.0
    assert out["pct_positive_sharpe"] == 1.0
    assert np.isnan(out["sharpe_std"])


def test_excess_bootstrap_constant_diffs_collapse_ci():
    out = mod.excess_bootstrap([2.0, 2.0, 2.0], [1.0, 1.0, 1.0], 3)
    assert out["excess"] == 1.0
    assert out["fold_diffs"] == [1.0, 1.0, 1.0]
    assert out["block"] == 2  # max(2, 3 // 8)
    assert out["seed"] == 20240101
    assert out["n_obs"] == 3
    assert out["primary_draws"] == 2000
    assert out["ci_low"] == 1.0
    assert out["ci_high"] == 1.0
    assert out["excludes_zero"] is True
    assert out["positive"] is True
    assert set(out["ci"]) == {"2000", "1000"}


def test_excess_bootstrap_block_rule_and_negative_direction():
    out = mod.excess_bootstrap([0.0] * 16, [1.0] * 16, 16)
    assert out["block"] == 2  # max(2, 16 // 8)
    assert out["excess"] == -1.0
    assert out["ci_low"] == -1.0
    assert out["ci_high"] == -1.0
    assert out["excludes_zero"] is True
    assert out["positive"] is False
    out2 = mod.excess_bootstrap([0.0] * 24, [1.0] * 24, 24)
    assert out2["block"] == 3  # max(2, 24 // 8)


def test_excess_bootstrap_mismatched_folds_fails_closed():
    with pytest.raises(mod.AnnualSubsetError, match="same folds"):
        mod.excess_bootstrap([1.0], [1.0, 2.0], 2)


def test_excess_bootstrap_same_seed_deterministic():
    a = mod.excess_bootstrap([1.0, 0.5, -0.2, 0.9], [0.4, 0.4, 0.1, 0.2], 4)
    b = mod.excess_bootstrap([1.0, 0.5, -0.2, 0.9], [0.4, 0.4, 0.1, 0.2], 4)
    assert a == b
    assert a["excess"] == pytest.approx(np.mean([0.6, 0.1, -0.3, 0.7]))
    assert a["ci_low"] <= a["ci_high"]


def test_pooled_oos_returns_selects_inclusive_windows():
    idx = pd.date_range("2020-01-01", periods=4, tz="UTC", freq="D")
    sr = pd.Series([0.01, 0.02, 0.03, 0.04], index=idx)
    rows = [
        {"test_start": "2020-01-02", "test_end": "2020-01-03"},
        {"test_start": "2020-01-04", "test_end": "2020-01-04"},
    ]
    out = mod.pooled_oos_returns(sr, rows)
    assert out.tolist() == [0.02, 0.03, 0.04]


def test_pooled_oos_returns_empty():
    sr = pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))
    assert mod.pooled_oos_returns(sr, []).empty
    idx = pd.date_range("2020-01-01", periods=2, tz="UTC", freq="D")
    out = mod.pooled_oos_returns(pd.Series([0.1, 0.2], index=idx), [])
    assert out.empty


def test_correlation_contract():
    idx = pd.date_range("2020-01-01", periods=4, tz="UTC", freq="D")
    a = pd.Series([0.01, 0.02, 0.03, 0.04], index=idx)
    assert mod.correlation(a, a) == pytest.approx(1.0)
    assert mod.correlation(a, -a) == pytest.approx(-1.0)
    # Fewer than 3 joined observations fails closed to nan.
    assert np.isnan(mod.correlation(a.iloc[:2], a.iloc[:2]))


def test_equal_weight_path_flat_prices_zero_returns():
    idx = pd.date_range("2020-01-01", periods=4, tz="UTC", freq="D")
    close = pd.DataFrame(
        {"A": [100.0] * 4, "B": [200.0] * 4}, index=idx, dtype=float
    )
    net_ret, weights = mod.equal_weight_path(close, 0.0)
    assert net_ret.tolist() == [0.0, 0.0, 0.0, 0.0]
    assert weights.iloc[-1].tolist() == [0.5, 0.5]


def test_riskparity_path_delegates_to_builder(monkeypatch):
    idx = pd.date_range("2020-01-01", periods=4, tz="UTC", freq="D")
    close = pd.DataFrame(
        {"A": [100.0, 101.0, 102.0, 103.0], "B": [200.0, 202.0, 201.0, 203.0]},
        index=idx,
        dtype=float,
    )
    calls: list[tuple[int, float]] = []

    def fake_builder(frame, lookback, cap):
        calls.append((lookback, cap))
        w = pd.DataFrame(0.0, index=frame.index, columns=frame.columns)
        w["A"] = 0.75
        w["B"] = 0.25
        return w, None

    monkeypatch.setattr(mod, "build_riskparity_weights", fake_builder)
    net_ret, weights = mod.riskparity_path(close, 63, 0.3, 0.0)
    assert calls == [(63, 0.3)]
    assert len(net_ret) == 4
    assert weights.iloc[-1].tolist() == [0.75, 0.25]


def test_aggregate_canonical_mean_tracked_separately():
    rows = [
        {"fold": 1, "test_sharpe": 1.0, "test_sharpe_canonical": 2.0, "test_trades": 4},
        {"fold": 2, "test_sharpe": 3.0, "test_sharpe_canonical": 1.0, "test_trades": 6},
    ]
    out = mod.aggregate(rows, "x")
    assert out["label"] == "x"
    assert out["n_folds"] == 2
    assert out["folds"] == [1, 2]
    assert out["mean_test_sharpe"] == pytest.approx(2.0)
    assert out["mean_test_sharpe_canonical"] == pytest.approx(1.5)
    assert out["total_test_trades"] == 10
    assert out["pct_positive_sharpe"] == pytest.approx(1.0)


def test_disjoint_annual_subset_all_overlap_keeps_earliest_only():
    rows = [
        {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-06-30"},
        {"fold": 2, "test_start": "2020-03-01", "test_end": "2020-08-31"},
        {"fold": 3, "test_start": "2020-05-01", "test_end": "2020-10-31"},
    ]
    kept, info = mod.disjoint_annual_subset(rows)
    assert [r["fold"] for r in kept] == [1]
    assert info["n_kept"] == 1
    assert info["folds"] == [1]
    assert info["years"] == [2020]


def test_disjoint_annual_subset_unsorted_across_years():
    rows = [
        {"fold": 5, "test_start": "2022-01-01", "test_end": "2022-12-31"},
        {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-12-31"},
        {"fold": 3, "test_start": "2021-01-01", "test_end": "2021-12-31"},
    ]
    kept, info = mod.disjoint_annual_subset(rows)
    assert [r["fold"] for r in kept] == [1, 3, 5]
    assert info["n_kept"] == 3
    assert info["years"] == [2020, 2021, 2022]


def test_excess_bootstrap_zero_diffs_ci_collapses():
    out = mod.excess_bootstrap([1.0, 1.0, 1.0], [1.0, 1.0, 1.0], 3)
    assert out["excess"] == 0.0
    assert out["fold_diffs"] == [0.0, 0.0, 0.0]
    assert out["block"] == 2
    assert out["seed"] == 20240101
    assert out["n_obs"] == 3
    assert out["primary_draws"] == 2000
    assert out["ci_low"] == 0.0
    assert out["ci_high"] == 0.0
    assert set(out["ci"]) == {"2000", "1000"}
    assert out["excludes_zero"] is False
    assert out["positive"] is False


def test_correlation_nan_heavy_series_returns_nan():
    idx = pd.date_range("2020-01-01", periods=3, tz="UTC")
    a = pd.Series([np.nan, np.nan, 1.0], index=idx)
    b = pd.Series([1.0, np.nan, np.nan], index=idx)
    assert np.isnan(mod.correlation(a, b))


def test_pooled_oos_returns_folds_outside_range_empty():
    idx = pd.date_range("2020-01-01", periods=4, tz="UTC", freq="D")
    sr = pd.Series([0.01, 0.02, 0.03, 0.04], index=idx)
    rows = [
        {"test_start": "2021-01-01", "test_end": "2021-12-31"},
        {"test_start": "2019-01-01", "test_end": "2019-12-31"},
    ]
    assert mod.pooled_oos_returns(sr, rows).empty
