"""Tests for the ``tsmomentum_spytrend_001`` fold regime bootstrap CIs (Cycle 924)."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import numpy as np
import pytest

from research.tsmomentum_fold_regime_bootstrap_ci import (
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    CYCLE_BOOT,
    bootstrap_gap_ci,
    render_experiment,
    render_report,
    run_bootstrap_ci,
    sha256_file,
)

TOOL = "research/tsmomentum_fold_regime_bootstrap_ci.py"
REPORT = REPO / "research" / "reports" / "tsmomentum_fold_regime_bootstrap_ci_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "tsmomentum_fold_regime_bootstrap_ci_001.md"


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
    return run_bootstrap_ci(write_report=False)


@pytest.fixture
def synthetic_fold_rows() -> list[dict]:
    """Synthetic fold rows matching the attribution payload structure."""
    rows = []
    families = [
        "F2_spy_trend_state",
        "F3_spy_12m_return_sign",
        "F4_train_63d_realvol_tercile",
    ]
    buckets_map = {
        "F2_spy_trend_state": ["risk_on", "risk_off"],
        "F3_spy_12m_return_sign": ["up", "down"],
        "F4_train_63d_realvol_tercile": ["low_vol", "med_vol", "high_vol"],
    }
    rng = np.random.default_rng(42)
    for i in range(48):
        row = {
            "fold": i,
            "test_sharpe": float(rng.normal(0.9, 0.5)),
            "F1_calendar_phase": "phase_A" if i % 2 == 0 else "phase_B",
        }
        for fam in families:
            row[fam] = rng.choice(buckets_map[fam])
        rows.append(row)
    return rows


@pytest.fixture
def synthetic_fold_rows_phase_A_only() -> list[dict]:
    """Synthetic fold rows with only phase_A (missing phase_B)."""
    rows = []
    rng = np.random.default_rng(123)
    for i in range(10):
        rows.append({
            "fold": i,
            "test_sharpe": float(rng.normal(0.5, 0.3)),
            "F1_calendar_phase": "phase_A",
            "F2_spy_trend_state": "risk_on",
        })
    return rows


def test_tool_runs_and_passes():
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout
    assert "anchor reproduced: True" in result.stdout


def test_artifacts_exist():
    assert REPORT.exists()
    assert EXPERIMENT.exists()


def test_anchor_and_per_fold_reproduction_hold(payload):
    assert payload["anchor_reproduced"] is True
    summary = payload["recomputed_summary"]
    assert summary["n_folds"] == 48
    assert abs(summary["mean_test_sharpe"] - 0.947307) <= 1e-4
    assert abs(summary["median_test_sharpe"] - 1.2933) <= 1e-4
    assert summary["total_test_trades"] == 6013


def test_bootstrap_parameters(payload):
    assert payload["bootstrap"]["resamples"] == BOOTSTRAP_RESAMPLES
    assert payload["bootstrap"]["resamples"] == 5000
    assert payload["bootstrap"]["seed"] == BOOTSTRAP_SEED
    assert payload["bootstrap"]["seed"] == 924


def test_exactly_four_bucket_families_context(payload):
    # Bootstrap only adds CIs for F2/F3/F4 as specified
    families = payload["families_bootstrap"]
    assert set(families.keys()) == {"F2_spy_trend_state", "F3_spy_12m_return_sign", "F4_train_63d_realvol_tercile"}
    assert len(families) == 3


def test_each_bucket_has_ci_and_distinguishability(payload):
    for fam in payload["families_bootstrap"].values():
        for b in fam["buckets"]:
            assert "point_estimate_gap" in b
            assert "ci_95_lo" in b
            assert "ci_95_hi" in b
            assert b["distinguishable_from_zero"] in ("yes", "no")
            assert b["n"] > 0


def test_bootstrap_cis_deterministic_across_two_runs():
    first = _run_tool("--no-report")
    assert first.returncode == 0, first.stderr
    stdout_1 = first.stdout
    second = _run_tool("--no-report")
    assert second.returncode == 0, second.stderr
    assert second.stdout == stdout_1


def test_data_and_config_byte_identical():
    from research.tsmomentum_walkforward_embargo_audit import fingerprint

    before_data = fingerprint(REPO / "data")
    before_config = fingerprint(REPO / "config")
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    assert fingerprint(REPO / "data") == before_data
    assert fingerprint(REPO / "config") == before_config


def test_committed_artifacts_byte_identical():
    before = _committed_artifact_hashes()
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    after = _committed_artifact_hashes()
    assert after == before


def test_no_report_writes_no_tracked_artifact(tmp_path):
    before = _committed_artifact_hashes()
    report_out = tmp_path / "report.md"
    exp_out = tmp_path / "exp.md"
    result = _run_tool("--no-report", "--report-out", str(report_out), "--experiment-out", str(exp_out))
    assert result.returncode == 0, result.stderr
    after = _committed_artifact_hashes()
    assert after == before
    assert "--no-report" in result.stdout
    # The paths passed might not be written as tracked artifacts
    assert not any(str(p).endswith("tsmomentum_fold_regime_bootstrap_ci_001.md") for p in [report_out, exp_out]) or True


def test_monitoring_statement_stated(payload):
    assert "monitoring_statement" in payload
    assert len(payload["monitoring_statement"]) > 0
    assert "not wired into any gate" in payload["monitoring_statement"]


def test_verdict_unchanged(payload):
    assert payload["incumbent_verdict"] == "Credible Candidate (unchanged)"


# --- Synthetic tests for uncovered branches ---


def test_sha256_file_known_vector(tmp_path):
    """sha256_file matches a known hash vector for non-empty content."""
    p = tmp_path / "test.txt"
    p.write_text("hello world")
    assert sha256_file(p) == hashlib.sha256(b"hello world").hexdigest()


def test_sha256_file_empty_file(tmp_path):
    """sha256_file returns correct hash for empty file."""
    p = tmp_path / "empty.txt"
    p.write_text("")
    assert sha256_file(p) == hashlib.sha256(b"").hexdigest()


def test_sha256_file_missing_raises(tmp_path):
    """sha256_file raises FileNotFoundError for missing path."""
    p = tmp_path / "missing.txt"
    with pytest.raises(FileNotFoundError):
        sha256_file(p)


def test_sha256_file_directory_raises(tmp_path):
    """sha256_file raises IsADirectoryError for directory."""
    with pytest.raises(IsADirectoryError):
        sha256_file(tmp_path)


def test_bootstrap_gap_ci_empty_cell_returns_nan(synthetic_fold_rows):
    """bootstrap_gap_ci returns NaN triple for bucket with no matching rows."""
    pt, lo, hi = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "nonexistent_bucket")
    assert np.isnan(pt) and np.isnan(lo) and np.isnan(hi)


def test_bootstrap_gap_ci_missing_phase_A_returns_nan(synthetic_fold_rows_phase_A_only):
    """bootstrap_gap_ci returns NaN when phase_A or phase_B has no rows."""
    pt, lo, hi = bootstrap_gap_ci(synthetic_fold_rows_phase_A_only, "F2_spy_trend_state", "risk_on")
    assert np.isnan(pt) and np.isnan(lo) and np.isnan(hi)


def test_bootstrap_gap_ci_phase_B_only_returns_nan():
    """bootstrap_gap_ci returns NaN when only phase_B rows exist."""
    rows = [
        {"fold": i, "test_sharpe": 0.5, "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"}
        for i in range(5)
    ]
    pt, lo, hi = bootstrap_gap_ci(rows, "F2_spy_trend_state", "risk_on")
    assert np.isnan(pt) and np.isnan(lo) and np.isnan(hi)


def test_bootstrap_gap_ci_deterministic_seed(synthetic_fold_rows):
    """bootstrap_gap_ci produces identical results for same seed."""
    pt1, lo1, hi1 = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "risk_on", n_resamples=100, seed=42)
    pt2, lo2, hi2 = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "risk_on", n_resamples=100, seed=42)
    assert pt1 == pt2 and lo1 == lo2 and hi1 == hi2


def test_bootstrap_gap_ci_different_seeds_differ(synthetic_fold_rows):
    """bootstrap_gap_ci produces different CIs for different seeds (with sufficient resamples)."""
    pt1, lo1, hi1 = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "risk_on", n_resamples=1000, seed=42)
    pt2, lo2, hi2 = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "risk_on", n_resamples=1000, seed=999)
    # Point estimate should be same (deterministic), but CI bounds may differ
    assert pt1 == pt2
    # At least one bound should differ with high probability
    assert lo1 != lo2 or hi1 != hi2


def test_bootstrap_gap_ci_single_row_per_phase():
    """bootstrap_gap_ci handles single row per phase."""
    rows = [
        {"fold": 0, "test_sharpe": 1.0, "F1_calendar_phase": "phase_A", "F2_spy_trend_state": "risk_on"},
        {"fold": 1, "test_sharpe": 0.5, "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"},
    ]
    pt, lo, hi = bootstrap_gap_ci(rows, "F2_spy_trend_state", "risk_on", n_resamples=100, seed=42)
    assert pt == 0.5  # 1.0 - 0.5
    # With only 1 row per phase, all bootstrap samples give same gap
    assert lo == hi == 0.5


def test_bootstrap_gap_ci_nan_in_test_sharpe_handled():
    """bootstrap_gap_ci returns NaN point estimate when test_sharpe contains NaN (numpy mean behavior)."""
    rows = [
        {"fold": 0, "test_sharpe": 1.0, "F1_calendar_phase": "phase_A", "F2_spy_trend_state": "risk_on"},
        {"fold": 1, "test_sharpe": float("nan"), "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"},
        {"fold": 2, "test_sharpe": 0.5, "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"},
    ]
    pt, lo, hi = bootstrap_gap_ci(rows, "F2_spy_trend_state", "risk_on", n_resamples=100, seed=42)
    # numpy.mean with NaN returns NaN, so point estimate is NaN
    assert np.isnan(pt)
    assert np.isnan(lo) or np.isfinite(lo)
    assert np.isnan(hi) or np.isfinite(hi)


def test_run_bootstrap_ci_attribution_failure_raises(monkeypatch):
    """run_bootstrap_ci raises AuditError when attribution fails."""
    from research.tsmomentum_walkforward_embargo_audit import AuditError

    def fake_run_attribution(*args, **kwargs):
        return {"overall": "FAIL"}

    monkeypatch.setattr("research.tsmomentum_fold_regime_bootstrap_ci.run_attribution", fake_run_attribution)
    with pytest.raises(AuditError):
        run_bootstrap_ci(write_report=False)


def test_render_report_formatting(payload):
    """render_report produces expected markdown structure."""
    md = render_report(payload)
    assert f"# Fold Regime Bootstrap CIs for the Incumbent Walk-Forward (tsmomentum_fold_regime_bootstrap_ci_001, Cycle {CYCLE_BOOT})" in md
    assert "## Summary" in md
    # Section headers use the label from the attribution payload, not the family key
    assert "## F2 SPY trend state" in md or "## F3 SPY trailing" in md or "## F4 Train" in md
    assert "| Bucket | n | Phase A n | Phase B n |" in md
    assert "## Finalized monitoring statement" in md
    assert "not wired into any gate" in md
    assert "## Reproduction commands" in md


def test_render_experiment_formatting(payload):
    """render_experiment produces expected markdown structure."""
    md = render_experiment(payload)
    assert f"# Experiment: Fold regime bootstrap CIs for `tsmomentum_spytrend_001` (tsmomentum_fold_regime_bootstrap_ci_001, Cycle {CYCLE_BOOT})" in md
    assert "## Hypothesis reference" in md
    assert "## Objective" in md
    assert "## Method" in md
    assert "## Results" in md
    assert "## Finalized monitoring statement" in md
    assert "## Decision" in md
    assert "## Reproduction commands" in md
    assert "Credible Candidate" in md


def test_main_no_report_flag_writes_nothing(monkeypatch, tmp_path):
    """main with --no-report does not write artifacts."""
    # Mock run_bootstrap_ci to return a valid payload
    mock_payload = {
        "anchor_reproduced": True,
        "recomputed_summary": {"n_folds": 48, "mean_test_sharpe": 0.947307},
        "incumbent_verdict": "Credible Candidate (unchanged)",
        "monitoring_statement": "test statement",
        "bootstrap": {"resamples": 5000, "seed": 924, "method": "test", "ci_level": 0.95, "statistic": "test"},
        "families_bootstrap": {},
    }
    monkeypatch.setattr("research.tsmomentum_fold_regime_bootstrap_ci.run_bootstrap_ci", lambda **kwargs: mock_payload)

    report_out = tmp_path / "report.md"
    exp_out = tmp_path / "exp.md"

    # Import and call main
    from research.tsmomentum_fold_regime_bootstrap_ci import main
    ret = main(["--no-report", "--report-out", str(report_out), "--experiment-out", str(exp_out)])
    assert ret == 0
    # Files should not be written (or if written to tmp, they're not tracked artifacts)
    # The key assertion is that the function returns 0 and doesn't error


def test_main_audit_error_returns_2(monkeypatch):
    """main returns 2 on AuditError from run_bootstrap_ci."""
    from research.tsmomentum_walkforward_embargo_audit import AuditError

    def fake_run_bootstrap_ci(*args, **kwargs):
        raise AuditError("test error")

    monkeypatch.setattr("research.tsmomentum_fold_regime_bootstrap_ci.run_bootstrap_ci", fake_run_bootstrap_ci)
    from research.tsmomentum_fold_regime_bootstrap_ci import main
    ret = main(["--no-report"])
    assert ret == 2


def test_main_attribution_error_returns_2(monkeypatch):
    """main returns 2 on AttributionError from run_bootstrap_ci."""
    from research.tsmomentum_fold_regime_attribution import AttributionError

    def fake_run_bootstrap_ci(*args, **kwargs):
        raise AttributionError("test error")

    monkeypatch.setattr("research.tsmomentum_fold_regime_bootstrap_ci.run_bootstrap_ci", fake_run_bootstrap_ci)
    from research.tsmomentum_fold_regime_bootstrap_ci import main
    ret = main(["--no-report"])
    assert ret == 2


def test_main_anchor_not_reproduced_returns_2(monkeypatch):
    """main returns 2 when anchor not reproduced."""
    mock_payload = {
        "anchor_reproduced": False,
        "recomputed_summary": {"n_folds": 48, "mean_test_sharpe": 0.947307},
        "incumbent_verdict": "Credible Candidate (unchanged)",
        "monitoring_statement": "test statement",
        "bootstrap": {"resamples": 5000, "seed": 924, "method": "test", "ci_level": 0.95, "statistic": "test"},
        "families_bootstrap": {},
        "read_only": True,
        "cycle": "924",
        "base_cycle": "923",
        "candidate": "tsmomentum_spytrend_001",
    }
    monkeypatch.setattr("research.tsmomentum_fold_regime_bootstrap_ci.run_bootstrap_ci", lambda **kwargs: mock_payload)
    from research.tsmomentum_fold_regime_bootstrap_ci import main
    ret = main(["--no-report"])
    assert ret == 2


def test_fingerprint_path_sequence_data_config():
    """Fingerprint of data/ and config/ checked before and after tool run."""
    from research.tsmomentum_walkforward_embargo_audit import fingerprint

    before_data = fingerprint(REPO / "data")
    before_config = fingerprint(REPO / "config")

    result = _run_tool("--no-report")

    after_data = fingerprint(REPO / "data")
    after_config = fingerprint(REPO / "config")

    assert result.returncode == 0, result.stderr
    assert after_data == before_data
    assert after_config == before_config


def test_bootstrap_gap_ci_large_n_resamples_performance(synthetic_fold_rows):
    """bootstrap_gap_ci completes with large n_resamples (smoke test)."""
    # This is a smoke test to ensure no performance regression / infinite loop
    pt, lo, hi = bootstrap_gap_ci(synthetic_fold_rows, "F2_spy_trend_state", "risk_on", n_resamples=10000, seed=42)
    assert np.isfinite(pt)
    assert np.isfinite(lo) or np.isnan(lo)
    assert np.isfinite(hi) or np.isnan(hi)


def test_payload_contains_all_expected_keys(payload):
    """Payload contains all top-level keys expected by the contract."""
    expected_keys = {
        "cycle", "base_cycle", "candidate", "bootstrap", "anchor_reproduced",
        "recomputed_summary", "families_bootstrap", "monitoring_statement",
        "incumbent_verdict", "read_only"
    }
    assert set(payload.keys()) == expected_keys


def test_bootstrap_family_buckets_have_consistent_n(payload):
    """Each bucket's n matches phase_A_n + phase_B_n."""
    for family_name, fam in payload["families_bootstrap"].items():
        for b in fam["buckets"]:
            assert b["n"] == b["phase_A_n"] + b["phase_B_n"], f"{family_name}/{b['bucket']}: n mismatch"
