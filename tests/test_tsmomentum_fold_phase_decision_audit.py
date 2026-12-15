"""Tests for the ``tsmomentum_spytrend_001`` fold-phase decision audit (Cycle 912).

The audit consumes Cycle 911 sensitivity outputs and produces a decision record
showing the incumbent is not phase-stable (phase B fails gate-1) and should be
downgraded to exploratory.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import pytest

from research import tsmomentum_fold_phase_decision_audit as mod
from research.tsmomentum_fold_phase_decision_audit import (
    GATE_WF_MEAN_MIN,
    PUBLISHED_WF_MEAN,
    AuditError,
    render_experiment,
    render_report,
    run_audit,
)

TOOL = "research/tsmomentum_fold_phase_decision_audit.py"
REPORT = REPO / "research" / "reports" / "tsmomentum_fold_phase_decision_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "tsmomentum_fold_phase_decision_001.md"
PUBLISHED_RECORD = REPO / "research" / "experiments" / "tsmomentum_regime_filter_wf_001.md"
ROBUSTNESS_REPORT = REPO / "research" / "reports" / "tsmomentum_walkforward_mean_robustness_001.md"


def _run_tool(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, TOOL, *extra],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _committed_artifact_hashes() -> dict[str, str]:
    res = subprocess.run(
        ["git", "ls-files", "src", "config", "research/experiments", "research/reports"],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )
    out: dict[str, str] = {}
    for rel in res.stdout.splitlines():
        rel = rel.strip()
        if not rel:
            continue
        path = REPO / rel
        if path.is_file():
            out[rel] = _sha256(path)
    return out


@pytest.fixture(scope="module")
def payload() -> dict:
    return run_audit()


def test_tool_runs_and_passes():
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout


def test_artifacts_exist():
    assert REPORT.exists()
    assert EXPERIMENT.exists()


def test_consumes_cycle911_evidence(payload):
    assert payload["cycle911_robustness"]["overall"] == "PASS"
    assert ROBUSTNESS_REPORT.exists()


def test_phase_b_fails_gate1(payload):
    phases = payload["phase_decomposition"]
    assert phases["phase_b"]["mean_test_sharpe"] < GATE_WF_MEAN_MIN
    assert phases["gate1_phase_b"] == "FAIL"
    assert phases["phase_a"]["mean_test_sharpe"] >= GATE_WF_MEAN_MIN
    assert phases["gate1_phase_a"] == "PASS"
    assert phases["gate1_outcome_changes_between_phases"] is True


def test_published_pass_not_stable(payload):
    assert payload["stability"]["published_pass_stable"] is False
    assert payload["stability"]["gate1_outcome_changes_between_phases"] is True


def test_thin_trade_folds_identified(payload):
    infl = payload["fold_influence"]
    assert infl["thin_trade_folds"] == [12, 13]


def test_decision_downgrades_incumbent(payload):
    decision = payload["decision"]
    assert "Exploratory" in decision["label"] or "downgrade" in decision["label"].lower()
    assert "phase" in decision["detail"].lower()


def test_read_only_guarantees(payload):
    assert payload["read_only"]["data_unchanged"] is True
    assert payload["read_only"]["config_unchanged"] is True
    assert payload["read_only"]["committed_artifacts_unchanged"] is True


def test_committed_artifacts_are_byte_identical_before_and_after():
    before = _committed_artifact_hashes()
    published_key = str(PUBLISHED_RECORD.relative_to(REPO))
    assert published_key in before
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    after = _committed_artifact_hashes()
    assert after == before
    assert _sha256(PUBLISHED_RECORD) == before[published_key]


def test_two_consecutive_runs_are_bit_for_bit_deterministic():
    first = _run_tool()
    assert first.returncode == 0, first.stderr
    report_1 = REPORT.read_bytes()
    experiment_1 = EXPERIMENT.read_bytes()
    second = _run_tool()
    assert second.returncode == 0, second.stderr
    assert REPORT.read_bytes() == report_1
    assert EXPERIMENT.read_bytes() == experiment_1
    assert first.stdout == second.stdout


def test_fails_closed_on_missing_experiments_dir(tmp_path):
    result = _run_tool(
        "--experiments-dir",
        str(tmp_path / "does-not-exist"),
        "--report-out",
        str(tmp_path / "report.md"),
        "--experiment-out",
        str(tmp_path / "experiment.md"),
    )
    assert result.returncode != 0
    assert "ERROR" in result.stderr


# ---------------------------------------------------------------------------
# Synthetic unit tests (resolve/robustness/fingerprint seams monkeypatched;
# no canonical state/data/report read or write, no network)
# ---------------------------------------------------------------------------


def _phase(mean, median=0.5, pos=0.75, trades=100, label="Credible Candidate"):
    return {
        "mean_test_sharpe": mean,
        "median_test_sharpe": median,
        "pct_positive_sharpe": pos,
        "pooled_oos_trades": trades,
        "n_folds": 24,
        "decision": {"label": label},
    }


def _robustness(phase_a_mean=None, phase_b_mean=None, gate_a="PASS", gate_b="FAIL"):
    if phase_a_mean is None:
        phase_a_mean = GATE_WF_MEAN_MIN + 0.5
    if phase_b_mean is None:
        phase_b_mean = GATE_WF_MEAN_MIN - 0.4
    return {
        "overall": "PASS",
        "published_mean_recomputed": PUBLISHED_WF_MEAN,
        "point_in_time": "pit-synthetic",
        "data_source": "src-synthetic",
        "phase_decomposition": {
            "phase_a": _phase(phase_a_mean),
            "phase_b": _phase(phase_b_mean),
            "gate1_phase_a": gate_a,
            "gate1_phase_b": gate_b,
            "gate1_outcome_changes_between_phases": gate_a != gate_b,
        },
        "fold_influence": {
            "thin_trade_folds": [12, 13],
            "both_thin_trade_folds_excluded_mean": 1.2345,
            "gate1_when_thin_trade_folds_excluded": "PASS",
            "published_mean": PUBLISHED_WF_MEAN,
            "published_median": 0.8,
            "trimmed_mean_drop_min_max": 0.9,
            "most_influential_fold": {
                "fold": 3,
                "test_sharpe": 2.5,
                "loo_mean": 0.91,
                "shift": -0.04,
            },
        },
        "stability": {
            "gate1_outcome_changes_between_phases": True,
            "gate1_outcome_changes_when_thin_trade_folds_excluded": False,
            "published_pass_stable": False,
        },
    }


def _setup_audit(monkeypatch, robustness, record_path, fingerprints=None, artifacts_seq=None):
    fps = iter(fingerprints) if fingerprints is not None else None
    arts = iter(artifacts_seq) if artifacts_seq is not None else None
    monkeypatch.setattr(mod, "resolve_published_record", lambda experiments_dir: (record_path, {}))
    monkeypatch.setattr(
        mod,
        "run_robustness_audit",
        lambda experiments_dir=None, raw_dir=None: robustness,
    )
    monkeypatch.setattr(
        mod,
        "fingerprint",
        (lambda path: next(fps)) if fps is not None else (lambda path: "same"),
    )
    monkeypatch.setattr(
        mod,
        "tracked_artifact_hashes",
        (lambda: next(arts)) if arts is not None else dict,
    )


def _render_payload(**overrides):
    payload = {
        "cycle": mod.CYCLE,
        "candidate": "tsmomentum_spytrend_001",
        "overall": "PASS",
        "checks": [
            {"name": "a_check", "pass": True, "observed": "", "expected": ""},
            {"name": "b_check", "pass": False, "observed": "obs", "expected": "exp"},
        ],
        "published_record_path": "research/experiments/x.md",
        "published_anchor_value": PUBLISHED_WF_MEAN,
        "published_verdict_original": "Credible Candidate",
        "cycle911_robustness": {
            "overall": "PASS",
            "published_mean_recomputed": PUBLISHED_WF_MEAN,
        },
        "phase_decomposition": _robustness()["phase_decomposition"],
        "fold_influence": _robustness()["fold_influence"],
        "stability": _robustness()["stability"],
        "decision": {"label": "Downgrade to Exploratory (not promotable as-is)", "detail": "synthetic detail"},
        "read_only": {
            "data_unchanged": True,
            "config_unchanged": True,
            "committed_artifacts_unchanged": True,
        },
        "point_in_time": "pit-synthetic",
        "data_source": "src-synthetic",
    }
    payload.update(overrides)
    return payload


def test_fmt_none_nan_and_formatting():
    assert mod._fmt(None) == "N/A"
    assert mod._fmt(float("nan")) == "N/A"
    assert mod._fmt(1.23456789) == "1.234568"
    assert mod._fmt(2, digits=2) == "2.00"
    assert mod._fmt("3.5") == "3.500000"


def test_frozen_constants_and_paths():
    assert mod.CYCLE == "912"
    assert GATE_WF_MEAN_MIN == 0.9
    assert PUBLISHED_WF_MEAN == 0.9473
    assert mod.OUT_REPORT.name == "tsmomentum_fold_phase_decision_001.md"
    assert mod.OUT_EXP.name == "tsmomentum_fold_phase_decision_001.md"
    assert mod.OUT_REPORT.parent.name == "reports"
    assert mod.OUT_EXP.parent.name == "experiments"


def test_run_audit_downgrade_branch_passes_all_checks(monkeypatch, tmp_path):
    record_path = tmp_path / "published_record.md"
    _setup_audit(monkeypatch, _robustness(), record_path)
    payload = mod.run_audit(experiments_dir=tmp_path, raw_dir=tmp_path)
    assert payload["overall"] == "PASS"
    assert payload["cycle"] == "912"
    assert payload["candidate"] == "tsmomentum_spytrend_001"
    assert payload["published_verdict_original"] == "Credible Candidate"
    assert payload["published_anchor_value"] == PUBLISHED_WF_MEAN
    assert payload["published_record_path"] == str(record_path)
    assert payload["decision"]["label"].startswith("Downgrade to Exploratory")
    assert "phase B" in payload["decision"]["detail"]
    assert payload["read_only"] == {
        "data_unchanged": True,
        "config_unchanged": True,
        "committed_artifacts_unchanged": True,
    }
    assert payload["point_in_time"] == "pit-synthetic"
    assert payload["data_source"] == "src-synthetic"
    names = [c["name"] for c in payload["checks"]]
    assert names[0] == "published_record_resolved_by_content"
    assert all(c["pass"] for c in payload["checks"])


def test_run_audit_relative_published_path(monkeypatch, tmp_path):
    record_path = mod.REPO_ROOT / "research" / "experiments" / "tsmomentum_regime_filter_wf_001.md"
    _setup_audit(monkeypatch, _robustness(), record_path)
    payload = mod.run_audit(experiments_dir=tmp_path, raw_dir=tmp_path)
    assert payload["published_record_path"] == (
        "research/experiments/tsmomentum_regime_filter_wf_001.md"
    )
    first = payload["checks"][0]
    assert first["observed"] == payload["published_record_path"]
    assert first["pass"] is True


def test_run_audit_else_decision_and_fail_overall(monkeypatch, tmp_path):
    robustness = _robustness(
        phase_a_mean=GATE_WF_MEAN_MIN + 0.5,
        phase_b_mean=GATE_WF_MEAN_MIN + 0.1,
        gate_a="PASS",
        gate_b="PASS",
    )
    _setup_audit(monkeypatch, robustness, tmp_path / "rec.md")
    payload = mod.run_audit(experiments_dir=tmp_path, raw_dir=tmp_path)
    assert payload["decision"] == {
        "label": "Requires further review",
        "detail": "Phase decomposition results do not match expected instability pattern",
    }
    assert payload["overall"] == "FAIL"
    by_name = {c["name"]: c for c in payload["checks"]}
    assert by_name["phase_b_fails_gate1"]["pass"] is False
    assert by_name["gate1_changes_between_phases"]["pass"] is False


def test_run_audit_fingerprint_and_artifact_changes_fail_checks(monkeypatch, tmp_path):
    _setup_audit(
        monkeypatch,
        _robustness(),
        tmp_path / "rec.md",
        fingerprints=["d1", "c1", "d2", "c1"],
        artifacts_seq=[{}, {"research/reports/x.md": "abc"}],
    )
    payload = mod.run_audit(experiments_dir=tmp_path, raw_dir=tmp_path)
    assert payload["overall"] == "FAIL"
    assert payload["read_only"]["data_unchanged"] is False
    assert payload["read_only"]["config_unchanged"] is True
    assert payload["read_only"]["committed_artifacts_unchanged"] is False
    by_name = {c["name"]: c for c in payload["checks"]}
    assert by_name["data_unchanged"]["pass"] is False
    assert by_name["committed_artifacts_unchanged"]["pass"] is False
    # Decision branch is driven by phases only, unaffected by read-only drift.
    assert payload["decision"]["label"].startswith("Downgrade to Exploratory")


def test_run_audit_missing_robustness_key_raises_keyerror(monkeypatch, tmp_path):
    robustness = _robustness()
    del robustness["phase_decomposition"]
    _setup_audit(monkeypatch, robustness, tmp_path / "rec.md")
    with pytest.raises(KeyError, match="phase_decomposition"):
        mod.run_audit(experiments_dir=tmp_path, raw_dir=tmp_path)


def test_render_report_synthetic_branches():
    text = render_report(_render_payload())
    assert text.startswith("# TSMomentum SPY-Trend Fold-Phase Decision Audit")
    assert "Downgrade to Exploratory (not promotable as-is)" in text
    assert "synthetic detail" in text
    assert "| Phase A (odd folds) | 24 | 1.400000 |" in text
    assert "| Phase B (even folds) | 24 | 0.500000 |" in text
    assert "(PASS vs FAIL)" in text
    assert "- Thin-trade folds (<=10 trades): [12, 13]" in text
    assert "excluding both gives mean 1.234500, gate-1 PASS" in text
    assert "Gate-1 changes between phases: **YES**" in text
    assert "Gate-1 changes excluding thin-trade folds: **NO**" in text
    assert "- Published PASS stable: **NOT STABLE**" in text
    assert "**yes**); no committed artifact modified (**yes**)" in text
    assert "- [a_check]: PASS\n" in text
    assert "- [b_check]: FAIL (observed: obs, expected: exp)" in text
    assert '"candidate": "tsmomentum_spytrend_001"' in text


def test_render_report_stable_and_readonly_no_branches():
    payload = _render_payload(
        stability={
            "gate1_outcome_changes_between_phases": False,
            "gate1_outcome_changes_when_thin_trade_folds_excluded": True,
            "published_pass_stable": True,
        },
        read_only={
            "data_unchanged": False,
            "config_unchanged": True,
            "committed_artifacts_unchanged": False,
        },
    )
    text = render_report(payload)
    assert "- Published PASS stable: **STABLE**" in text
    assert "- Published PASS stable: **NOT STABLE**" not in text
    assert "Gate-1 changes between phases: **NO**" in text
    assert "Gate-1 changes excluding thin-trade folds: **YES**" in text
    assert "(**NO**); no committed artifact modified (**NO**)" in text


def test_render_experiment_synthetic():
    text = render_experiment(_render_payload())
    assert text.startswith("# Experiment: Fold-phase decision")
    assert "`research/experiments/x.md`" in text
    assert "- Phase A (odd folds): mean 1.400000, gate-1 PASS" in text
    assert "- Phase B (even folds): mean 0.500000, gate-1 FAIL" in text
    assert "- Thin-trade folds: [12, 13]; most influential fold 3" in text
    assert "- Published PASS stable: False" in text
    assert "- Label: Downgrade to Exploratory (not promotable as-is)" in text
    assert "- Detail: synthetic detail" in text


def test_main_audit_error_returns_2_and_writes_nothing(monkeypatch, tmp_path, capsys):
    def raising(experiments_dir=None, raw_dir=None):
        raise AuditError("missing published record")

    monkeypatch.setattr(mod, "run_audit", raising)
    report_out = tmp_path / "nested" / "report.md"
    experiment_out = tmp_path / "nested" / "experiment.md"
    rc = mod.main(
        [
            "--experiments-dir", str(tmp_path),
            "--report-out", str(report_out),
            "--experiment-out", str(experiment_out),
        ]
    )
    assert rc == 2
    assert "ERROR: missing published record" in capsys.readouterr().err
    assert not report_out.exists()
    assert not experiment_out.exists()


def test_main_unexpected_exception_returns_2(monkeypatch, tmp_path, capsys):
    def raising(experiments_dir=None, raw_dir=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod, "run_audit", raising)
    rc = mod.main(["--report-out", str(tmp_path / "r.md"), "--experiment-out", str(tmp_path / "e.md")])
    assert rc == 2
    assert "ERROR: boom" in capsys.readouterr().err


def test_main_success_writes_tmp_outputs_and_returns_0(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mod, "run_audit", lambda experiments_dir=None, raw_dir=None: _render_payload())
    report_out = tmp_path / "deep" / "report.md"
    experiment_out = tmp_path / "deep" / "experiment.md"
    rc = mod.main(
        ["--report-out", str(report_out), "--experiment-out", str(experiment_out)]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "OVERALL: PASS" in out
    assert f"report: {report_out}" in out
    assert "decision: Downgrade to Exploratory (not promotable as-is)" in out
    assert report_out.read_text().startswith("# TSMomentum SPY-Trend")
    assert experiment_out.read_text().startswith("# Experiment:")


def test_main_fail_overall_returns_1_but_writes(monkeypatch, tmp_path, capsys):
    payload = _render_payload(overall="FAIL")
    monkeypatch.setattr(mod, "run_audit", lambda experiments_dir=None, raw_dir=None: payload)
    report_out = tmp_path / "report.md"
    experiment_out = tmp_path / "experiment.md"
    rc = mod.main(
        ["--report-out", str(report_out), "--experiment-out", str(experiment_out)]
    )
    assert rc == 1
    assert "OVERALL: FAIL" in capsys.readouterr().out
    assert report_out.exists()
    assert experiment_out.exists()
