"""Smoke tests for Cycle 931 mechanism comparison.

The original subprocess smoke test is retained (with ``check=False`` for
ruff PLW1510). The unit tests appended after it pin, on synthetic inputs
only (no canonical cache/state read, no writes to committed reports, no
``data/raw`` access, no network; ``run_comparison`` and the path builders
are monkeypatched where needed), the frozen Cycle-931 constants and
anchors, ``aggregate`` gate semantics, ``excess_bootstrap`` paired-CI
contract, ``breadth_by_fold`` / ``pooled_oos_returns`` / ``correlation``
helpers, the 1/N and riskparity path delegation, rendering on a synthetic
payload, and ``main`` exit codes / report writing to tmp paths.
"""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import mechanism_comparison_001 as mod

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "research" / "mechanism_comparison_001.py"


def test_script_runs_and_passes_structural():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        check=False,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "STRUCTURAL: PASS" in result.stdout


# ---------------------------------------------------------------------------
# Synthetic unit tests (no canonical data read, no committed writes)
# ---------------------------------------------------------------------------


def _rows(sharpes, canonical=None, trades=None):
    canonical = canonical if canonical is not None else [s + 1.0 for s in sharpes]
    trades = trades if trades is not None else [50] * len(sharpes)
    return [
        {
            "fold": i + 1,
            "test_sharpe": s,
            "test_sharpe_canonical": c,
            "test_trades": t,
        }
        for i, (s, c, t) in enumerate(zip(sharpes, canonical, trades))
    ]


def _agg(label, sharpes, trades=None):
    return mod.aggregate(_rows(sharpes, trades=trades), label)


def _excess(path, bench, n_folds=None):
    out = mod.excess_bootstrap(path, bench, n_folds or len(path))
    out["canonical_excess"] = out["excess"] + 0.01
    return out


def _payload(structural_pass=True):
    aggregates = {
        "incumbent": _agg("incumbent", [1.2, 0.8], trades=[70, 60]),
        "riskparity_001": _agg("riskparity_001", [0.9, 0.7], trades=[40, 40]),
        "one_over_n": _agg("one_over_n", [0.6, 0.4], trades=[30, 30]),
    }
    excess = {
        "incumbent": _excess([1.2, 0.8], [0.6, 0.4]),
        "riskparity_001": _excess([0.9, 0.7], [0.6, 0.4]),
    }
    fold_rows = {
        "incumbent": [
            {"fold": 8, "test_start": "2020-01-01", "test_end": "2020-12-31",
             "test_sharpe": 1.2},
            {"fold": 9, "test_start": "2021-01-01", "test_end": "2021-12-31",
             "test_sharpe": 0.8},
        ],
        "riskparity_001": [
            {"test_sharpe": 0.9}, {"test_sharpe": 0.7},
        ],
        "one_over_n": [
            {"test_sharpe": 0.6}, {"test_sharpe": 0.4},
        ],
    }
    window_metrics = {
        key: {"sharpe_backtest_cagr_scale": 0.5}
        for key in aggregates
    }
    return {
        "cycle": mod.CYCLE,
        "label": "synthetic-label",
        "label_detail": "synthetic detail",
        "decision": "synthetic-decision",
        "structural_pass": structural_pass,
        "checks": [
            {"name": "published_anchor_reproduced", "pass": True},
            {"name": "incumbent_fold_sharpes_match_published_record",
             "pass": True},
            {"name": "incumbent_reproduces_cycle929_complete_mean",
             "pass": True},
            {"name": "cycle930_riskparity_baseline_reproduced",
             "pass": True},
        ],
        "window_start": "2020-01-01",
        "window_end": "2021-12-31",
        "n_published_folds": 9,
        "n_complete_folds": 2,
        "n_incomplete_folds": 7,
        "complete_folds": [8, 9],
        "incomplete_folds": [1, 2, 3, 4, 5, 6, 7],
        "commission_bps": 1.0,
        "slippage_bps": 2.0,
        "cost_per_unit": 0.0003,
        "risk_free_annual": 0.02,
        "universe": ["SPY", "QQQ"],
        "aggregates": aggregates,
        "excess": excess,
        "correlations": {"incumbent": 0.5, "riskparity_001": 0.4},
        "correlation_incumbent_riskparity": 0.3,
        "window_metrics": window_metrics,
        "fold_rows": fold_rows,
        "published_anchor": {
            "mean_test_sharpe": 0.947307,
            "pct_positive_sharpe": 0.9166666666666666,
            "total_test_trades": 6013,
            "n_folds": 48,
            "max_fold_gap": 1e-6,
        },
        "cycle929_anchor": {
            "published_convention_mean": 0.787522,
            "recomputed_full_precision_mean": 0.7875221,
            "abs_gap_published_convention": 1e-7,
            "abs_gap_recomputed": 1e-7,
            "target": 0.787522,
        },
        "cycle930_cross_check": {"mean_test_sharpe": 0.778089},
    }


