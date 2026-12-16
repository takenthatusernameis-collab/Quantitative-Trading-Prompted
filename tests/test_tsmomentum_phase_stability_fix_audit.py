"""Tests for tsmomentum_phase_stability_fix_audit."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TOOL = "research/tsmomentum_phase_stability_fix_audit.py"
REPORT = REPO / "research" / "reports" / "tsmomentum_phase_stability_fix_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "tsmomentum_phase_stability_fix_001.md"


def _run_tool(*extra):
    return subprocess.run([sys.executable, TOOL, *extra], cwd=REPO, check=False, capture_output=True, text=True)


def test_tool_runs_and_passes():
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout


def test_artifacts_exist():
    assert REPORT.exists()
    assert EXPERIMENT.exists()


# --- Synthetic unit coverage (added pre-gate; slow subprocess test above
# --- deselected, not rerun). No canonical cache/state/data/raw/network.

import pandas as pd
import pytest

import research.tsmomentum_phase_stability_fix_audit as mod


def _gates(g1=0.95):
    return [
        {"gate": "WF mean", "threshold": 0.9, "observed": float(g1), "margin": float(g1) - 0.9, "status": "PASS" if g1 >= 0.9 else "FAIL"},
        {"gate": "Pos rate", "threshold": 0.5, "observed": 0.6, "margin": 0.1, "status": "PASS"},
        {"gate": "Trades", "threshold": 100, "observed": 150, "margin": 50.0, "status": "PASS"},
    ]


def _phase(mean, g1):
    return {
        "n_folds": 2, "mean_test_sharpe": mean, "median_test_sharpe": mean,
        "pct_positive_sharpe": 0.5, "pooled_oos_trades": 150,
        "gate_table": _gates(g1), "decision": {"label": "Credible Candidate"},
        "independence": {"mean_consecutive_overlap_days": 0.0, "max_disjoint_test_windows": 2},
    }


def _payload(overall="PASS", tweaks=None, stable=False):
    influence = [
        {"fold": 1, "test_sharpe": 1.2, "test_trades": 5, "loo_mean": 0.8, "shift": -0.1473, "abs_shift": 0.1473, "is_thin": True},
        {"fold": 2, "test_sharpe": 0.7, "test_trades": 50, "loo_mean": 1.2, "shift": 0.2527, "abs_shift": 0.2527, "is_thin": False},
    ]
    return {
        "overall": overall,
        "published_record_path": "research/experiments/x.md",
        "published_anchor_value": 0.9473,
        "published_mean_recomputed": 0.9473,
        "checks": [{"name": "c1", "pass": True, "observed": "o", "expected": "e"}],
        "read_only": {"data_unchanged": True, "config_unchanged": True, "committed_artifacts_unchanged": True},
        "point_in_time": "synthetic PIT",
        "commission_bps": 5.0, "slippage_bps": 2.0, "rf_annual": 0.02,
        "tweaks_tested": tweaks or [],
        "stability": {"published_pass_stable": stable,
                      "gate1_outcome_changes_between_phases": True,
                      "gate1_outcome_changes_when_thin_trade_folds_excluded": False},
        "published_design": {
            "summary": {"n_folds": 4, "mean_test_sharpe": 0.9473, "median_test_sharpe": 0.9,
                        "pct_positive_sharpe": 0.75, "total_test_trades": 300},
            "gates": _gates(), "decision": {"label": "Credible Candidate"},
            "independence": {"mean_consecutive_overlap_days": 100.0, "max_disjoint_test_windows": 2},
        },
        "phase_decomposition": {
            "phase_a_fold_numbers": [1, 3], "phase_b_fold_numbers": [2, 4],
            "phase_a": _phase(1.2, 1.2), "phase_b": _phase(0.6946, 0.6946),
            "phases_are_pairwise_disjoint": True, "union_covers_published_folds": True,
            "phase_means_average_to_published_mean": True,
            "published_mean_position": "published 0.947300 = (1.200000 + 0.694600) / 2",
            "gate1_phase_a": "PASS", "gate1_phase_b": "FAIL",
            "gate1_outcome_changes_between_phases": True,
        },
        "fold_influence": {
            "published_mean": 0.9473, "published_median": 0.9, "trimmed_mean_drop_min_max": 0.95,
            "most_influential_fold": influence[1], "influence": influence,
            "thin_trade_folds": [1], "loo_mean_thin_trade_folds": {"1": 0.8},
            "both_thin_trade_folds_excluded_mean": 0.7,
            "gate1_when_thin_trade_folds_excluded": "FAIL",
            "gate1_outcome_changes_when_thin_trade_folds_excluded": True,
        },
    }


def test_frozen_constants_and_paths():
    assert mod.CYCLE == "913"
    assert mod.THIN_TRADE_MAX == 10
    assert mod.CANDIDATE_ID == "tsmomentum_spytrend_001"
    assert (mod.GATE_WF_MEAN_MIN, mod.GATE_POSITIVE_FOLD_RATE_MIN, mod.GATE_POOLED_TRADES_MIN) == (0.9, 0.5, 100)
    assert mod.PUBLISHED_WF_MEAN == pytest.approx(0.9473)
    assert (mod.LOOKBACK, mod.SKIP, mod.SPY_SMA_WINDOW) == (226, 21, 200)
    assert mod.OUT_REPORT.name == "tsmomentum_phase_stability_fix_001.md"
    assert mod.OUT_REPORT.parent.name == "reports"
    assert mod.OUT_EXP.parent.name == "experiments"


@pytest.mark.parametrize("value,expected", [(None, "N/A"), (float("nan"), "N/A"), (1.23456789, "1.234568"), (0.0, "0.000000")])
def test_fmt(value, expected):
    assert mod._fmt(value) == expected


def test_fmt_digits():
    assert mod._fmt(1.23456, 4) == "1.2346"


def test_fold_table_empty_and_row():
    assert len(mod._fold_table([])) == 2
    row = {"fold": 3, "train_start": "2010", "train_end": "2020", "test_start": "2020", "test_end": "2021",
           "train_sharpe": 1.0, "test_sharpe": 0.5, "test_ann_return": 0.1, "test_max_dd": -0.05, "test_trades": 7}
    out = mod._fold_table([row])
    assert "1.0000" in out[2] and "0.5000" in out[2] and out[2].startswith("| 3 |")


def test_gate_lines_empty_and_formatting():
    assert mod._gate_lines([]) == ["- Gate table not formed (insufficient folds)."]
    out = mod._gate_lines(_gates())
    assert "PASS" in out[0] and "0.950000" in out[0]
    assert "150" in out[2]  # int observed passed through unformatted


def test_build_candidate_path_with_spy_sma_exposure(monkeypatch):
    idx = pd.date_range("2020-01-01", periods=6, freq="D")
    close = pd.DataFrame({"SPY": [100.0, 100.0, 100.0, 50.0, 50.0, 50.0], "AAA": [10.0] * 6}, index=idx)
    weights = pd.DataFrame({"AAA": [0.0, 0.0, 1.0, 1.0, 1.0, 1.0]}, index=idx)
    captured = {}

    def fake_apply(daily_ret, w, exposure_factor=None):
        captured["exposure"] = exposure_factor.copy()
        captured["weights_arg"] = w
        net = pd.Series([0.01] * 6, index=idx)
        return w, net, None

    monkeypatch.setattr(mod, "build_weights", lambda c, lookback, skip, top_fraction: weights)
    monkeypatch.setattr(mod, "_apply_overlay", fake_apply)
    net, _combined = mod.build_candidate_path_with_spy_sma(close, 3)
    assert net.tolist() == [0.01] * 6
    # NaN-SMA warmup -> 0; SPY==SMA -> 1; SPY<SMA -> 0; SPY==SMA -> 1
    assert captured["exposure"].tolist() == [0.0, 0.0, 1.0, 0.0, 0.0, 1.0]


def test_build_candidate_path_with_spy_sma_empty_fails(monkeypatch):
    idx = pd.date_range("2020-01-01", periods=2, freq="D")
    close = pd.DataFrame({"SPY": [100.0, 100.0]}, index=idx)
    monkeypatch.setattr(mod, "build_weights", lambda c, lookback, skip, top_fraction: pd.DataFrame(index=idx))
    monkeypatch.setattr(mod, "_apply_overlay", lambda r, w, exposure_factor=None: (w, pd.Series(dtype=float), None))
    with pytest.raises(mod.AuditError):
        mod.build_candidate_path_with_spy_sma(close, 3)


def test_render_report_branches():
    txt = mod.render_report(_payload())
    assert "Cycle 913" in txt and "NOT STABLE" in txt
    assert "outcome changes between phases: **YES**" in txt
    assert "thin-trade" in txt and "most influential fold" in txt
    assert "- No tweaks tested." in txt
    assert mod.render_report(_payload(stable=True)).count("STABLE") >= 1
    assert "**STABLE**" in mod.render_report(_payload(stable=True))


def test_render_report_tweak_pass_and_fail():
    tweak = {"name": "spy_sma_175", "description": "Change SPY SMA window from 200 to 175",
             "phase_a_mean": 1.0, "phase_b_mean": 1.0, "phase_a_gate1": "PASS",
             "phase_b_gate1": "PASS", "phase_a_trades": 150, "phase_b_trades": 150,
             "phase_stable_pass": True}
    txt = mod.render_report(_payload(tweaks=[tweak]))
    assert "PHASE-STABLE PASS" in txt and "Minimal fix achieving phase-stable gate-1" in txt
    tweak2 = dict(tweak, phase_stable_pass=False)
    txt2 = mod.render_report(_payload(tweaks=[tweak2]))
    assert "No smallest reversible tweak achieved" in txt2


def test_render_experiment_branches():
    txt = mod.render_experiment(_payload())
    assert "Cycle 913" in txt and "NOT STABLE" in txt
    assert "- No tweaks tested." in txt
    assert "tsmomentum_spytrend_001" in txt
    tweak = {"name": "spy_sma_175", "description": "Change SPY SMA window from 200 to 175",
             "phase_a_mean": 1.0, "phase_b_mean": 1.0, "phase_a_gate1": "PASS",
             "phase_b_gate1": "PASS", "phase_a_trades": 150, "phase_b_trades": 150,
             "phase_stable_pass": True}
    txt2 = mod.render_experiment(_payload(tweaks=[tweak]))
    assert "PHASE-STABLE PASS" in txt2 and "No promotion performed" in txt2


def test_main_writes_tmp_and_exit_codes(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mod, "run_audit", lambda experiments_dir=None, raw_dir=None: _payload())
    rep, exp = tmp_path / "r.md", tmp_path / "e.md"
    rc = mod.main(["--report-out", str(rep), "--experiment-out", str(exp)])
    assert rc == 0
    assert "OVERALL: PASS" in capsys.readouterr().out
    assert "Cycle 913" in rep.read_text() and "tsmomentum_spytrend_001" in exp.read_text()
    monkeypatch.setattr(mod, "run_audit", lambda experiments_dir=None, raw_dir=None: _payload(overall="FAIL"))
    assert mod.main(["--report-out", str(rep), "--experiment-out", str(exp)]) == 1


def test_main_audit_error_exit_2(monkeypatch, tmp_path, capsys):
    def boom(experiments_dir=None, raw_dir=None):
        raise mod.AuditError("synthetic failure")

    monkeypatch.setattr(mod, "run_audit", boom)
    rc = mod.main(["--report-out", str(tmp_path / "r.md"), "--experiment-out", str(tmp_path / "e.md")])
    assert rc == 2
    assert "synthetic failure" in capsys.readouterr().err


def test_fmt_negative_and_integer():
    assert mod._fmt(-1.234567) == "-1.234567"
    assert mod._fmt(42) == "42.000000"
    assert mod._fmt(-0.0) == "-0.000000"
    assert mod._fmt(-3.14, 2) == "-3.14"


def test_fold_table_multiple_rows():
    rows = [
        {"fold": 1, "train_start": "2010", "train_end": "2020", "test_start": "2020", "test_end": "2021",
         "train_sharpe": 1.0, "test_sharpe": 0.5, "test_ann_return": 0.1, "test_max_dd": -0.05, "test_trades": 7},
        {"fold": 2, "train_start": "2011", "train_end": "2021", "test_start": "2021", "test_end": "2022",
         "train_sharpe": 1.5, "test_sharpe": 0.8, "test_ann_return": 0.2, "test_max_dd": -0.03, "test_trades": 12},
    ]
    out = mod._fold_table(rows)
    assert len(out) == 4  # header + separator + 2 rows
    assert "| 1 |" in out[2] and "0.5000" in out[2] and "1.0000" in out[2]
    assert "| 2 |" in out[3] and "0.8000" in out[3] and "1.5000" in out[3]


def test_gate_lines_fail_status_and_int_observed():
    gates = [
        {"gate": "WF mean", "threshold": 0.9, "observed": 0.8, "margin": -0.1, "status": "FAIL"},
        {"gate": "Trades", "threshold": 100, "observed": 50, "margin": -50, "status": "FAIL"},
    ]
    out = mod._gate_lines(gates)
    assert len(out) == 2
    assert "FAIL" in out[0] and "FAIL" in out[1]
    assert "-0.100000" in out[0]
    assert "50" in out[1]  # int observed passed through unformatted


def test_render_report_read_only_no():
    payload = dict(_payload())
    payload["read_only"] = {
        "data_unchanged": False,
        "config_unchanged": True,
        "committed_artifacts_unchanged": True,
    }
    txt = mod.render_report(payload)
    assert "Cycle 913" in txt
    assert "**NO**" in txt
