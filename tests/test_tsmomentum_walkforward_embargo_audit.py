"""Tests for the ``tsmomentum_spytrend_001`` walk-forward embargo audit (Cycle 910).

The audit is a read-only sensitivity: it must reproduce the published
walk-forward of the incumbent from the committed cache, make the fold designs
independence-checkable, and leave ``data/``, ``config/`` and every committed
artifact byte-identical.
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

from research.tsmomentum_walkforward_embargo_audit import (
    GATE_WF_MEAN_MIN,
    PUBLISHED_WF_MEAN,
    AuditError,
    _design_summary_rows,
    _fmt,
    _fold_table,
    _gate_lines,
    _parse_number,
    _published_match,
    _table_rows,
    build_anchor,
    decision_from_gates,
    fingerprint,
    gate_table,
    max_disjoint_test_windows,
    mean_consecutive_overlap_days,
    parse_published_record,
    resolve_published_record,
    run_audit,
    sha256_file,
)

TOOL = "research/tsmomentum_walkforward_embargo_audit.py"
REPORT = REPO / "research" / "reports" / "tsmomentum_walkforward_embargo_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "tsmomentum_walkforward_embargo_001.md"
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
    """Hashes of the committed artifacts the audit must not touch."""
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


def test_anchor_reproduces_published_design(payload):
    """The published design is reproduced from the committed cache."""
    anchor = payload["anchor"]
    assert anchor["matches"], anchor["rows"]
    assert anchor["per_fold_match"]
    assert anchor["per_fold_count"] == 48
    summary = payload["published_design"]["summary"]
    assert summary["n_folds"] == 48
    assert abs(summary["mean_test_sharpe"] - PUBLISHED_WF_MEAN) <= 1e-4
    assert summary["total_test_trades"] == 6013


def test_published_record_is_resolved_by_content():
    path, published = resolve_published_record(REPO / "research" / "experiments")
    assert path == PUBLISHED_RECORD
    assert published["aggregate"]["mean_test_sharpe"]["value"] == PUBLISHED_WF_MEAN
    assert published["gates"]["wf_mean_oos_sharpe_min"] == GATE_WF_MEAN_MIN


def test_design_a_windows_are_disjoint_and_published_design_overlaps(payload):
    published = payload["published_design"]["independence"]
    design_a = payload["design_a_nonoverlapping"]
    assert published["mean_consecutive_overlap_days"] > 0
    assert design_a["independence"]["mean_consecutive_overlap_days"] == 0.0
    assert (
        design_a["independence"]["max_disjoint_test_windows"]
        == design_a["summary"]["n_folds"]
    )


def test_data_and_config_are_byte_identical_before_and_after():
    before_data = fingerprint(REPO / "data")
    before_config = fingerprint(REPO / "config")
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert fingerprint(REPO / "data") == before_data
    assert fingerprint(REPO / "config") == before_config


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


def test_fails_closed_on_malformed_published_record(tmp_path):
    records = tmp_path / "experiments"
    records.mkdir()
    (records / "broken.md").write_text(
        "# broken\n\n## Per-Fold Results\n\n"
        "| Fold | Train Start | Train End | Test Start | Test End | Train Sharpe | "
        "Test Sharpe | Test Ann. Ret. | Test Max DD | Test Trades |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "| 1 | 1993-01-01 | 2002-08-29 | 2002-09-30 | 2003-09-16 | 1.2280 | "
        "2.5550 | 0.2376 | -0.0307 | 94 |\n\n"
        "### Aggregate Walk-Forward Statistics\n\n"
        "| Metric | Value |\n|---|---|\n| Folds | 48 |\n"
        "| Mean Test Sharpe | not-a-number |\n",
        encoding="utf-8",
    )
    result = _run_tool(
        "--experiments-dir",
        str(records),
        "--report-out",
        str(tmp_path / "report.md"),
        "--experiment-out",
        str(tmp_path / "experiment.md"),
    )
    assert result.returncode != 0
    assert "ERROR" in result.stderr
    assert not (tmp_path / "report.md").exists()
    assert not (tmp_path / "experiment.md").exists()


def test_fails_closed_on_missing_cached_prices(tmp_path):
    empty_raw = tmp_path / "raw"
    empty_raw.mkdir()
    result = _run_tool(
        "--raw-dir",
        str(empty_raw),
        "--report-out",
        str(tmp_path / "report.md"),
        "--experiment-out",
        str(tmp_path / "experiment.md"),
    )
    assert result.returncode != 0
    assert "ERROR" in result.stderr
    assert not (tmp_path / "report.md").exists()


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
# Synthetic unit tests for pure functions (monkeypatch-free, no network,
# no canonical cache/state/data read or write)
# ---------------------------------------------------------------------------


def test_parse_number_plain_and_percent_and_decimals():
    assert _parse_number("0.9473") == (0.9473, 4, False)
    assert _parse_number("50.0%") == (50.0, 1, True)
    assert _parse_number("100") == (100.0, 0, False)
    assert _parse_number("  1.5  ") == (1.5, 1, False)


def test_parse_number_rejects_non_numeric():
    with pytest.raises(AuditError):
        _parse_number("not-a-number")
    with pytest.raises(AuditError):
        _parse_number("1.2.3")


def test_mean_consecutive_overlap_days_empty_and_single():
    assert mean_consecutive_overlap_days([]) == 0.0
    single = [{"test_start": "2020-01-01", "test_end": "2020-01-10"}]
    assert mean_consecutive_overlap_days(single) == 0.0


def test_mean_consecutive_overlap_days_overlap_and_disjoint():
    rows = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-09", "test_end": "2020-01-20"},
        {"test_start": "2020-01-21", "test_end": "2020-01-31"},
    ]
    assert mean_consecutive_overlap_days(rows) == 0.5
    disjoint = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-11", "test_end": "2020-01-20"},
    ]
    assert mean_consecutive_overlap_days(disjoint) == 0.0


def test_max_disjoint_test_windows_all_disjoint_and_overlapping():
    all_disjoint = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-11", "test_end": "2020-01-20"},
        {"test_start": "2020-01-21", "test_end": "2020-01-31"},
    ]
    assert max_disjoint_test_windows(all_disjoint) == 3
    all_overlapping = [
        {"test_start": "2020-01-01", "test_end": "2020-01-31"},
        {"test_start": "2020-01-05", "test_end": "2020-01-10"},
        {"test_start": "2020-01-15", "test_end": "2020-01-25"},
    ]
    assert max_disjoint_test_windows(all_overlapping) == 1
    assert max_disjoint_test_windows([]) == 0


def test_table_rows_skips_separator_and_non_table_lines():
    text = (
        "intro line\n"
        "| Metric | Value |\n"
        "|---|---|\n"
        "| mean_test_sharpe | 0.9473 |\n"
        "trailing line\n"
    )
    rows = _table_rows(text, "Metric")
    assert rows == [["mean_test_sharpe", "0.9473"]]
    assert _table_rows("no table here", "Metric") == []


def test_gate_table_pass_and_fail_and_empty():
    pass_summary = {
        "mean_test_sharpe": 1.0,
        "pct_positive_sharpe": 0.8,
        "total_test_trades": 200,
    }
    gates = gate_table(pass_summary)
    assert len(gates) == 3
    assert all(g["status"] == "PASS" for g in gates)
    fail_summary = {
        "mean_test_sharpe": 0.5,
        "pct_positive_sharpe": 0.2,
        "total_test_trades": 10,
    }
    gates = gate_table(fail_summary)
    assert all(g["status"] == "FAIL" for g in gates)
    assert gate_table({}) == []


def test_decision_from_gates_pass_and_fail_and_empty():
    pass_gates = [
        {"gate": "a", "status": "PASS"},
        {"gate": "b", "status": "PASS"},
    ]
    assert decision_from_gates(pass_gates)["label"] == "Passes preliminary gates"
    fail_gates = [
        {"gate": "a", "status": "PASS"},
        {"gate": "b", "status": "FAIL"},
    ]
    assert decision_from_gates(fail_gates)["label"] == "Rejected/Failed"
    assert decision_from_gates([])["label"] == "Insufficient folds"


def test_parse_published_record_valid_and_invalid():
    valid = (
        "# Published Walk-Forward Record\n\n"
        "## Per-Fold Results\n\n"
        "| Fold | Train Start | Train End | Test Start | Test End | Train Sharpe | "
        "Test Sharpe | Test Ann. Ret. | Test Max DD | Test Trades |\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "| 1 | 1993-01-01 | 2002-08-29 | 2002-09-30 | 2003-09-16 | 1.2280 | "
        "2.5550 | 0.2376 | -0.0307 | 94 |\n\n"
        "### Aggregate Walk-Forward Statistics\n\n"
        "| Metric | Value |\n|---|---|\n"
        "| Mean Test Sharpe | 0.9473 |\n| Folds | 1 |\n\n"
        "## Gates\n\n"
        "| Threshold | Value | Observed | Status |\n|---|---|---|---|\n"
        "| Walk-Forward Mean OOS Sharpe Min | 0.9 | 0.9473 | PASS |\n"
    )
    parsed = parse_published_record(valid)
    assert parsed is not None
    assert parsed["aggregate"]["mean_test_sharpe"]["value"] == 0.9473
    assert parsed["aggregate"]["n_folds"]["value"] == 1
    assert len(parsed["folds"]) == 1
    assert parsed["gates"]["wf_mean_oos_sharpe_min"] == 0.9

    missing = "# Not a record\n\nno sections here\n"
    assert parse_published_record(missing) is None

    wrong_mean = valid.replace("| Mean Test Sharpe | 0.9473 |", "| Mean Test Sharpe | 0.5000 |")
    assert parse_published_record(wrong_mean) is None


# ---------------------------------------------------------------------------
# Additional synthetic unit tests for pure functions
# ---------------------------------------------------------------------------


def test_sha256_file_known_vector_and_multichunk(tmp_path):
    # Empty file
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert sha256_file(empty) == hashlib.sha256(b"").hexdigest()

    # Known single-chunk
    single = tmp_path / "single.bin"
    single.write_bytes(b"test-vector")
    assert sha256_file(single) == hashlib.sha256(b"test-vector").hexdigest()

    # Multi-chunk (> 1 MiB)
    large = tmp_path / "large.bin"
    chunk = b"x" * (1 << 20)
    large.write_bytes(chunk + b"y")
    assert sha256_file(large) == hashlib.sha256(chunk + b"y").hexdigest()

    # Directory input fails closed
    with pytest.raises(IsADirectoryError):
        sha256_file(tmp_path)


def test_fingerprint_missing_root_and_relative_paths(tmp_path):
    missing = tmp_path / "does_not_exist"
    assert fingerprint(missing) == {}

    # The fingerprint function computes paths relative to REPO_ROOT, so we test
    # with a subdirectory inside the repo to verify deterministic ordering.
    fp = fingerprint(REPO / "config")
    assert fp, "config tree should fingerprint at least one tracked-relative file"
    assert all(key.startswith("config/") for key in fp)
    assert all(len(value) == 64 for value in fp.values())
    # Deterministic order
    assert list(fp.keys()) == sorted(fp.keys())


def test_fmt_missing_nan_and_numeric():
    assert _fmt(None) == "N/A"
    assert _fmt(float("nan")) == "N/A"
    assert _fmt(1.23456789, 4) == "1.2346"
    assert _fmt(2.0) == "2.000000"
    assert _fmt(0.0, 3) == "0.000"


def test_fold_table_empty_and_rows():
    assert len(_fold_table([])) == 2  # header + separator only
    row = {
        "fold": 3,
        "train_start": "2010-01-01",
        "train_end": "2020-01-01",
        "test_start": "2020-01-01",
        "test_end": "2021-01-01",
        "train_sharpe": 1.0,
        "test_sharpe": 0.5,
        "test_ann_return": 0.1,
        "test_max_dd": -0.05,
        "test_trades": 7,
    }
    out = _fold_table([row])
    assert out[2].startswith("| 3 |")
    assert "1.0000" in out[2]
    assert "0.5000" in out[2]


def test_design_summary_rows_empty_and_populated():
    ind = {"mean_consecutive_overlap_days": 0.0, "max_disjoint_test_windows": 2}
    empty = {"summary": {}, "independence": ind, "decision": {"label": "Insufficient folds"}}
    out = _design_summary_rows(empty, "Test")
    assert "Insufficient folds" in out[0]
    assert "Test" in out[0]

    populated = {
        "summary": {
            "n_folds": 5,
            "mean_test_sharpe": 1.25,
            "median_test_sharpe": 1.1,
            "pct_positive_sharpe": 0.8,
            "total_test_trades": 150,
        },
        "independence": ind,
        "decision": {"label": "Passes preliminary gates"},
    }
    out = _design_summary_rows(populated, "Test")
    assert "5" in out[0]
    assert "1.250000" in out[0]
    assert "1.100000" in out[0]
    assert "0.8000" in out[0]
    assert "150" in out[0]


def test_gate_lines_empty_and_formatting():
    assert _gate_lines([]) == ["- Gate table not formed (insufficient folds)."]
    gates = [
        {"gate": "WF mean", "threshold": 0.9, "observed": 0.95, "margin": 0.05, "status": "PASS"},
        {"gate": "Trades", "threshold": 100, "observed": 150, "margin": 50.0, "status": "PASS"},
    ]
    out = _gate_lines(gates)
    assert "PASS" in out[0]
    assert "0.050000" in out[0]
    assert "150" in out[1]  # int observed passed through unformatted


def test_published_match_plain_and_percent():
    pub = {"value": 0.9473, "decimals": 4, "is_percent": False, "text": "0.9473"}
    m = _published_match(0.9473, pub)
    assert m["match"] is True
    assert m["abs_diff"] == 0.0
    # Tolerance is 1e-4 + 1e-12; 0.9474 diff=0.0001 is within tolerance due to epsilon.
    # Use 0.9475 (diff=0.0002) to exceed tolerance.
    m2 = _published_match(0.9475, pub)
    assert m2["match"] is False
    # Percent scaling
    pub_pct = {"value": 50.0, "decimals": 1, "is_percent": True, "text": "50.0%"}
    m3 = _published_match(0.5005, pub_pct)  # observed as fraction 0.5005 -> 50.05%
    assert m3["scaled_observed"] == 50.05
    assert abs(m3["abs_diff"] - 0.05) < 1e-10


def test_build_anchor_synthetic_match_and_mismatch():
    published = {
        "aggregate": {
            "mean_test_sharpe": {"value": 0.9473, "decimals": 4, "is_percent": False, "text": "0.9473"},
            "n_folds": {"value": 48, "decimals": 0, "is_percent": False, "text": "48"},
            "total_test_trades": {"value": 6013, "decimals": 0, "is_percent": False, "text": "6013"},
        },
        "folds": [
            {"fold": 1, "train_start": "2020-01-01", "train_end": "2020-06-01", "test_start": "2020-06-01", "test_end": "2020-12-01", "train_sharpe": 1.0, "test_sharpe": 0.9, "test_trades": 100},
            {"fold": 2, "train_start": "2020-07-01", "train_end": "2020-12-01", "test_start": "2020-12-01", "test_end": "2021-06-01", "train_sharpe": 0.8, "test_sharpe": 1.0, "test_trades": 150},
        ],
        "gates": {"wf_mean_oos_sharpe_min": 0.9},
    }
    # Exact match
    recomputed = {
        "summary": {"mean_test_sharpe": 0.9473, "n_folds": 48, "total_test_trades": 6013},
        "folds": [
            {"fold": 1, "train_start": "2020-01-01", "train_end": "2020-06-01", "test_start": "2020-06-01", "test_end": "2020-12-01", "train_sharpe": 1.0, "test_sharpe": 0.9, "test_trades": 100},
            {"fold": 2, "train_start": "2020-07-01", "train_end": "2020-12-01", "test_start": "2020-12-01", "test_end": "2021-06-01", "train_sharpe": 0.8, "test_sharpe": 1.0, "test_trades": 150},
        ],
    }
    anchor = build_anchor(published, recomputed)
    assert anchor["matches"] is True
    assert anchor["per_fold_match"] is True
    assert anchor["per_fold_count"] == 2

    # Sharpe mismatch
    recomputed2 = {
        "summary": {"mean_test_sharpe": 0.9000, "n_folds": 48, "total_test_trades": 6013},
        "folds": recomputed["folds"],
    }
    anchor2 = build_anchor(published, recomputed2)
    assert anchor2["matches"] is False
    assert any(not r["match"] for r in anchor2["rows"])

    # Fold window mismatch
    recomputed3 = {
        "summary": {"mean_test_sharpe": 0.9473, "n_folds": 48, "total_test_trades": 6013},
        "folds": [
            {"fold": 1, "train_start": "2020-01-01", "train_end": "2020-06-01", "test_start": "2020-06-01", "test_end": "2020-12-01", "train_sharpe": 1.0, "test_sharpe": 0.9, "test_trades": 100},
            {"fold": 2, "train_start": "2020-07-01", "train_end": "2020-12-01", "test_start": "2020-12-02", "test_end": "2021-06-01", "train_sharpe": 0.8, "test_sharpe": 1.0, "test_trades": 150},  # test_start off by 1 day
        ],
    }
    anchor3 = build_anchor(published, recomputed3)
    assert anchor3["per_fold_match"] is False
    assert not anchor3["per_fold"][1]["window_match"]
