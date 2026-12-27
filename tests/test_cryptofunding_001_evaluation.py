"""Reproducibility guard for the cryptofunding_001 evaluation report.

The two subprocess tests below are the original byte-reproducibility guard.
The unit tests appended after them pin, on synthetic inputs only (no
canonical cache/state read, no writes to committed reports, no
``data/raw`` access, no network; ``build_payload`` is monkeypatched in the
``main`` tests), the frozen-config contract, the frozen cost model, the
correction/report rendering, ``run_checks`` semantics, and the metric
delegation of ``research/cryptofunding_001_evaluation.py`` (Cycle-945
correction of the Cycle-944 cost-model defect).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import cryptofunding_001_evaluation as mod

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "cryptofunding_001_evaluation.md"
SCRIPT = "research/cryptofunding_001_evaluation.py"


def test_committed_report_is_reproducible_from_a_fresh_run():
    committed = REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed cryptofunding_001_evaluation report is not "
        "reproduced byte-identically by a fresh run"
    )


def test_guard_detects_a_mutated_data_cell():
    committed = REPORT.read_text()
    assert "6.5212" in committed
    mutated = committed.replace("6.5212", "9.9999", 1)
    assert mutated != committed


# ---------------------------------------------------------------------------
# Synthetic unit tests (no canonical data read, no committed writes)
# ---------------------------------------------------------------------------

_RULE = "funding_positive_lagged"


def _payload() -> dict:
    rows = {
        "gross_no_cost": {"full_ann": 0.08, "oos_ann": 0.07, "oos_sharpe": 0.5},
        "frozen_config": {"full_ann": 0.05, "oos_ann": 0.04, "oos_sharpe": 0.3},
        "cycle891_flat_3bp": {"full_ann": 0.06, "oos_ann": 0.05, "oos_sharpe": 0.4},
        "cycle892_venue_taker_rf": {
            "full_ann": 0.055,
            "oos_ann": 0.045,
            "oos_sharpe": 0.35,
        },
    }
    return {
        "cycle": mod.CYCLE,
        "first_published_cycle": mod.FIRST_PUBLISHED_CYCLE,
        "config": {
            "candidate_id": "cryptofunding_001",
            "universe": ["BTCUSDT", "ETHUSDT"],
            "annualization": 365,
            "total_round_trip_bps": 5.0,
            "capital_charge_annual": 0.02,
        },
        "cost_model": {
            "key": "frozen_flat_5bp_capital_rf",
            "label": "synthetic",
            "kind": "flat",
            "flat_bps_per_unit": 5.0,
            "capital_charge_annual": 0.02,
        },
        "identity": {"BTCUSDT": 0.0, "ETHUSDT": 0.0},
        "per_symbol_gate_results": {
            _RULE: {"promotion_gate_pass": False, "pooled_oos_position_round_trips": 12}
        },
        "per_symbol_mean_oos_sharpe": {_RULE: 0.25},
        "portfolio_net_ann": 0.05,
        "portfolio_gross_ann": 0.08,
        "reconciliation": {_RULE: rows},
        "published_cycle944": {
            "headline_rule": _RULE,
            "headline_net_ann": 0.08,
            "applied_cost_bps_per_unit": 0.02,
            "per_symbol_mean_oos_sharpe": {_RULE: 0.5},
        },
        "overall": "PASS",
        "data_unchanged": True,
        "config_unchanged": True,
        "artifacts_unchanged": True,
    }


def _frozen_yaml_dict() -> dict:
    f = mod.FROZEN
    return {
        "candidate_id": f["candidate_id"],
        "universe": list(f["universe"]),
        "history_start": f["history_start"],
        "history_end": f["history_end"],
        "signal": {
            "type": f["signal_type"],
            "entry_condition": f["entry_condition"],
            "rebalance": f["rebalance"],
            "rebalance_freq": f["rebalance_freq"],
            "rebalance_per_year": f["rebalance_per_year"],
        },
        "portfolio": {
            "leg_weight": f["leg_weight"],
            "gross_exposure_max": f["gross_exposure_max"],
        },
        "cost_model": {
            "commission_bps_per_unit": f["commission_bps_per_unit"],
            "slippage_bps_per_unit": f["slippage_bps_per_unit"],
            "total_round_trip_bps": f["total_round_trip_bps"],
            "capital_charge_annual": f["capital_charge_annual"],
        },
        "execution": {"annualization": f["annualization"]},
        "evaluation": {
            "walk_forward": {
                "purge_days": f["purge_days"],
                "embargo_days": f["embargo_days"],
            },
            "promotion_gates": {
                "wf_mean_oos_sharpe_min": f["wf_mean_oos_sharpe_min"],
                "positive_fold_rate_min": f["positive_fold_rate_min"],
                "pooled_oos_trades_min": f["pooled_oos_trades_min"],
            },
        },
        "risk_overlay": {"none": True},
    }


def _write_frozen_config(tmp_path, monkeypatch, mutate=None) -> None:
    cfg = _frozen_yaml_dict()
    if mutate is not None:
        mutate(cfg)
    config_path = tmp_path / "cryptofunding_001.yaml"
    config_path.write_text(yaml.safe_dump(cfg))
    hypothesis_path = tmp_path / "cryptofunding_001.md"
    hypothesis_path.write_text("# frozen hypothesis (synthetic)\n")
    monkeypatch.setattr(mod, "CONFIG_PATH", config_path)
    monkeypatch.setattr(mod, "HYPOTHESIS_PATH", hypothesis_path)


def test_pinned_constants_and_reconciliation_models():
    assert (mod.CYCLE, mod.FIRST_PUBLISHED_CYCLE) == ("945", "944")
    assert mod.HEADLINE_RULE == "funding_positive_lagged"
    assert mod.OUT_REPORT.name == "cryptofunding_001_evaluation.md"
    assert mod.OUT_EXP.name == "cryptofunding_001_evaluation.md"
    assert mod.FROZEN["total_round_trip_bps"] == 5.0
    assert mod.FROZEN["capital_charge_annual"] == 0.02
    assert mod.FROZEN["annualization"] == 365
    assert (mod.FROZEN["purge_days"], mod.FROZEN["embargo_days"]) == (2, 2)
    assert mod.FROZEN["universe"] == ["BTCUSDT", "ETHUSDT"]
    assert mod.RECONCILIATION_MODELS == {
        "frozen_config": "frozen_flat_5bp_capital_rf",
        "cycle891_flat_3bp": "flat_3bp",
        "cycle892_venue_taker_rf": "realistic_rf",
    }


def test_fail_raises_evaluation_error():
    with pytest.raises(mod.EvaluationError, match="synthetic failure"):
        mod.fail("synthetic failure")


def test_frozen_cost_model_reads_frozen_values():
    model = mod.frozen_cost_model(
        {"total_round_trip_bps": 5.0, "capital_charge_annual": 0.02}
    )
    assert model.key == "frozen_flat_5bp_capital_rf"
    assert model.kind == "flat"
    assert model.flat_bps == 5.0
    assert model.capital_rate_annual == 0.02
    assert "5.0 bp per unit" in model.label
    assert "2.00%/yr" in model.label


def test_load_frozen_config_accepts_matching_synthetic_config(tmp_path, monkeypatch):
    _write_frozen_config(tmp_path, monkeypatch)
    observed = mod.load_frozen_config()
    assert observed == mod.FROZEN


def test_load_frozen_config_fails_closed_on_drift(tmp_path, monkeypatch):
    def mutate(cfg):
        cfg["cost_model"]["total_round_trip_bps"] = 9.0

    _write_frozen_config(tmp_path, monkeypatch, mutate=mutate)
    with pytest.raises(mod.EvaluationError, match="drifted") as excinfo:
        mod.load_frozen_config()
    assert "total_round_trip_bps=9.0" in str(excinfo.value)


def test_load_frozen_config_fails_closed_when_risk_overlay_enabled(
    tmp_path, monkeypatch
):
    def mutate(cfg):
        cfg["risk_overlay"]["none"] = False

    _write_frozen_config(tmp_path, monkeypatch, mutate=mutate)
    with pytest.raises(mod.EvaluationError, match="risk overlay"):
        mod.load_frozen_config()


def test_load_frozen_config_fails_closed_on_missing_config(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "missing.yaml")
    monkeypatch.setattr(mod, "HYPOTHESIS_PATH", tmp_path / "missing.md")
    with pytest.raises(mod.EvaluationError, match="missing"):
        mod.load_frozen_config()


def test_correction_table_pins_cycle944_defect_and_corrected_values():
    text = "\n".join(mod._correction_table(_payload()))
    assert "| Item | Cycle 944 (as published) | Cycle 945 (corrected) |" in text
    assert "0.02 bp/unit" in text
    assert "5.0 bp/unit" in text
    assert "2.00%/yr on the spot leg" in text
    assert "5.0000%" in text  # corrected headline net ann (0.05)
    assert "8.0000%" in text  # gross ann, unchanged
    assert f"Mean per-symbol OOS Sharpe, `{_RULE}` | 0.500 | 0.250" in text


def test_render_report_on_synthetic_payload():
    text = mod.render_report(_payload())
    assert text.startswith("# Cycle 945: cryptofunding_001 evaluation")
    assert "5.0 bp/unit (flat)" in text
    assert "Portfolio net ann (headline): 5.0000%" in text
    assert f"{_RULE}: gate_pass=False, sharpe_oos=0.250" in text
    assert "pooled_oos_round_trips=12" in text
    assert "gross (no cost)" in text
    assert "frozen config (5 bp/unit + 2%/yr capital)" in text
    assert "data/ unchanged: True" in text


def test_render_experiment_on_synthetic_payload():
    text = mod.render_experiment(_payload())
    assert text.startswith("# Experiment: cryptofunding_001_evaluation (Cycle 945)")
    assert "Cycle 944" in text and "0.02 bp/unit" in text
    assert "- Overall: PASS" in text
    assert f"{_RULE}: gate_pass=False, sharpe_oos=0.250" in text
    assert "- Cache-only: true" in text


def test_run_checks_all_pass_on_consistent_payload():
    checks = mod.run_checks(_payload())
    assert [c["name"] for c in checks] == [
        "frozen_config_loaded",
        "cache_only",
        "config_unchanged",
        "evaluation_completed",
        "carry_identity_ok",
        "frozen_cost_model_applied",
        "headline_below_gross",
        "gate_fails_for_every_rule",
    ]
    assert all(c["pass"] for c in checks)


def test_run_checks_flags_net_above_gross_and_passing_gate():
    payload = _payload()
    payload["portfolio_net_ann"] = 0.09  # above gross: the Cycle-944 defect
    payload["per_symbol_gate_results"][_RULE]["promotion_gate_pass"] = True
    failed = {c["name"] for c in mod.run_checks(payload) if not c["pass"]}
    assert failed == {"headline_below_gross", "gate_fails_for_every_rule"}


def test_portfolio_and_gross_metrics_closed_form_on_synthetic_series():
    idx = pd.date_range("2025-01-01", periods=20, freq="D", tz="UTC")
    values = np.array([0.002, 0.0] * 10)
    series = pd.Series(values, index=idx)
    book = SimpleNamespace(gross=series)
    metrics = mod.portfolio_metrics(book, series)
    expected_ann = (1.002**10) ** (365 / 20) - 1.0
    assert metrics["full_ann"] == pytest.approx(expected_ann, rel=1e-9)
    assert metrics["oos_ann"] == pytest.approx(expected_ann, rel=1e-9)
    assert np.isfinite(metrics["oos_sharpe"]) and metrics["oos_sharpe"] > 0
    assert mod.gross_metrics(book) == metrics


def test_per_symbol_oos_sharpe_delegates_with_model_passthrough(monkeypatch):
    idx = pd.date_range("2025-01-01", periods=20, freq="D", tz="UTC")
    series = pd.Series(np.array([0.002, 0.0] * 10), index=idx)
    captured = {}

    def fake_net_series_model(book, model):
        captured["model"] = model
        return series

    monkeypatch.setattr(mod.ev, "net_series_model", fake_net_series_model)
    sentinel_model = object()
    result = mod.per_symbol_oos_sharpe(SimpleNamespace(), sentinel_model)
    oos = mod.ev.sample_index(series.index, "test_oos")
    expected = float(
        mod.ev.sharpe_ratio(
            series.loc[oos], periods_per_year=mod.ev.PERIODS_PER_YEAR
        )
    )
    assert captured["model"] is sentinel_model
    assert result == pytest.approx(expected, rel=1e-9)


def test_main_no_report_synthetic_payload_exits_zero(tmp_path, monkeypatch, capsys):
    out_report = tmp_path / "report.md"
    out_exp = tmp_path / "exp.md"
    monkeypatch.setattr(mod, "OUT_REPORT", out_report)
    monkeypatch.setattr(mod, "OUT_EXP", out_exp)
    monkeypatch.setattr(mod, "build_payload", _payload)
    assert mod.main(["--no-report"]) == 0
    assert "OVERALL: PASS" in capsys.readouterr().out
    assert not out_report.exists() and not out_exp.exists()


def test_main_writes_reports_to_tmp_paths(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mod, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(mod, "EXPERIMENTS_DIR", tmp_path / "experiments")
    monkeypatch.setattr(mod, "OUT_REPORT", tmp_path / "reports" / "r.md")
    monkeypatch.setattr(mod, "OUT_EXP", tmp_path / "experiments" / "e.md")
    monkeypatch.setattr(mod, "build_payload", _payload)
    assert mod.main([]) == 0
    assert "Cycle 945" in (tmp_path / "reports" / "r.md").read_text()
    assert "cryptofunding_001_evaluation (Cycle 945)" in (
        tmp_path / "experiments" / "e.md"
    ).read_text()
    assert "OVERALL: PASS" in capsys.readouterr().out


def test_main_fails_closed_on_evaluation_error(monkeypatch, capsys):
    def boom():
        raise mod.EvaluationError("synthetic drift")

    monkeypatch.setattr(mod, "build_payload", boom)
    assert mod.main(["--no-report"]) == 2
    assert "ERROR: synthetic drift" in capsys.readouterr().out
