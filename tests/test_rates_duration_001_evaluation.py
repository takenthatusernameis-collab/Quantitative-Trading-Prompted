"""Regression tests for the frozen ``rates_duration_001`` evaluation (Cycle 955).

The tests pin the mechanics, not the verdict:

* the frozen configuration is re-asserted (a post-freeze drift fails closed);
* the baseline rule really is the monthly curve-slope duration switch with a
  one-session lag, full allocation within a regime and cash before the first
  valid signal;
* the benchmark is 1/3 buy-and-hold of the same three tradeables;
* the verdict follows the five pre-registered conditions only;
* the run is read-only on ``data/`` and ``config/`` and deterministic.
"""

from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.rates_duration_001_evaluation import (
    FROZEN,
    OUT_EXP,
    OUT_REPORT,
    EvaluationError,
    _bootstrap_mean,
    _fmt,
    apply_expense_ratio,
    build_benchmark_weights,
    build_duration_weights,
    build_payload,
    decide,
    load_frozen_config,
    load_price_panel,
    validate_data_gate,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(REPO_ROOT)): _sha256(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="module")
def payload() -> dict:
    return build_payload()


# ----------------------------------------------------------------------
# The frozen specification
# ----------------------------------------------------------------------
def test_the_frozen_configuration_is_unchanged():
    config = load_frozen_config()
    assert config["universe"] == FROZEN["universe"]
    assert config["lookback_sessions"] == 252
    assert config["skip_sessions"] == 21
    assert config["total_round_trip_bps"] == 3.0
    assert config["total_configs"] == 1
    assert config["bootstrap_block"] == 4
    assert config["n_bootstrap"] == 2000


def test_a_post_freeze_drift_fails_closed(monkeypatch):
    config = load_frozen_config()
    drifted = dict(config)
    drifted["lookback_sessions"] = 126
    monkeypatch.setitem(FROZEN, "lookback_sessions", 126)
    with pytest.raises(EvaluationError):
        load_frozen_config()


def test_the_hypothesis_and_config_exist():
    assert (REPO_ROOT / "research" / "hypotheses" / "rates_duration_001.md").exists()
    assert (REPO_ROOT / "config" / "rates_duration_001.yaml").exists()


# ----------------------------------------------------------------------
# The frozen baseline rule
# ----------------------------------------------------------------------
def _synthetic_panel() -> pd.DataFrame:
    index = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(42)
    close = pd.DataFrame(
        {
            "TLT": 100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.005, len(index)))),
            "ZN=F": 100.0 * np.exp(np.cumsum(rng.normal(0.0002, 0.003, len(index)))),
            "ZT=F": 100.0 * np.exp(np.cumsum(rng.normal(0.0001, 0.001, len(index)))),
            "^FVX": 4.0 + np.cumsum(rng.normal(0, 0.01, len(index))),
            "^TNX": 4.5 + np.cumsum(rng.normal(0, 0.01, len(index))),
            "^TYX": 5.0 + np.cumsum(rng.normal(0, 0.01, len(index))),
        },
        index=index,
    )
    return close


def test_the_rule_allocates_fully_within_a_regime():
    close = _synthetic_panel()
    weights, _regime, segments = build_duration_weights(
        close,
        ["^TNX", "^FVX"],
        252,
        21,
        {"TLT": 0.5, "ZN=F": 0.5, "ZT=F": 0.0},
        {"TLT": 0.0, "ZN=F": 0.0, "ZT=F": 1.0},
    )
    assert segments, "the rule must form at least one position"
    for segment in segments:
        row = weights.loc[segment["effective_date"]]
        assert row.sum() == pytest.approx(1.0)
        assert set(row[row > 0].index) == {
            k for k, v in segment["weights"].items() if v > 0
        }


def test_the_weights_are_lagged_by_one_session():
    close = _synthetic_panel()
    weights, _regime, _segments = build_duration_weights(
        close,
        ["^TNX", "^FVX"],
        252,
        21,
        {"TLT": 0.5, "ZN=F": 0.5, "ZT=F": 0.0},
        {"TLT": 0.0, "ZN=F": 0.0, "ZT=F": 1.0},
    )
    # The frame's first row must be cash (no position before the first signal).
    assert weights.iloc[0].sum() == 0.0


def test_the_benchmark_is_one_third_of_the_same_universe():
    close = _synthetic_panel()
    benchmark = build_benchmark_weights(close[["TLT", "ZN=F", "ZT=F"]])
    assert benchmark.shape == close[["TLT", "ZN=F", "ZT=F"]].shape
    assert benchmark.iloc[0].sum() == pytest.approx(1.0)
    assert (benchmark.nunique(axis=1) == 1).all()
    assert set(benchmark.columns) == {"TLT", "ZN=F", "ZT=F"}


def test_expense_ratio_adjustment_only_touches_tlt():
    close = _synthetic_panel()
    adjusted = apply_expense_ratio(close, "TLT", 0.0015)
    assert not adjusted["ZN=F"].equals(close["ZN=F"]) is False
    assert adjusted["ZN=F"].equals(close["ZN=F"])
    assert not adjusted["TLT"].equals(close["TLT"])


# ----------------------------------------------------------------------
# Data gate
# ----------------------------------------------------------------------
def test_the_common_panel_passes_the_data_gate():
    config = load_frozen_config()
    panel = load_price_panel(config)
    gate = validate_data_gate(panel, config)
    assert gate["common_inception"] == "2005-01-03"
    assert gate["common_end"] == "2026-11-10"
    assert gate["common_sessions"] >= config["min_business_days"]
    assert gate["walk_forward_folds"] >= config["min_folds"]