def test_frozen_constants_and_anchors():
    assert mod.CANDIDATE_ID == "tsmomentum_spytrend_001"
    assert mod.CYCLE == "931"
    assert mod.UNIVERSE == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert (mod.GATE_WF_MEAN_MIN, mod.GATE_POSITIVE_FOLD_MIN) == (0.9, 0.5)
    assert mod.GATE_POOLED_TRADES_MIN == 100
    assert mod.PUBLISHED_WF_MEAN == 0.947307
    assert mod.PUBLISHED_POSITIVE_RATE == pytest.approx(0.9166666666666666)
    assert mod.PUBLISHED_POOLED_TRADES == 6013
    assert mod.CYCLE929_COMPLETE_MEAN == 0.787522
    assert mod.CYCLE929_TOLERANCE == 1e-6
    assert mod.PUBLISHED_FOLD_TOLERANCE == 5e-5
    assert mod.CYCLE930_BASELINE_MEAN == 0.778089
    assert mod.BOOTSTRAP_SEED == 20240101
    assert mod.BOOTSTRAP_DRAWS == (2000, 1000)
    assert (mod.RISKPARITY_LOOKBACK, mod.RISKPARITY_CAP) == (63, 0.3)
    assert mod.SELF_OUTPUTS == {
        "research/reports/mechanism_comparison_001.md",
        "research/experiments/mechanism_comparison_001.md",
    }
    assert mod.OUT_REPORT.name == "mechanism_comparison_001.md"
    assert mod.RAW_DIR == REPO_ROOT / "data" / "raw"


def test_fail_raises_comparison_error():
    with pytest.raises(mod.ComparisonError, match="synthetic failure"):
        mod.fail("synthetic failure")


def test_fmt_and_gate_row():
    assert mod.fmt(None) == "n/a"
    assert mod.fmt(float("nan")) == "n/a"
    assert mod.fmt(1.23456789) == "1.234568"
    assert mod.fmt(1.23456789, digits=2) == "1.23"
    gate = {"value": 0.95, "threshold": 0.9, "comparison": ">=", "passed": True}
    assert mod._gate_row("g", gate) == "0.950000 >= 0.900000 -> PASS"
    gate["passed"] = False
    assert mod._gate_row("g", gate).endswith("-> FAIL")


def test_aggregate_closed_form_and_boundary_pass():
    # Mean exactly 0.9 passes the >= gate; pooled 110 > 100 passes.
    out = mod.aggregate(
        _rows([1.0, 0.8], canonical=[2.0, 1.0], trades=[60, 50]), "x"
    )
    assert out["label"] == "x"
    assert out["n_folds"] == 2
    assert out["folds"] == [1, 2]
    assert out["mean_test_sharpe"] == pytest.approx(0.9)
    assert out["median_test_sharpe"] == pytest.approx(0.9)
    assert out["min_test_sharpe"] == 0.8
    assert out["max_test_sharpe"] == 1.0
    assert out["mean_test_sharpe_canonical"] == pytest.approx(1.5)
    assert out["pct_positive_sharpe"] == 1.0
    assert out["total_test_trades"] == 110
    assert out["gates"]["wf_mean_oos_sharpe"]["passed"] is True
    assert out["gates"]["wf_mean_oos_sharpe"]["comparison"] == ">="
    assert out["gates"]["pooled_oos_trades"]["comparison"] == ">"
    assert out["gates_passed"] is True
    assert out["failed_gates"] == []


