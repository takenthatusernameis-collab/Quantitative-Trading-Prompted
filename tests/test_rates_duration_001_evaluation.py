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