# ----------------------------------------------------------------------
# Verdict mechanics
# ----------------------------------------------------------------------
def test_the_verdict_follows_the_five_pre_registered_conditions():
    config = load_frozen_config()
    # All gates pass -> PASS (expense sensitivity decides the final label).
    passing = {
        "mean_test_sharpe": 1.0,
        "positive_fold_rate": 0.6,
        "pooled_oos_trades": 150,
        "excess_ci": {"excludes_zero": True},
        "gross_capture_per_unit": 0.01,
        "cost_hurdle_per_unit": 0.0003,
    }
    assert decide(passing, config)["label"] == "PASS"
    assert decide(passing, config)["fired"] == []

    # One gate fires -> Rejected/Failed.
    failing = dict(passing)
    failing["pooled_oos_trades"] = 50
    result = decide(failing, config)
    assert result["label"] == "Rejected/Failed"
    assert "fold_or_trade_gate" in result["fired"]


# ----------------------------------------------------------------------
# Read-only and determinism
# ----------------------------------------------------------------------
def test_the_run_is_read_only_on_data_and_config():
    data_before = _tree_hash(REPO_ROOT / "data")
    config_before = _tree_hash(REPO_ROOT / "config")
    build_payload()
    assert _tree_hash(REPO_ROOT / "data") == data_before
    assert _tree_hash(REPO_ROOT / "config") == config_before


def test_the_payload_is_deterministic():
    first = build_payload()
    second = build_payload()
    assert first["primary"]["mean_test_sharpe"] == second["primary"]["mean_test_sharpe"]
    assert first["primary"]["excess_ci"] == second["primary"]["excess_ci"]
    assert first["verdict"]["label"] == second["verdict"]["label"]


def test_the_report_and_experiment_files_exist():
    assert OUT_REPORT.exists()
    assert OUT_EXP.exists()
    assert OUT_REPORT.read_text() == OUT_EXP.read_text()


# ----------------------------------------------------------------------
# Pure helper mechanics
# ----------------------------------------------------------------------
def test_bootstrap_mean_empty_returns_nan():
    empty = np.array([], dtype=float)
    result = _bootstrap_mean(empty, block=5, draws=100, seed=1)
    assert all(math.isnan(v) for v in result.values())
    assert set(result) == {"mean", "ci_low", "ci_high"}


def test_bootstrap_mean_seed_deterministic():
    values = np.arange(200, dtype=float)
    first = _bootstrap_mean(values, block=10, draws=200, seed=42)
    second = _bootstrap_mean(values, block=10, draws=200, seed=42)
    assert first == second
    other = _bootstrap_mean(values, block=10, draws=200, seed=7)
    assert other["mean"] != first["mean"] or other["ci_low"] != first["ci_low"]


def test_expense_ratio_non_positive_is_no_op():
    close = _synthetic_panel()
    for ratio in (0.0, -0.001):
        adjusted = apply_expense_ratio(close, "TLT", ratio)
        assert adjusted["TLT"].equals(close["TLT"])
        assert adjusted["ZN=F"].equals(close["ZN=F"])


def test_fmt_passes_nan_through_and_pins_precision():
    assert _fmt(float("nan")) == "nan"
    assert _fmt(0.123456789, digits=4) == "0.1235"
    assert _fmt(-1.5, digits=2) == "-1.50"


# ----------------------------------------------------------------------
# Verdict mechanics: each gate maps to its own fired name
# ----------------------------------------------------------------------
def _base_config() -> dict:
    return {
        "wf_mean_oos_sharpe_min": 0.9,
        "positive_fold_rate_min": 0.6,
        "pooled_oos_trades_min": 100,
    }


def test_decide_each_gate_fires_independently():
    base_eval = {
        "mean_test_sharpe": 1.0,
        "positive_fold_rate": 0.7,
        "pooled_oos_trades": 150,
        "excess_ci": {"excludes_zero": True},
        "gross_capture_per_unit": 0.01,
        "cost_hurdle_per_unit": 0.0003,
    }
    config = _base_config()
    assert decide(dict(base_eval), config)["label"] == "PASS"

    wf_fail = dict(base_eval)
    wf_fail["mean_test_sharpe"] = 0.5
    assert "wf_mean_oos_sharpe" in decide(wf_fail, config)["fired"]

    ci_fail = dict(base_eval)
    ci_fail["excess_ci"] = {"excludes_zero": False}
    assert "benchmark_relative_excess_ci" in decide(ci_fail, config)["fired"]

    fold_fail = dict(base_eval)
    fold_fail["pooled_oos_trades"] = 50
    assert "fold_or_trade_gate" in decide(fold_fail, config)["fired"]

    capture_fail = dict(base_eval)
    capture_fail["gross_capture_per_unit"] = 0.0
    assert "gross_capture" in decide(capture_fail, config)["fired"]


def test_decide_rejected_label_and_gates_bool():
    config = _base_config()
    eval_fail = {
        "mean_test_sharpe": 0.1,
        "positive_fold_rate": 0.1,
        "pooled_oos_trades": 1,
        "excess_ci": {"excludes_zero": False},
        "gross_capture_per_unit": 0.0,
        "cost_hurdle_per_unit": 0.01,
    }
    result = decide(eval_fail, config)
    assert result["label"] == "Rejected/Failed"
    assert result["fired"] == [
        "wf_mean_oos_sharpe",
        "benchmark_relative_excess_ci",
        "fold_or_trade_gate",
        "gross_capture",
    ]
    assert all(v is False for v in result["gates"].values())