"""Tests for the SMA-175 phase stability audit (Cycle 916)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import numpy as np
import pandas as pd
import pytest

import research.tsmomentum_sma175_phase_stability_audit as audit
from research.tsmomentum_sma175_phase_stability_audit import (
    GATE_WF_MEAN_MIN,
    OUT_EXP,
    OUT_REPORT,
    run_audit,
)

TOOL = "research/tsmomentum_sma175_phase_stability_audit.py"


def _run_tool(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, TOOL, *extra],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def payload() -> dict:
    return run_audit()


def test_tool_runs_and_passes():
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout


def test_artifacts_exist():
    assert OUT_REPORT.exists()
    assert OUT_EXP.exists()


def test_read_only_guarantees(payload):
    ro = payload["read_only"]
    assert ro["data_unchanged"] is True
    assert ro["config_unchanged"] is True
    assert ro["committed_artifacts_unchanged"] is True


def test_phase_decomposition_is_exact(payload):
    phases = payload["phase_decomposition"]
    assert phases["phases_are_pairwise_disjoint"] is True
    assert phases["union_covers_published_folds"] is True
    assert len(phases["phase_a_fold_numbers"]) == 24
    assert len(phases["phase_b_fold_numbers"]) == 24
    assert set(phases["phase_a_fold_numbers"]) | set(phases["phase_b_fold_numbers"]) == set(range(1, 49))
    assert set(phases["phase_a_fold_numbers"]) & set(phases["phase_b_fold_numbers"]) == set()
    mean_a = phases["phase_a"]["mean_test_sharpe"]
    mean_b = phases["phase_b"]["mean_test_sharpe"]
    assert abs((mean_a + mean_b) / 2.0 - payload["published_mean_recomputed"]) <= 1e-9
    assert phases["phase_means_average_to_published_mean"] is True


def test_fold_influence_consistent(payload):
    infl = payload["fold_influence"]
    influence = infl["influence"]
    assert len(influence) == 48
    # recompute loo for most influential
    sharpes = [float(item["test_sharpe"]) for item in influence]
    folds = [int(item["fold"]) for item in influence]
    most = infl["most_influential_fold"]
    idx = folds.index(most["fold"])
    loo = sum(sharpes[:idx] + sharpes[idx + 1:]) / (len(sharpes) - 1)
    assert abs(loo - most["loo_mean"]) <= 1e-12


def test_stability_verdict(payload):
    stab = payload["stability"]
    # Both conditions for "pass_stable"
    assert stab["gate1_outcome_changes_between_phases"] is False
    assert stab["gate1_outcome_changes_when_thin_trade_folds_excluded"] is False
    assert stab["published_pass_stable"] is True


def test_sma175_higher_mean(payload):
    assert payload["published_mean_recomputed"] > 1.5  # higher than incumbent 0.9473
    assert payload["sma_window"] == 175


def test_frozen_constants_and_paths():
    assert audit.CYCLE == "916"
    assert audit.CANDIDATE_ID == "tsmomentum_spytrend_001"
    assert audit.SMA_WINDOW == 175
    assert audit.THIN_TRADE_MAX == 10
    assert GATE_WF_MEAN_MIN == 0.9
    assert audit.GATE_WF_MEAN_MIN == GATE_WF_MEAN_MIN
    assert OUT_REPORT == audit.REPORTS_DIR / "tsmomentum_sma175_phase_stability_001.md"
    assert OUT_EXP == audit.EXPERIMENTS_DIR / "tsmomentum_sma175_phase_stability_001.md"
    assert OUT_REPORT.parent == audit.REPO_ROOT / "research" / "reports"
    assert OUT_EXP.parent == audit.REPO_ROOT / "research" / "experiments"
    assert audit.REPO_ROOT == REPO


def test_fmt_contract():
    assert audit._fmt(None) == "N/A"
    assert audit._fmt(float("nan")) == "N/A"
    assert audit._fmt(np.nan) == "N/A"
    assert audit._fmt(1.23456789) == "1.234568"
    assert audit._fmt(1.23456789, 4) == "1.2346"
    assert audit._fmt(-0.5, 4) == "-0.5000"
    assert audit._fmt(2, 2) == "2.00"
    assert audit._fmt(0.0) == "0.000000"


def _capture_overlay(monkeypatch, sma_window, net_ret):
    captured = {}

    def fake_build_weights(close_in, lookback, skip, top_fraction):
        captured["bw_kwargs"] = {"lookback": lookback, "skip": skip, "top_fraction": top_fraction}
        captured["bw_close"] = close_in
        idx = close_in.index.union(pd.DatetimeIndex(["2030-01-01"]))
        return pd.DataFrame(1.0, index=idx, columns=["AAA"])

    def fake_apply_overlay(daily_ret, weights_a, exposure_factor):
        captured["daily_ret"] = daily_ret
        captured["weights_a"] = weights_a
        captured["exposure"] = exposure_factor
        return weights_a.iloc[:, 0], net_ret, None

    monkeypatch.setattr(audit, "SMA_WINDOW", sma_window)
    monkeypatch.setattr(audit, "build_weights", fake_build_weights)
    monkeypatch.setattr(audit, "_apply_overlay", fake_apply_overlay)
    return captured


def test_build_path_exposure_with_small_sma(monkeypatch):
    idx = pd.bdate_range("2020-01-01", periods=7)
    close = pd.DataFrame(
        {"SPY": [10.0, 11.0, 12.0, 9.0, 9.0, 9.0, 20.0], "AAA": [100.0] * 7}, index=idx
    )
    net_ret = pd.Series(0.01, index=idx)
    captured = _capture_overlay(monkeypatch, 3, net_ret)
    out_net, out_weights = audit.build_candidate_path_sma175(close)
    assert out_net is net_ret
    assert captured["bw_kwargs"] == {
        "lookback": audit.LOOKBACK,
        "skip": audit.SKIP,
        "top_fraction": audit.TOP_FRACTION,
    }
    # Extra 2030 weights date is trimmed by the close/weights intersection.
    assert len(captured["exposure"]) == 7
    # Warmup NaNs -> 0; spy==sma at idx5 is committed (not "< sma").
    assert captured["exposure"].tolist() == [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0]
    assert captured["daily_ret"].index.equals(idx)
    assert out_weights.index.equals(idx)


def test_build_path_spy_nan_zeroes_exposure(monkeypatch):
    idx = pd.bdate_range("2020-01-01", periods=5)
    close = pd.DataFrame(
        {"SPY": [10.0, 11.0, np.nan, 13.0, 14.0], "AAA": [100.0] * 5}, index=idx
    )
    captured = _capture_overlay(monkeypatch, 2, pd.Series(0.0, index=idx))
    audit.build_candidate_path_sma175(close)
    # idx3 rolling mean is NaN (window contains the NaN) -> 0 as well.
    assert captured["exposure"].tolist() == [0.0, 1.0, 0.0, 0.0, 1.0]


def test_build_path_empty_net_ret_fails(monkeypatch):
    idx = pd.bdate_range("2020-01-01", periods=3)
    close = pd.DataFrame({"SPY": [10.0, 11.0, 12.0], "AAA": [100.0] * 3}, index=idx)

    def boom(msg):
        raise RuntimeError(msg)

    _capture_overlay(monkeypatch, 3, pd.Series(dtype=float))
    monkeypatch.setattr(audit, "fail", boom)
    with pytest.raises(RuntimeError, match="candidate path is empty"):
        audit.build_candidate_path_sma175(close)


def test_fold_table_formatting():
    rows = [
        {
            "fold": 1,
            "train_start": "2010-01-01",
            "train_end": "2014-12-31",
            "test_start": "2015-01-01",
            "test_end": "2015-03-31",
            "train_sharpe": 1.23456,
            "test_sharpe": float("nan"),
            "test_ann_return": -0.5,
            "test_max_dd": -0.123456,
            "test_trades": 42,
        }
    ]
    lines = audit._fold_table(rows)
    assert lines[0].startswith("| Fold |")
    assert lines[1] == "|---|---|---|---|---|---|---|---|---|---|"
    assert lines[2] == (
        "| 1 | 2010-01-01 | 2014-12-31 | 2015-01-01 | 2015-03-31 "
        "| 1.2346 | N/A | -0.5000 | -0.1235 | 42 |"
    )
    assert audit._fold_table([]) == lines[:2]


def test_gate_lines_empty_and_formatting():
    assert audit._gate_lines([]) == ["- Gate table not formed (insufficient folds)."]
    gates = [
        {"gate": "WF mean", "threshold": 0.9, "observed": 1.5398, "margin": 0.6398, "status": "PASS"},
        {"gate": "Pooled trades", "threshold": 100, "observed": 1234, "margin": 1134.0, "status": "PASS"},
        {"gate": "Odd", "threshold": "x", "observed": float("nan"), "margin": -1.5, "status": "FAIL"},
    ]
    lines = audit._gate_lines(gates)
    assert lines[0] == "- WF mean: threshold 0.9, observed 1.539800, margin 0.639800, status PASS"
    # Non-float observed passes through str() untouched.
    assert lines[1] == "- Pooled trades: threshold 100, observed 1234, margin 1134.000000, status PASS"
    assert lines[2] == "- Odd: threshold x, observed N/A, margin -1.500000, status FAIL"


def _minimal_payload(*, overall="PASS", pass_stable=True, change_phase=False, change_thin=False, thin=None, loo_thin=None):
    thin = [] if thin is None else thin
    loo_thin = {} if loo_thin is None else loo_thin
    gate = [{"gate": "WF mean", "threshold": 0.9, "observed": 1.5, "margin": 0.6, "status": "PASS"}]
    folds = [
        {
            "fold": 1, "train_start": "a", "train_end": "b", "test_start": "c", "test_end": "d",
            "train_sharpe": 1.0, "test_sharpe": 2.0, "test_ann_return": 0.3,
            "test_max_dd": -0.1, "test_trades": 5,
        },
        {
            "fold": 2, "train_start": "a", "train_end": "b", "test_start": "c", "test_end": "d",
            "train_sharpe": 1.0, "test_sharpe": 1.0, "test_ann_return": 0.2,
            "test_max_dd": -0.05, "test_trades": 50,
        },
    ]
    infl_rows = [
        {"fold": 1, "test_sharpe": 2.0, "test_trades": 5, "loo_mean": 1.0, "shift": -0.5, "abs_shift": 0.5, "is_thin": True},
        {"fold": 2, "test_sharpe": 1.0, "test_trades": 50, "loo_mean": 2.0, "shift": 0.5, "abs_shift": 0.5, "is_thin": False},
    ]
    return {
        "cycle": "916",
        "candidate": "tsmomentum_spytrend_001",
        "sma_window": 175,
        "overall": overall,
        "published_mean_recomputed": 1.5,
        "checks": [{"name": "c1", "pass": True, "observed": "o", "expected": "e"}],
        "phase_decomposition": {
            "phase_a_fold_numbers": [1],
            "phase_b_fold_numbers": [2],
            "phase_a": {
                "n_folds": 1, "mean_test_sharpe": 2.0, "median_test_sharpe": 2.0,
                "pct_positive_sharpe": 100.0, "pooled_oos_trades": 5,
                "gate_table": gate, "decision": "PASS", "independence": {},
            },
            "phase_b": {
                "n_folds": 1, "mean_test_sharpe": 1.0, "median_test_sharpe": 1.0,
                "pct_positive_sharpe": 100.0, "pooled_oos_trades": 50,
                "gate_table": [], "decision": "PASS", "independence": {},
            },
            "phases_are_pairwise_disjoint": True,
            "union_covers_published_folds": True,
            "phase_means_average_to_published_mean": pass_stable,
            "gate1_phase_a": "PASS",
            "gate1_phase_b": "PASS",
            "gate1_outcome_changes_between_phases": change_phase,
        },
        "fold_influence": {
            "published_mean": 1.5,
            "published_median": 1.5,
            "trimmed_mean_drop_min_max": 1.5,
            "most_influential_fold": infl_rows[0],
            "influence": infl_rows,
            "thin_trade_folds": thin,
            "loo_mean_thin_trade_folds": loo_thin,
            "both_thin_trade_folds_excluded_mean": 1.0 if thin else 1.5,
            "gate1_when_thin_trade_folds_excluded": "PASS",
            "gate1_outcome_changes_when_thin_trade_folds_excluded": change_thin,
        },
        "published_design": {"folds": folds},
        "stability": {
            "gate1_outcome_changes_between_phases": change_phase,
            "gate1_outcome_changes_when_thin_trade_folds_excluded": change_thin,
            "published_pass_stable": pass_stable,
        },
    }


def test_render_report_pass_branches():
    payload = _minimal_payload(pass_stable=True, thin=[10, 3], loo_thin={"10": 1.1, "3": 1.2})
    text = audit.render_report(payload)
    assert "# TSMomentum SMA-175 Walk-Forward Mean Stability Audit (tsmomentum_sma175_phase_stability_001, Cycle 916)" in text
    assert "WF mean OOS Sharpe (recomputed, SMA-175): 1.500000" in text
    assert "outcome changes between phases: **NO**" in text
    # Numeric (not lexicographic) sort of thin-fold LOO keys: 3 before 10.
    assert "fold 3 1.200000, fold 10 1.100000" in text
    assert "Phase means average to published mean: **YES** (1.500000 = (2.000000 + 1.000000) / 2)" in text
    assert "Overall stability verdict (phase stability AND thin-trade robustness): **PASS**" in text
    assert "- [PASS] c1: observed=o; expected=e" in text
    assert "- WF mean: threshold 0.9, observed 1.500000, margin 0.600000, status PASS" in text
    assert "Gate table not formed (insufficient folds)." in text
    assert "| 1 | 2.000000 | 5 | 1.000000 | -0.500000 | Y |" in text
    assert "| 2 | 1.000000 | 50 | 2.000000 | +0.500000 | N |" in text
    assert text.rstrip().endswith("**OVERALL:** PASS")


def test_render_report_fail_branches():
    payload = _minimal_payload(
        overall="FAIL", pass_stable=False, change_phase=True, change_thin=True
    )
    text = audit.render_report(payload)
    assert "outcome changes between phases: **YES**" in text
    assert "Thin-trade folds (<= 10 trades): [] (leave-one-out means: )" in text
    assert "outcome changes when excluded: **YES**" in text
    assert "Phase means average to published mean: **NO**" in text
    assert "Overall stability verdict (phase stability AND thin-trade robustness): **FAIL**" in text
    assert text.rstrip().endswith("**OVERALL:** FAIL")


def test_write_outputs_to_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "OUT_REPORT", tmp_path / "rep.md")
    monkeypatch.setattr(audit, "OUT_EXP", tmp_path / "exp.md")
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    audit.write_outputs(_minimal_payload(pass_stable=True))
    report = (tmp_path / "rep.md").read_text()
    exp = (tmp_path / "exp.md").read_text()
    assert "**OVERALL:** PASS" in report
    assert "- Report: rep.md" in exp
    assert "- Overall: PASS" in exp
    assert "- Phase-stable gate-1: YES" in exp
    assert "- Thin-trade robust: YES" in exp
    audit.write_outputs(_minimal_payload(overall="FAIL", pass_stable=False, change_phase=True, change_thin=True))
    exp2 = (tmp_path / "exp.md").read_text()
    assert "- Overall: FAIL" in exp2
    assert "- Phase-stable gate-1: NO" in exp2
    assert "- Thin-trade robust: NO" in exp2


def test_main_dry_run_skips_write(monkeypatch, capsys):
    payload = _minimal_payload(pass_stable=True, change_thin=True)
    calls = []
    monkeypatch.setattr(audit, "run_audit", lambda: payload)
    monkeypatch.setattr(audit, "write_outputs", lambda p: calls.append(p))
    monkeypatch.setattr(sys, "argv", ["prog", "--dry-run"])
    assert audit.main() == 0
    assert calls == []
    out = capsys.readouterr().out
    assert "OVERALL: PASS" in out
    assert "WF mean Sharpe (SMA-175): 1.500000" in out
    assert "Phase stable (gate-1 unchanged across phases): True" in out
    assert "Thin-trade robust (gate-1 unchanged when excluding thin folds): False" in out


def test_main_writes_when_not_dry_run(monkeypatch):
    payload = _minimal_payload()
    calls = []
    monkeypatch.setattr(audit, "run_audit", lambda: payload)
    monkeypatch.setattr(audit, "write_outputs", lambda p: calls.append(p))
    monkeypatch.setattr(sys, "argv", ["prog"])
    assert audit.main() == 0
    assert calls == [payload]


def test_main_audit_error_returns_1(monkeypatch, capsys):
    def boom():
        raise audit.AuditError("cache missing")

    calls = []
    monkeypatch.setattr(audit, "run_audit", boom)
    monkeypatch.setattr(audit, "write_outputs", lambda p: calls.append(p))
    monkeypatch.setattr(sys, "argv", ["prog"])
    assert audit.main() == 1
    assert calls == []
    assert "ERROR: cache missing" in capsys.readouterr().err


def test_payload_extra_pins(payload):
    assert payload["cycle"] == "916"
    assert payload["candidate"] == "tsmomentum_spytrend_001"
    assert payload["overall"] == "PASS"
    assert payload["commission_bps"] == 1.0
    assert payload["slippage_bps"] == 2.0
    assert payload["rf_annual"] == pytest.approx(0.02)
    assert "lag_regime_exposure" in payload["point_in_time"]
    assert "committed parquet cache" in payload["data_source"]
    check_names = [c["name"] for c in payload["checks"]]
    assert check_names == [
        "cache_only_path_built",
        "independence_evaluated_published_design",
        "reproduces_published_fold_count",
        "phase_a_test_windows_pairwise_disjoint",
        "phase_b_test_windows_pairwise_disjoint",
        "phase_union_covers_published_fold_set",
        "phase_means_average_to_published_mean",
        "data_unchanged",
        "config_unchanged",
        "committed_artifacts_unchanged",
    ]
    assert all(c["pass"] for c in payload["checks"])
    infl = payload["fold_influence"]
    recomputed_thin = [i["fold"] for i in infl["influence"] if i["test_trades"] <= audit.THIN_TRADE_MAX]
    assert infl["thin_trade_folds"] == recomputed_thin
    kept = [i["test_sharpe"] for i in infl["influence"] if i["test_trades"] > audit.THIN_TRADE_MAX]
    assert infl["both_thin_trade_folds_excluded_mean"] == pytest.approx(sum(kept) / len(kept))
    # after excluding the single thin fold (12) the mean still clears gate-1
    assert infl["both_thin_trade_folds_excluded_mean"] >= GATE_WF_MEAN_MIN
    assert infl["most_influential_fold"]["abs_shift"] == max(i["abs_shift"] for i in infl["influence"])
    assert set(infl["loo_mean_thin_trade_folds"]) == {str(f) for f in recomputed_thin}
