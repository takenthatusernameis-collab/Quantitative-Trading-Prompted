"""Dedicated regression tests for ``src/simulation/evaluation.py``.

The go/no-go evaluation module previously had no dedicated test file; its
helpers were only incidentally exercised through ``test_go_no_go_evaluation.py``
against the committed state. These tests pin the module's deterministic
behaviour on synthetic inputs so no network, cache, or canonical-state
dependency is needed.

Covered: ``_compare`` (all operators + invalid), ``evaluate_promotion_gates``
(fail-closed on missing keys / unknown metric / malformed gate defs),
``classify_psr`` (grey-zone boundaries), ``map_decision`` (all four decision
paths), ``GateEvaluation`` (dict access / pass_fail), ``GoNoGoConfig``
(defaults + custom), ``_compute_rolling_metrics`` (short / normal series),
``_compute_turnover_stats`` (empty / missing key / normal),
``_compute_risk_param_bounds`` (empty / no positive scales / normal),
``_compute_regime_persistence`` (empty / no prior exposure / normal),
``_load_backtest_baseline`` (all keys), ``GoNoGoResult`` (to_dict /
gate_results / gate_table), ``generate_evaluation_report`` (sections /
decision emoji), ``save_evaluation_report`` (tmp write / parent creation),
and ``DEFAULT_PSR_SEED``.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.simulation.evaluation import (  # noqa: E402
    DEFAULT_PSR_SEED,
    GateEvaluation,
    GoNoGoConfig,
    GoNoGoResult,
    _compare,
    _compute_regime_persistence,
    _compute_risk_param_bounds,
    _compute_rolling_metrics,
    _compute_turnover_stats,
    _load_backtest_baseline,
    classify_psr,
    evaluate_promotion_gates,
    generate_evaluation_report,
    map_decision,
)
from src.simulation.paper_trading import (  # noqa: E402
    PaperTradingConfig,
    PaperTradingState,
)

GREY_ZONE = {"lower": 0.5, "upper": 0.95}


def _synthetic_state(returns, regime_exposure=None) -> PaperTradingState:
    """Build a deterministic paper-trading state from a return series."""
    n = len(returns)
    start = date(2024, 1, 2)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(n)]
    if regime_exposure is None:
        regime_exposure = [1.0] * (n // 2) + [0.0] * (n - n // 2)
    nav = 100000.0
    peak = nav
    run_history = []
    for i, (ret, exposure) in enumerate(zip(returns, regime_exposure)):
        nav *= 1.0 + float(ret)
        peak = max(peak, nav)
        run_history.append(
            {
                "date": dates[i],
                "net_return": float(ret),
                "turnover": 0.01,
                "vol_scale": 1.0,
                "dd_scale": 1.0,
                "regime_exposure": exposure,
                "nav": nav,
            }
        )
    return PaperTradingState(
        last_run_date=dates[-1],
        current_positions={},
        cumulative_returns=[float(r) for r in returns],
        cumulative_pnl=[],
        cumulative_dates=dates,
        peak_nav=peak,
        current_nav=nav,
        max_drawdown=nav / peak - 1.0,
        drift_flags={},
        run_history=run_history,
        previous_regime_exposure=regime_exposure[-1],
    )


# ----------------------------------------------------------------------
# _compare
# ----------------------------------------------------------------------


def test_compare_all_operators():
    assert _compare(1.0, 1.0, "gte") is True
    assert _compare(0.9, 1.0, "gte") is False
    assert _compare(1.0, 1.0, "gt") is False
    assert _compare(1.1, 1.0, "gt") is True
    assert _compare(1.0, 1.0, "lte") is True
    assert _compare(1.1, 1.0, "lte") is False
    assert _compare(1.0, 1.0, "lt") is False
    assert _compare(0.9, 1.0, "lt") is True


def test_compare_invalid_operator_raises():
    with pytest.raises(ValueError, match="unsupported gate comparison"):
        _compare(1.0, 1.0, "eq")


# ----------------------------------------------------------------------
# evaluate_promotion_gates
# ----------------------------------------------------------------------


def test_evaluate_promotion_gates_basic():
    gate_defs = [
        {"name": "a", "metric": "paper_days", "threshold": 100.0, "comparison": "gte"},
        {"name": "b", "metric": "paper_sharpe", "threshold": 0.9, "comparison": "gte"},
    ]
    results = evaluate_promotion_gates({"paper_days": 126.0, "paper_sharpe": 1.0}, gate_defs)
    assert results[0].name == "a"
    assert results[0].passed is True
    assert results[1].name == "b"
    assert results[1].passed is True


def test_evaluate_promotion_gates_missing_required_key():
    gate_defs = [{"name": "a", "metric": "paper_days", "threshold": 100.0}]
    with pytest.raises(ValueError, match="missing required key 'comparison'"):
        evaluate_promotion_gates({"paper_days": 126.0}, gate_defs)


def test_evaluate_promotion_gates_unknown_metric_raises():
    gate_defs = [{"name": "a", "metric": "paper_days_typo", "threshold": 100.0, "comparison": "gte"}]
    with pytest.raises(ValueError, match="unknown metric"):
        evaluate_promotion_gates({"paper_days": 126.0}, gate_defs)


def test_evaluate_promotion_gates_empty_gate_defs():
    results = evaluate_promotion_gates({"paper_days": 126.0}, [])
    assert results == []


# ----------------------------------------------------------------------
# classify_psr
# ----------------------------------------------------------------------


def test_classify_psr_below_no_go():
    assert classify_psr(0.10, GREY_ZONE) == "below_no_go"


def test_classify_psr_grey_zone_lower_boundary():
    assert classify_psr(0.5, GREY_ZONE) == "grey_zone"


def test_classify_psr_grey_zone_upper_boundary():
    assert classify_psr(0.95, GREY_ZONE) == "above_go"


def test_classify_psr_above_go():
    assert classify_psr(0.99, GREY_ZONE) == "above_go"


# ----------------------------------------------------------------------
# map_decision
# ----------------------------------------------------------------------


def _mapping():
    return {
        "insufficient_track_record": "INCONCLUSIVE",
        "all_gates_pass": "GO",
        "psr_grey_zone_and_only_psr_gate_fails": "INCONCLUSIVE",
        "any_other_gate_fails": "NO-GO",
    }


def test_map_decision_all_gates_pass_yields_go():
    gates = [GateEvaluation(name="a", metric="m", value=1.0, threshold=0.5, comparison="gte", passed=True)]
    decision, rationale, conditions = map_decision(gates, 0.99, GREY_ZONE, _mapping())
    assert decision == "GO"
    assert rationale == "All promotion gates pass."


def test_map_decision_insufficient_track_record():
    failing = [GateEvaluation(name="track_record_length", metric="paper_days", value=100.0, threshold=126.0, comparison="gte", passed=False)]
    decision, rationale, conditions = map_decision(failing, 0.99, GREY_ZONE, _mapping())
    assert decision == "INCONCLUSIVE"
    assert "100" in rationale
    assert "126" in rationale
    assert "more trading days" in conditions


def test_map_decision_only_psr_fails_in_grey_zone_is_inconclusive():
    gates = [
        GateEvaluation(name="track_record_length", metric="paper_days", value=449.0, threshold=126.0, comparison="gte", passed=True),
        GateEvaluation(name="psr", metric="psr_normal", value=0.70, threshold=0.95, comparison="gte", passed=False),
    ]
    decision, rationale, conditions = map_decision(gates, 0.70, GREY_ZONE, _mapping())
    assert decision == "INCONCLUSIVE"
    assert "grey zone" in rationale


def test_map_decision_only_psr_fails_outside_grey_zone_is_no_go():
    gates = [
        GateEvaluation(name="track_record_length", metric="paper_days", value=449.0, threshold=126.0, comparison="gte", passed=True),
        GateEvaluation(name="psr", metric="psr_normal", value=0.10, threshold=0.95, comparison="gte", passed=False),
    ]
    decision, rationale, conditions = map_decision(gates, 0.10, GREY_ZONE, _mapping())
    assert decision == "NO-GO"


def test_map_decision_non_psr_gate_fails_is_no_go():
    gates = [
        GateEvaluation(name="track_record_length", metric="paper_days", value=449.0, threshold=126.0, comparison="gte", passed=True),
        GateEvaluation(name="max_drawdown", metric="paper_max_dd", value=-0.20, threshold=-0.15, comparison="gte", passed=False),
    ]
    decision, rationale, conditions = map_decision(gates, 0.99, GREY_ZONE, _mapping())
    assert decision == "NO-GO"


def test_map_decision_missing_required_keys_raises():
    gates = [GateEvaluation(name="a", metric="m", value=1.0, threshold=0.5, comparison="gte", passed=True)]
    bad_mapping = {"all_gates_pass": "GO"}
    with pytest.raises(ValueError, match="missing required keys"):
        map_decision(gates, 0.99, GREY_ZONE, bad_mapping)


# ----------------------------------------------------------------------
# GateEvaluation
# ----------------------------------------------------------------------


def test_gate_evaluation_dict_access():
    g = GateEvaluation(name="a", metric="paper_days", value=126.0, threshold=100.0, comparison="gte", passed=True, source="src")
    assert g["name"] == "a"
    assert g["metric"] == "paper_days"
    assert g["value"] == 126.0
    assert g["threshold"] == 100.0
    assert g["comparison"] == "gte"
    assert g["passed"] is True
    assert g["pass"] is True
    assert g["pass_fail"] == "PASS"
    assert g["source"] == "src"


def test_gate_evaluation_dict_access_unknown_key_raises():
    g = GateEvaluation(name="a", metric="m", value=1.0, threshold=0.5, comparison="gte", passed=True)
    with pytest.raises(KeyError):
        g["nonexistent"]


def test_gate_evaluation_pass_fail_false():
    g = GateEvaluation(name="a", metric="m", value=1.0, threshold=0.5, comparison="gte", passed=False)
    assert g.pass_fail == "FAIL"


# ----------------------------------------------------------------------
# GoNoGoConfig
# ----------------------------------------------------------------------


def test_go_no_go_config_defaults():
    cfg = GoNoGoConfig()
    assert cfg.min_days == 63
    assert cfg.target_sharpe == 0.9
    assert cfg.max_dd_threshold == 0.15
    assert cfg.psr_go_threshold == 0.95
    assert cfg.psr_no_go_threshold == 0.5
    assert cfg.bootstrap_samples == 1000
    assert cfg.block_size == 22
    assert cfg.psr_seed == DEFAULT_PSR_SEED


def test_go_no_go_config_custom():
    cfg = GoNoGoConfig(min_days=30, target_sharpe=1.0, max_dd_threshold=0.2, psr_seed=42)
    assert cfg.min_days == 30
    assert cfg.target_sharpe == 1.0
    assert cfg.max_dd_threshold == 0.2
    assert cfg.psr_seed == 42


def test_default_psr_seed_is_int():
    assert isinstance(DEFAULT_PSR_SEED, int)


# ----------------------------------------------------------------------
# _compute_rolling_metrics
# ----------------------------------------------------------------------


def test_compute_rolling_metrics_short_series():
    result = _compute_rolling_metrics([0.001], ["2024-01-02"], window=63)
    assert result == {"rolling_sharpe": 0.0, "rolling_max_dd": 0.0}


def test_compute_rolling_metrics_normal_series():
    returns = [0.001, -0.002, 0.003, -0.001, 0.002] * 20
    dates = [(date(2024, 1, 2) + timedelta(days=i)).isoformat() for i in range(len(returns))]
    result = _compute_rolling_metrics(returns, dates, window=63)
    assert "rolling_sharpe" in result
    assert "rolling_max_dd" in result
    assert isinstance(result["rolling_sharpe"], float)
    assert isinstance(result["rolling_max_dd"], float)


def test_compute_rolling_metrics_window_smaller_than_series():
    returns = [0.001] * 100
    dates = [(date(2024, 1, 2) + timedelta(days=i)).isoformat() for i in range(100)]
    result = _compute_rolling_metrics(returns, dates, window=10)
    assert result["rolling_sharpe"] == 0.0  # zero dispersion -> 0.0 Sharpe
    assert result["rolling_max_dd"] == 0.0  # constant positive returns -> no drawdown


# ----------------------------------------------------------------------
# _compute_turnover_stats
# ----------------------------------------------------------------------


def test_compute_turnover_stats_empty_state():
    state = PaperTradingState()
    assert _compute_turnover_stats(state) == {"turnover_median": 0.0, "turnover_p95": 0.0}


def test_compute_turnover_stats_no_turnover_key():
    state = PaperTradingState(run_history=[{"date": "2024-01-02", "nav": 100.0}])
    assert _compute_turnover_stats(state) == {"turnover_median": 0.0, "turnover_p95": 0.0}


def test_compute_turnover_stats_normal():
    state = PaperTradingState(
        run_history=[{"turnover": 0.01}, {"turnover": 0.02}, {"turnover": 0.03}, {"turnover": 0.04}, {"turnover": 0.05}]
    )
    stats = _compute_turnover_stats(state)
    assert stats["turnover_median"] == 0.03
    assert stats["turnover_p95"] == pytest.approx(0.048, abs=1e-6)


# ----------------------------------------------------------------------
# _compute_risk_param_bounds
# ----------------------------------------------------------------------


def test_compute_risk_param_bounds_empty_state():
    state = PaperTradingState()
    bounds = _compute_risk_param_bounds(state)
    assert bounds == {"vol_scale_min": 1.0, "vol_scale_max": 1.0, "dd_scale_min": 1.0, "dd_scale_max": 1.0}


def test_compute_risk_param_bounds_no_positive_scales():
    state = PaperTradingState(run_history=[{"vol_scale": 0.0, "dd_scale": 0.0}])
    bounds = _compute_risk_param_bounds(state)
    assert bounds == {"vol_scale_min": 1.0, "vol_scale_max": 1.0, "dd_scale_min": 1.0, "dd_scale_max": 1.0}


def test_compute_risk_param_bounds_normal():
    state = PaperTradingState(
        run_history=[
            {"vol_scale": 1.0, "dd_scale": 1.0},
            {"vol_scale": 1.5, "dd_scale": 0.5},
            {"vol_scale": 0.8, "dd_scale": 1.2},
        ]
    )
    bounds = _compute_risk_param_bounds(state)
    assert bounds["vol_scale_min"] == 0.8
    assert bounds["vol_scale_max"] == 1.5
    assert bounds["dd_scale_min"] == 0.5
    assert bounds["dd_scale_max"] == 1.2


# ----------------------------------------------------------------------
# _compute_regime_persistence
# ----------------------------------------------------------------------


def test_compute_regime_persistence_empty_state():
    state = PaperTradingState()
    result = _compute_regime_persistence(state)
    assert result == {"regime_stable": True, "regime_persistence_days": 0, "current_regime": 1.0}


def test_compute_regime_persistence_no_previous_exposure():
    state = PaperTradingState(
        previous_regime_exposure=None,
        run_history=[{"regime_exposure": 1.0}, {"regime_exposure": 1.0}],
    )
    result = _compute_regime_persistence(state)
    # Only 2 sessions < 5 threshold -> not stable
    assert result["regime_stable"] is False
    assert result["regime_persistence_days"] == 2
    assert result["current_regime"] == 1.0


def test_compute_regime_persistence_with_previous_exposure():
    state = PaperTradingState(
        previous_regime_exposure=1.0,
        run_history=[
            {"regime_exposure": 1.0},
            {"regime_exposure": 1.0},
            {"regime_exposure": 1.0},
            {"regime_exposure": 1.0},
            {"regime_exposure": 1.0},
        ],
    )
    result = _compute_regime_persistence(state)
    assert result["regime_stable"] is True
    assert result["regime_persistence_days"] == 5


def test_compute_regime_persistence_low_persistence_not_stable():
    state = PaperTradingState(
        previous_regime_exposure=0.0,
        run_history=[{"regime_exposure": 1.0}],
    )
    result = _compute_regime_persistence(state)
    # current_regime = previous_regime_exposure = 0.0; run_history[0] = 1.0 != 0.0 -> persistence 0
    assert result["regime_stable"] is False
    assert result["regime_persistence_days"] == 0


# ----------------------------------------------------------------------
# _load_backtest_baseline
# ----------------------------------------------------------------------


def test_load_backtest_baseline_all_keys():
    baseline = _load_backtest_baseline()
    expected_keys = {
        "sharpe", "sortino", "annualized_return", "annualized_volatility",
        "max_drawdown", "total_return", "trades", "annualized_turnover",
        "profit_factor", "avg_exposure", "daily_var_95", "daily_cvar_95",
    }
    assert set(baseline) == expected_keys
    assert baseline["sharpe"] == 1.4178
    assert baseline["max_drawdown"] == -0.0779
    assert baseline["trades"] == 1196


# ----------------------------------------------------------------------
# GoNoGoResult
# ----------------------------------------------------------------------


def test_go_no_go_result_to_dict():
    result = GoNoGoResult(
        decision="GO",
        candidate_id="test",
        evaluation_date="2024-01-02",
        paper_days=126,
        paper_sharpe=1.0,
        paper_max_dd=-0.05,
        paper_total_return=0.1,
        paper_ann_return=0.1,
        paper_volatility=0.1,
        paper_trade_count=100,
        paper_annualized_turnover=1.0,
        paper_sortino=1.5,
        paper_profit_factor=1.3,
        psr_normal=0.99,
        psr_empirical=0.98,
        sharpe_se=0.05,
        sharpe_ci_lower=0.9,
        sharpe_ci_upper=1.08,
        regime_stable=True,
        regime_persistence_days=10,
        vol_scale_min=0.9,
        vol_scale_max=1.1,
        dd_scale_min=0.3,
        dd_scale_max=1.7,
        turnover_median=0.01,
        turnover_p95=0.05,
        drift_flags_count=0,
        rationale="All gates pass.",
        conditions_for_reevaluation="Monitor.",
        gates=[],
        psr_zone="above_go",
        failed_gates=[],
        decision_mapping={},
    )
    d = result.to_dict()
    assert d["decision"] == "GO"
    assert d["candidate_id"] == "test"
    assert d["paper_days"] == 126


def test_go_no_go_result_gate_results_property():
    gates = [GateEvaluation(name="a", metric="m", value=1.0, threshold=0.5, comparison="gte", passed=True)]
    result = GoNoGoResult(
        decision="GO", candidate_id="t", evaluation_date="2024-01-02",
        paper_days=10, paper_sharpe=1.0, paper_max_dd=-0.05,
        paper_total_return=0.1, paper_ann_return=0.1, paper_volatility=0.1,
        paper_trade_count=10, paper_annualized_turnover=1.0,
        paper_sortino=1.5, paper_profit_factor=1.3,
        psr_normal=0.99, psr_empirical=0.98, sharpe_se=0.05,
        sharpe_ci_lower=0.9, sharpe_ci_upper=1.08,
        regime_stable=True, regime_persistence_days=5,
        vol_scale_min=0.9, vol_scale_max=1.1, dd_scale_min=0.3, dd_scale_max=1.7,
        turnover_median=0.01, turnover_p95=0.05, drift_flags_count=0,
        rationale="r", conditions_for_reevaluation="c", gates=gates,
        psr_zone="above_go", failed_gates=[], decision_mapping={},
    )
    assert result.gate_results == gates
    assert result.gate_table == gates


# ----------------------------------------------------------------------
# generate_evaluation_report
# ----------------------------------------------------------------------


def test_generate_evaluation_report_go():
    cfg = GoNoGoConfig()
    result = GoNoGoResult(
        decision="GO", candidate_id="test", evaluation_date="2024-01-02",
        paper_days=200, paper_sharpe=1.2, paper_max_dd=-0.05,
        paper_total_return=0.15, paper_ann_return=0.15, paper_volatility=0.12,
        paper_trade_count=150, paper_annualized_turnover=1.2,
        paper_sortino=1.8, paper_profit_factor=1.4,
        psr_normal=0.99, psr_empirical=0.98, sharpe_se=0.05,
        sharpe_ci_lower=0.9, sharpe_ci_upper=1.08,
        regime_stable=True, regime_persistence_days=10,
        vol_scale_min=0.9, vol_scale_max=1.1, dd_scale_min=0.3, dd_scale_max=1.7,
        turnover_median=0.01, turnover_p95=0.05, drift_flags_count=0,
        rationale="All gates pass.", conditions_for_reevaluation="Monitor.",
        gates=[], psr_zone="above_go", failed_gates=[],
        decision_mapping={}, rolling_sharpe_63d_backtest_scale=1.0,
        sharpe_convention="arithmetic_annualized_rf0", gates_source="",
    )
    report = generate_evaluation_report(result, cfg)
    assert "# Go/No-Go Evaluation Report" in report
    assert "**Candidate:** test" in report
    assert "Decision: ✅ GO" in report
    assert "All gates pass." in report
    assert "Probabilistic Sharpe Ratio (normal)" in report
    assert "Promotion Gate Table" in report
    assert "Drift Assessment" in report


def test_generate_evaluation_report_no_go():
    cfg = GoNoGoConfig()
    result = GoNoGoResult(
        decision="NO-GO", candidate_id="test", evaluation_date="2024-01-02",
        paper_days=200, paper_sharpe=0.5, paper_max_dd=-0.20,
        paper_total_return=-0.05, paper_ann_return=-0.05, paper_volatility=0.20,
        paper_trade_count=50, paper_annualized_turnover=2.0,
        paper_sortino=0.5, paper_profit_factor=0.8,
        psr_normal=0.10, psr_empirical=0.08, sharpe_se=0.10,
        sharpe_ci_lower=0.0, sharpe_ci_upper=0.2,
        regime_stable=False, regime_persistence_days=1,
        vol_scale_min=0.5, vol_scale_max=3.0, dd_scale_min=0.1, dd_scale_max=5.0,
        turnover_median=0.6, turnover_p95=0.9, drift_flags_count=3,
        rationale="Gates fail.", conditions_for_reevaluation="Revise.",
        gates=[], psr_zone="below_no_go", failed_gates=["max_drawdown"],
        decision_mapping={}, rolling_sharpe_63d_backtest_scale=0.5,
        sharpe_convention="arithmetic_annualized_rf0", gates_source="",
    )
    report = generate_evaluation_report(result, cfg)
    assert "Decision: ❌ NO-GO" in report
    assert "**Candidate:** test" in report
    assert "Gates fail." in report
    assert "max_drawdown" in report


def test_generate_evaluation_report_inconclusive():
    cfg = GoNoGoConfig()
    result = GoNoGoResult(
        decision="INCONCLUSIVE", candidate_id="test", evaluation_date="2024-01-02",
        paper_days=100, paper_sharpe=1.0, paper_max_dd=-0.05,
        paper_total_return=0.1, paper_ann_return=0.1, paper_volatility=0.1,
        paper_trade_count=100, paper_annualized_turnover=1.0,
        paper_sortino=1.5, paper_profit_factor=1.3,
        psr_normal=0.70, psr_empirical=0.68, sharpe_se=0.08,
        sharpe_ci_lower=0.55, sharpe_ci_upper=0.85,
        regime_stable=True, regime_persistence_days=5,
        vol_scale_min=0.9, vol_scale_max=1.1, dd_scale_min=0.3, dd_scale_max=1.7,
        turnover_median=0.01, turnover_p95=0.05, drift_flags_count=0,
        rationale="PSR in grey zone.", conditions_for_reevaluation="Collect more data.",
        gates=[], psr_zone="grey_zone", failed_gates=["psr"],
        decision_mapping={}, rolling_sharpe_63d_backtest_scale=0.8,
        sharpe_convention="arithmetic_annualized_rf0", gates_source="",
    )
    report = generate_evaluation_report(result, cfg)
    assert "Decision: ⏳ INCONCLUSIVE" in report
    assert "PSR in grey zone." in report


# ----------------------------------------------------------------------
# save_evaluation_report
# ----------------------------------------------------------------------


def test_save_evaluation_report_writes_to_tmp_path(tmp_path):
    cfg = GoNoGoConfig()
    result = GoNoGoResult(
        decision="GO", candidate_id="test", evaluation_date="2024-01-02",
        paper_days=200, paper_sharpe=1.2, paper_max_dd=-0.05,
        paper_total_return=0.15, paper_ann_return=0.15, paper_volatility=0.12,
        paper_trade_count=150, paper_annualized_turnover=1.2,
        paper_sortino=1.8, paper_profit_factor=1.4,
        psr_normal=0.99, psr_empirical=0.98, sharpe_se=0.05,
        sharpe_ci_lower=0.9, sharpe_ci_upper=1.08,
        regime_stable=True, regime_persistence_days=10,
        vol_scale_min=0.9, vol_scale_max=1.1, dd_scale_min=0.3, dd_scale_max=1.7,
        turnover_median=0.01, turnover_p95=0.05, drift_flags_count=0,
        rationale="All gates pass.", conditions_for_reevaluation="Monitor.",
        gates=[], psr_zone="above_go", failed_gates=[],
        decision_mapping={}, rolling_sharpe_63d_backtest_scale=1.0,
        sharpe_convention="arithmetic_annualized_rf0", gates_source="",
    )
    out_path = tmp_path / "subdir" / "report.md"
    from src.simulation.evaluation import save_evaluation_report
    save_evaluation_report(result, cfg, out_path)
    assert out_path.exists()
    text = out_path.read_text()
    assert "# Go/No-Go Evaluation Report" in text
    assert "**Candidate:** test" in text