def test_aggregate_failing_gates_and_pooled_boundary():
    # Mean below 0.9 fails; pooled exactly 100 fails the strict > gate.
    out = mod.aggregate(
        _rows([0.5, -0.1], canonical=[1.5, 0.9], trades=[50, 50]), "y"
    )
    assert out["mean_test_sharpe"] == pytest.approx(0.2)
    assert out["pct_positive_sharpe"] == 0.5
    assert out["gates"]["positive_fold_rate"]["passed"] is True
    assert out["gates"]["pooled_oos_trades"]["passed"] is False
    assert out["gates_passed"] is False
    assert out["failed_gates"] == ["wf_mean_oos_sharpe", "pooled_oos_trades"]


def test_excess_bootstrap_constant_diff_collapses_and_block_rule():
    out = mod.excess_bootstrap([1.1] * 4, [1.0] * 4, n_folds=41)
    assert out["excess"] == pytest.approx(0.1)
    assert out["block"] == 5  # max(2, 41 // 8)
    assert out["seed"] == 20240101
    assert out["primary_draws"] == 2000
    for draws in ("2000", "1000"):
        ci = out["ci"][draws]
        assert ci["draws"] == int(draws)
        assert ci["ci_low"] == pytest.approx(0.1)
        assert ci["ci_high"] == pytest.approx(0.1)
    assert out["ci_low"] == pytest.approx(0.1)
    assert out["excludes_zero"] is True
    assert out["positive"] is True
    # Block rule max(2, n // 8) at other fold counts.
    for n_folds, block in [(8, 2), (16, 2), (24, 3)]:
        pair = [1.0, 0.0]
        got = mod.excess_bootstrap(pair, [0.5, 0.5], n_folds=n_folds)
        assert got["block"] == block
        assert got["ci_low"] <= got["excess"] <= got["ci_high"]


def test_excess_bootstrap_mismatched_lengths_fail_closed():
    with pytest.raises(mod.ComparisonError, match="same folds"):
        mod.excess_bootstrap([1.0], [1.0, 0.0], n_folds=2)


def test_correlation_perfect_and_short_series():
    a = pd.Series([1.0, 2.0, 3.0, 4.0])
    assert mod.correlation(a, a * 2.0) == pytest.approx(1.0)
    assert mod.correlation(a, -a) == pytest.approx(-1.0)
    assert np.isnan(mod.correlation(a.iloc[:2], a.iloc[:2] * 2.0))


def test_pooled_oos_returns_inclusive_bounds_and_empty():
    idx = pd.date_range("2020-01-01", periods=5, freq="D", tz="UTC")
    net = pd.Series([0.01, 0.02, 0.03, 0.04, 0.05], index=idx)
    rows = [
        {"test_start": "2020-01-02", "test_end": "2020-01-03"},
        {"test_start": "2020-01-05", "test_end": "2020-01-05"},
    ]
    out = mod.pooled_oos_returns(net, rows)
    assert list(out) == [0.02, 0.03, 0.05]
    empty = mod.pooled_oos_returns(net, [])
    assert empty.empty
    assert empty.dtype == float


def _valid_series():
    idx = pd.date_range("2020-01-01", periods=6, freq="D", tz="UTC")
    return pd.Series([5, 6, 7, 6, 5, 7], index=idx)


def test_breadth_by_fold_happy_path():
    splits = [
        {"test_start": "2020-01-02", "test_end": "2020-01-04"},
        {"test_start": "2020-01-05", "test_end": "2020-01-06"},
    ]
    out = mod.breadth_by_fold(_valid_series(), splits)
    assert out[0]["fold"] == 1
    assert out[0]["breadth_start"] == 6
    assert out[0]["breadth_min"] == 6
    assert out[0]["breadth_mean"] == pytest.approx((6 + 7 + 6) / 3)
    assert out[1]["breadth_start"] == 5
    assert out[1]["breadth_min"] == 5


def test_breadth_by_fold_empty_window_fails_closed():
    splits = [{"test_start": "2019-01-01", "test_end": "2019-01-02"}]
    with pytest.raises(mod.ComparisonError, match="no session"):
        mod.breadth_by_fold(_valid_series(), splits)


def test_breadth_by_fold_start_after_panel_fails_closed():
    splits = [{"test_start": "2020-01-07", "test_end": "2020-01-09"}]
    with pytest.raises(mod.ComparisonError, match="no session|after the end"):
        mod.breadth_by_fold(_valid_series(), splits)


