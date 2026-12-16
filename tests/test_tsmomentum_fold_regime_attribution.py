"""Tests for the ``tsmomentum_spytrend_001`` fold regime attribution (Cycle 923).

The attribution is a read-only, descriptive measurement: it must reproduce the
published 48-fold walk-forward from the committed cache, attribute the folds to
the four pre-specified observable-state buckets only, and leave ``data/``,
``config/`` and every committed artifact byte-identical. It may not select,
re-rank or re-fit anything, and the incumbent's published verdict is unchanged.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import numpy as np
import pandas as pd
import pytest

from research.tsmomentum_fold_regime_attribution import (
    BUCKET_FAMILIES,
    PUBLISHED_WF_MEAN,
    _indexer_at_or_before,
    anchor_ok,
    bucket_row,
    calendar_phase,
    eta_squared,
    evaluate_folds,
    fmt,
    fold_summary,
    permutation_pvalue,
    render_experiment,
    render_report,
    run_attribution,
    sha256_file,
    spy_12m_return_sign,
    spy_trend_state,
    train_window_realvol_tercile,
)
from research.tsmomentum_walkforward_embargo_audit import (
    resolve_published_record,
)

TOOL = "research/tsmomentum_fold_regime_attribution.py"
REPORT = REPO / "research" / "reports" / "tsmomentum_fold_regime_attribution_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "tsmomentum_fold_regime_attribution_001.md"
PUBLISHED_RECORD = REPO / "research" / "experiments" / "tsmomentum_regime_filter_wf_001.md"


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
    return run_attribution(write_report=False)


# ----------------------------------------------------------------------
# Synthetic helper tests (no network, no canonical state, tmp dirs only)
# ----------------------------------------------------------------------


def test_sha256_file_empty_and_multichunk(tmp_path: Path):
    """sha256_file handles empty file and >1 MiB multichunk reads."""
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert sha256_file(empty) == hashlib.sha256(b"").hexdigest()

    large = tmp_path / "large.bin"
    # 1.5 MiB = 1.5 * 1024 * 1024 bytes
    chunk = b"x" * (1 << 20)
    large.write_bytes(chunk + chunk[:524288])
    expected = hashlib.sha256(chunk + chunk[:524288]).hexdigest()
    assert sha256_file(large) == expected


def test_sha256_file_directory_fail_closed(tmp_path: Path):
    """sha256_file fails closed when given a directory path."""
    d = tmp_path / "adir"
    d.mkdir()
    try:
        sha256_file(d)
        assert False, "expected OSError/IsADirectoryError"
    except (OSError, IsADirectoryError):
        pass


def test_fmt_nan_none_precision():
    """fmt returns 'N/A' for NaN/None and respects digits precision."""
    assert fmt(float("nan")) == "N/A"
    assert fmt(None) == "N/A"
    assert fmt(1.23456789, digits=4) == "1.2346"
    assert fmt(1.23456789, digits=2) == "1.23"
    assert fmt(-0.123456, digits=6) == "-0.123456"
    assert fmt(0.0, digits=6) == "0.000000"


def test_evaluate_folds_basic_and_empty(tmp_path: Path):
    """evaluate_folds computes per-fold metrics and handles empty test windows."""
    index = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-06"], tz="UTC")
    net_ret = pd.Series([0.01, -0.005, 0.02, 0.001], index=index)
    weights = pd.DataFrame({"SPY": [0.5, 0.5, 0.5, 0.5]}, index=index)
    splits = [
        {"train_start": "2020-01-01", "train_end": "2020-01-02", "test_start": "2020-01-03", "test_end": "2020-01-03"},
        {"train_start": "2020-01-01", "train_end": "2020-01-02", "test_start": "2020-01-10", "test_end": "2020-01-10"},  # no test data
    ]
    rows = evaluate_folds(net_ret, weights, splits)
    assert len(rows) == 1  # second split skipped (empty test_mask)
    assert rows[0]["fold"] == 1
    assert "test_sharpe" in rows[0]
    assert "test_trades" in rows[0]


def test_fold_summary_closed_forms():
    """fold_summary returns exact closed forms for known inputs."""
    # constant positive returns -> positive Sharpe
    rows = [{"test_sharpe": 1.0, "test_trades": 10}] * 5
    summary = fold_summary(rows)
    assert summary["n_folds"] == 5
    assert summary["mean_test_sharpe"] == 1.0
    assert summary["median_test_sharpe"] == 1.0
    assert summary["std_test_sharpe"] == 0.0
    assert summary["pct_positive_sharpe"] == 1.0
    assert summary["total_test_trades"] == 50

    # single fold -> std = 0.0
    rows = [{"test_sharpe": 0.5, "test_trades": 1}]
    summary = fold_summary(rows)
    assert summary["n_folds"] == 1
    assert summary["std_test_sharpe"] == 0.0

    # empty rows -> empty dict
    assert fold_summary([]) == {}

    # NaN Sharpe rows are dropped from statistics but counted in n_folds
    rows = [{"test_sharpe": float("nan"), "test_trades": 1}, {"test_sharpe": 1.0, "test_trades": 1}]
    summary = fold_summary(rows)
    assert summary["n_folds"] == 2  # all rows counted
    assert summary["mean_test_sharpe"] == 1.0  # only non-NaN used for stats


def test_calendar_phase_odd_even():
    """calendar_phase returns phase_A for odd folds, phase_B for even."""
    assert calendar_phase(1) == "phase_A"
    assert calendar_phase(3) == "phase_A"
    assert calendar_phase(2) == "phase_B"
    assert calendar_phase(4) == "phase_B"
    assert calendar_phase(48) == "phase_B"


def test_indexer_at_or_before_point_in_time():
    """_indexer_at_or_before returns position of last index entry on or before timestamp."""
    index = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"], tz="UTC")
    # exact match
    assert _indexer_at_or_before(index, pd.Timestamp("2020-01-02", tz="UTC")) == 1
    # between entries -> pad to previous
    assert _indexer_at_or_before(index, pd.Timestamp("2020-01-02 12:00", tz="UTC")) == 1
    # before first -> -1
    assert _indexer_at_or_before(index, pd.Timestamp("2019-12-31", tz="UTC")) == -1


def test_spy_trend_state_risk_on_off_na(tmp_path: Path):
    """spy_trend_state returns risk_on/risk_off/N/A per SMA comparison."""
    close = pd.DataFrame({"SPY": [100.0, 101.0, 102.0, 103.0, 104.0]}, index=pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"], tz="UTC"))
    # With 200-day SMA window, need 200 points; here all NaN -> N/A
    assert spy_trend_state(close, pd.Timestamp("2020-01-07", tz="UTC")) == "N/A"

    # Build a series where SMA is available
    close_long = pd.DataFrame({"SPY": list(range(100, 310))}, index=pd.date_range("2019-01-01", periods=210, freq="B", tz="UTC"))
    # At the end, price > SMA -> risk_on
    assert spy_trend_state(close_long, close_long.index[-1]) == "risk_on"
    # Force risk_off by making price drop below SMA
    close_long.iloc[-1, 0] = 150.0  # well below SMA of ~200
    assert spy_trend_state(close_long, close_long.index[-1]) == "risk_off"


def test_spy_12m_return_sign_up_down_na():
    """spy_12m_return_sign returns up/down/N/A per trailing return."""
    close = pd.DataFrame({"SPY": [100.0, 105.0, 110.0]}, index=pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"], tz="UTC"))
    # Not enough history (need 252 days) -> N/A
    assert spy_12m_return_sign(close, pd.Timestamp("2020-01-03", tz="UTC")) == "N/A"

    # Build 253-day series: up trend
    close_up = pd.DataFrame({"SPY": np.linspace(100, 150, 253)}, index=pd.date_range("2019-01-01", periods=253, freq="B", tz="UTC"))
    assert spy_12m_return_sign(close_up, close_up.index[-1]) == "up"

    # Down trend
    close_down = pd.DataFrame({"SPY": np.linspace(150, 100, 253)}, index=pd.date_range("2019-01-01", periods=253, freq="B", tz="UTC"))
    assert spy_12m_return_sign(close_down, close_down.index[-1]) == "down"


def test_train_window_realvol_tercile_low_med_high_na():
    """train_window_realvol_tercile returns low_vol/med_vol/high_vol/N/A."""
    # Not enough data -> N/A
    net_ret = pd.Series([0.01] * 10, index=pd.date_range("2020-01-01", periods=10, freq="B", tz="UTC"))
    assert train_window_realvol_tercile(net_ret, "2020-01-01", "2020-01-10") == "N/A"

    # Build 100-day series with varying vol
    np.random.seed(42)
    ret = pd.Series(np.random.normal(0.0005, 0.01, 100), index=pd.date_range("2020-01-01", periods=100, freq="B", tz="UTC"))
    # Last vol determines bucket
    result = train_window_realvol_tercile(ret, "2020-01-01", ret.index[-1].strftime("%Y-%m-%d"))
    assert result in ("low_vol", "med_vol", "high_vol")


def test_bucket_row_statistics_and_phase_split():
    """bucket_row computes cell statistics and in-bucket phase split."""
    rows = [
        {"test_sharpe": 1.0, "F1_calendar_phase": "phase_A", "F2_spy_trend_state": "risk_on"},
        {"test_sharpe": 1.5, "F1_calendar_phase": "phase_A", "F2_spy_trend_state": "risk_on"},
        {"test_sharpe": 0.5, "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"},
        {"test_sharpe": 0.0, "F1_calendar_phase": "phase_B", "F2_spy_trend_state": "risk_on"},
    ]
    phase_gap = 1.0  # (1.0+1.5)/2 - (0.5+0.0)/2 = 1.25 - 0.25 = 1.0
    b = bucket_row("F2_spy_trend_state", "risk_on", rows, phase_gap)
    assert b["n"] == 4
    assert b["mean_test_sharpe"] == 0.75
    assert b["median_test_sharpe"] == 0.75
    assert b["phase_A_n"] == 2
    assert b["phase_B_n"] == 2
    assert b["phase_A_mean"] == 1.25
    assert b["phase_B_mean"] == 0.25
    assert b["in_bucket_phase_gap"] == 1.0
    assert b["gap_vs_overall"] == 0.0


def test_eta_squared_exact_and_zero():
    """eta_squared returns exact share for known groupings."""
    values = np.array([1.0, 2.0, 3.0, 4.0])
    groups = np.array([0, 0, 1, 1])
    # Group 0 mean=1.5, group 1 mean=3.5, overall=2.5
    # SS_between = 2*(1.5-2.5)^2 + 2*(3.5-2.5)^2 = 2+2=4
    # SS_total = (1-2.5)^2+(2-2.5)^2+(3-2.5)^2+(4-2.5)^2 = 2.25+0.25+0.25+2.25=5
    # eta^2 = 4/5 = 0.8
    assert abs(eta_squared(values, groups) - 0.8) < 1e-10

    # Constant values -> 0
    assert eta_squared(np.array([1.0, 1.0, 1.0]), np.array([0, 1, 0])) == 0.0
    # Empty -> 0
    assert eta_squared(np.array([]), np.array([])) == 0.0


def test_permutation_pvalue_fixed_seed():
    """permutation_pvalue is deterministic with fixed seed."""
    values = np.array([1.0, 2.0, 3.0, 4.0])
    groups = np.array([0, 0, 1, 1])
    observed = eta_squared(values, groups)
    pval1, count1 = permutation_pvalue(values, groups, observed, seed=42, n_perm=100)
    pval2, count2 = permutation_pvalue(values, groups, observed, seed=42, n_perm=100)
    assert pval1 == pval2
    assert count1 == count2
    assert 0.0 <= pval1 <= 1.0


def test_render_report_contains_key_sections(payload):
    """render_report produces markdown with all expected sections."""
    report = render_report(payload)
    assert "# Fold Regime Attribution of the Incumbent Walk-Forward" in report
    assert "## Summary" in report
    assert "## 1. Reproduction anchor (fail closed)" in report
    assert "## 2. Phase decomposition" in report
    assert "## 3. Observable-state bucket attribution" in report
    assert "## 4. State-vs-calendar test" in report
    assert "## 5. Monitoring statement" in report
    assert "## 6. Checks" in report
    assert "## 7. Reproduction commands" in report
    assert "## 8. JSON payload" in report
    # OVERALL status is printed to stdout in main(), not in the markdown report
    assert "Anchor reproduced: **YES**" in report or "Anchor reproduced: **NO**" in report


def test_render_experiment_contains_key_sections(payload):
    """render_experiment produces markdown with all expected sections."""
    exp = render_experiment(payload)
    assert "# Experiment: Fold regime attribution" in exp
    assert "## Hypothesis reference" in exp
    assert "## Objective" in exp
    assert "## Data" in exp
    assert "## Configuration" in exp
    assert "## Splits" in exp
    assert "## Results" in exp
    assert "## Trial count" in exp
    assert "## Reproduction" in exp
    assert "tsmomentum_fold_regime_attribution_001" in exp


def test_anchor_ok_payload_true_false():
    """anchor_ok returns True/False based on anchor_reproduced flag."""
    assert anchor_ok({"anchor_reproduced": True}) is True
    assert anchor_ok({"anchor_reproduced": False}) is False
    # Missing key raises KeyError (fail-closed behavior)
    try:
        anchor_ok({})
        assert False, "expected KeyError"
    except KeyError:
        pass


# ----------------------------------------------------------------------
# Integration / subprocess tests (original 14 retained verbatim)
# ----------------------------------------------------------------------


def test_tool_runs_and_passes():
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout
    assert "anchor reproduced: True" in result.stdout


def test_artifacts_exist():
    assert REPORT.exists()
    assert EXPERIMENT.exists()


def test_all_structural_checks_pass(payload):
    assert payload["overall"] == "PASS", [c for c in payload["checks"] if not c["pass"]]
    assert all(c["pass"] for c in payload["checks"]), payload["checks"]


def test_anchor_reproduces_published_design(payload):
    summary = payload["recomputed_summary"]
    anchor = payload["anchor"]
    assert summary["n_folds"] == 48
    assert abs(summary["mean_test_sharpe"] - 0.947307) <= 1e-4
    assert abs(summary["median_test_sharpe"] - 1.2933) <= 1e-4
    assert abs(summary["pct_positive_sharpe"] - 0.9167) <= 5e-4
    assert summary["total_test_trades"] == 6013
    assert anchor["matches"]
    assert anchor["per_fold_match"]
    assert anchor["per_fold_count"] == 48


def test_published_record_resolved_by_content():
    path, published = resolve_published_record(REPO / "research" / "experiments")
    assert path == PUBLISHED_RECORD
    assert published["aggregate"]["mean_test_sharpe"]["value"] == PUBLISHED_WF_MEAN


def test_phase_decomposition_matches_cycle_910(payload):
    ph = payload["phase_decomposition"]
    assert ph["phase_A_n"] == 24
    assert ph["phase_B_n"] == 24
    assert abs(ph["phase_A_mean"] - 1.385035) < 1e-3
    assert abs(ph["phase_B_mean"] - 0.509580) < 1e-3


def test_exactly_four_bucket_families_no_fifth(payload):
    assert list(payload["families"].keys()) == list(BUCKET_FAMILIES)
    assert len(payload["families"]) == 4


def test_every_bucket_has_n_and_statistics(payload):
    for family in payload["families"].values():
        assert family["n"] > 0 if "n" in family else True
        for b in family["buckets"]:
            assert b["n"] > 0
            assert "mean_test_sharpe" in b
            assert "median_test_sharpe" in b
            assert "phase_A_n" in b and "phase_B_n" in b


def test_data_and_config_are_byte_identical_before_and_after():
    from research.tsmomentum_fold_regime_attribution import fingerprint

    before_data = fingerprint(REPO / "data")
    before_config = fingerprint(REPO / "config")
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    assert fingerprint(REPO / "data") == before_data
    assert fingerprint(REPO / "config") == before_config


def test_committed_artifacts_are_byte_identical_before_and_after():
    before = _committed_artifact_hashes()
    published_key = str(PUBLISHED_RECORD.relative_to(REPO))
    assert published_key in before
    result = _run_tool("--no-report")
    assert result.returncode == 0, result.stderr
    after = _committed_artifact_hashes()
    assert after == before
    assert _sha256(PUBLISHED_RECORD) == before[published_key]


def test_two_consecutive_runs_are_bit_for_bit_deterministic():
    first = _run_tool("--no-report")
    assert first.returncode == 0, first.stderr
    stdout_1 = first.stdout
    second = _run_tool("--no-report")
    assert second.returncode == 0, second.stderr
    assert second.stdout == stdout_1


def test_published_verdict_unchanged(payload):
    assert payload["incumbent_verdict"] == "Credible Candidate (unchanged)"
    assert payload["anchor_reproduced"] is True
    for g in payload["gates"]:
        assert g["status"] == "PASS", g


def test_no_report_writes_no_tracked_artifact(tmp_path):
    result = _run_tool(
        "--no-report",
        "--report-out",
        str(tmp_path / "report.md"),
        "--experiment-out",
        str(tmp_path / "experiment.md"),
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "report.md").exists()
    assert not (tmp_path / "experiment.md").exists()


def test_payload_is_json_serializable(payload):
    json.dumps(payload, default=str, sort_keys=True)