def test_equal_weight_path_closed_form_on_synthetic_close():
    idx = pd.date_range("2020-01-01", periods=3, freq="D", tz="UTC")
    close = pd.DataFrame(
        {"A": [100.0, 110.0, 121.0], "B": [100.0, 100.0, 100.0]}, index=idx
    )
    net, weights = mod.equal_weight_path(close, cost=0.0003)
    assert weights.shape == close.shape
    assert (weights == 0.5).all().all()
    # Day 1: no return, no turnover. Days 2-3: 0.5 * 10% from A only.
    assert list(net) == pytest.approx([0.0, 0.05, 0.05])
    flat = pd.DataFrame(100.0, index=idx, columns=["A", "B"])
    flat_net, _ = mod.equal_weight_path(flat, cost=0.0003)
    assert list(flat_net) == [0.0, 0.0, 0.0]


def test_riskparity_path_delegates_to_builder_and_path_returns(monkeypatch):
    seen = {}

    def fake_build(close, lookback, cap):
        seen["build"] = (close, lookback, cap)
        return "weights-frame", {"synthetic": True}

    def fake_path(close, weights, cost):
        seen["path"] = (close, weights, cost)
        return "net-series", "weights-a", "turnover"

    monkeypatch.setattr(mod, "build_riskparity_weights", fake_build)
    monkeypatch.setattr(mod, "path_returns", fake_path)
    net, weights_a = mod.riskparity_path("close-frame", 63, 0.3, 0.0003)
    assert seen["build"] == ("close-frame", 63, 0.3)
    assert seen["path"] == ("close-frame", "weights-frame", 0.0003)
    assert (net, weights_a) == ("net-series", "weights-a")


def test_render_report_on_synthetic_payload():
    text = mod.render_report(_payload())
    assert "Like-for-like mechanism comparison" in text
    assert "Cycle 931" in text
    assert "synthetic-label" in text
    assert "2020-01-01 .. 2021-12-31" in text
    assert "3.0 bp per unit" in text
    assert "SPY, QQQ" in text
    assert "0.947307" in text


def test_render_experiment_on_synthetic_payload():
    text = mod.render_experiment(_payload())
    assert "Cycle 931" in text
    assert "SPY, QQQ" in text
    assert "20240101" in text
    assert "synthetic-label" in text


def test_main_no_report_prints_and_returns_zero(monkeypatch, capsys):
    monkeypatch.setattr(mod, "run_comparison", lambda: _payload(True))
    assert mod.main(["--no-report"]) == 0
    out = capsys.readouterr().out
    assert "STRUCTURAL: PASS" in out
    assert "PATH|incumbent|WF_MEAN_OOS_SHARPE|1.000000" in out
    assert "EXCESS|incumbent|" in out
    assert "(not written: --no-report)" in out


def test_main_structural_fail_returns_one(monkeypatch, capsys):
    monkeypatch.setattr(mod, "run_comparison", lambda: _payload(False))
    assert mod.main(["--no-report"]) == 1
    assert "STRUCTURAL: FAIL" in capsys.readouterr().out


def test_main_writes_reports_to_tmp_paths(monkeypatch, tmp_path, capsys):
    report_dir = tmp_path / "reports"
    exp_dir = tmp_path / "experiments"
    report_dir.mkdir()
    exp_dir.mkdir()
    monkeypatch.setattr(mod, "REPORTS_DIR", report_dir)
    monkeypatch.setattr(mod, "EXPERIMENTS_DIR", exp_dir)
    monkeypatch.setattr(mod, "OUT_REPORT", report_dir / mod.OUT_REPORT.name)
    monkeypatch.setattr(mod, "OUT_EXP", exp_dir / mod.OUT_EXP.name)
    monkeypatch.setattr(mod, "run_comparison", lambda: _payload(True))
    assert mod.main([]) == 0
    assert mod.OUT_REPORT.read_text(encoding="utf-8").startswith(
        "# Like-for-like mechanism comparison"
    )
    assert "Cycle 931" in mod.OUT_EXP.read_text(encoding="utf-8")
    assert "STRUCTURAL: PASS" in capsys.readouterr().out
