"""Regression guard for research/tsmomentum_sma175_validation_audit.py.

That script is the Cycle-914 read-only SMA-175 validation audit cited by
``research/reports/tsmomentum_sma175_validation_001.md`` (comparing SPY SMA
200 baseline vs 175 candidate for ``tsmomentum_spytrend_001`` under the
published walk-forward protocol). It previously had only report-existence
tests (retained verbatim below: ``test_reports_exist``,
``test_no_changes_to_run_cycle6``, ``test_data_config_unchanged``,
``test_checks_all_pass``) and no unit coverage of the module itself, so a
regression in its cache loader, plateau counting, formatting, or report
rendering could silently misstate the validation verdict. These tests pin,
on synthetic data only (``eval_candidate_test_period`` is monkeypatched; the
canonical cache, ``data/raw``, state, git-tracked artifacts and the network
are never touched, and ``run_audit``/``main`` are deliberately not invoked
because they read the real cache and write the committed reports):

- pinned candidate/cycle/SMA constants and output paths;
- ``sha256_file``/``fingerprint`` and the fail-closed ``fail`` helper;
- ``fmt`` rendering of missing/NaN vs numeric values;
- ``load_close_from_cache`` weekday alignment, UTC localisation and ffill
  on synthetic ``tmp_path`` parquet files, plus its missing-file guard;
- ``run_plateau_for_sma`` window grid and ``>=0.9`` pass counting;
- ``render_report``/``render_experiment`` closed-form strings.
"""

from __future__ import annotations

import hashlib
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import tsmomentum_sma175_validation_audit as audit


def test_pinned_constants_and_paths() -> None:
    assert audit.CANDIDATE_ID == "tsmomentum_spytrend_001"
    assert audit.CYCLE == "914"
    assert audit.SMA_NEW == 175
    assert audit.SMA_BASELINE == 200
    # run_cycle6 must still carry the baseline the audit claims to validate against.
    assert audit.SPY_SMA_WINDOW == audit.SMA_BASELINE
    assert audit.OUT_REPORT == audit.REPORTS_DIR / "tsmomentum_sma175_validation_001.md"
    assert audit.OUT_EXP == audit.EXPERIMENTS_DIR / "tsmomentum_sma175_validation_001.md"
    assert audit.RAW_DIR == REPO_ROOT / "data" / "raw"


def test_sha256_file_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "blob.bin"
    path.write_bytes(b"tsmomentum-sma175" * 100)
    assert audit.sha256_file(path) == hashlib.sha256(b"tsmomentum-sma175" * 100).hexdigest()


def test_fingerprint_missing_root_and_config_tree() -> None:
    assert audit.fingerprint(tmp_path_missing()) == {}
    fp = audit.fingerprint(REPO_ROOT / "config")
    assert fp, "config tree should fingerprint at least one tracked-relative file"
    assert all(key.startswith("config/") for key in fp)
    assert all(len(value) == 64 for value in fp.values())


def tmp_path_missing() -> Path:
    return REPO_ROOT / "config" / "__definitely_missing_dir__"


def test_fail_raises_audit_error() -> None:
    with pytest.raises(audit.AuditError, match="boom"):
        audit.fail("boom")


def test_fmt_missing_nan_and_numeric() -> None:
    assert audit.fmt(None) == "N/A"
    assert audit.fmt(float("nan")) == "N/A"
    assert audit.fmt(1.23456789, 4) == "1.2346"
    assert audit.fmt(2.0) == "2.000000"


def test_utc_helper_is_tz_aware() -> None:
    ts = audit._utc("2017-12-31")
    assert ts.tz is not None
    assert str(ts.tz) == "UTC"
    assert (ts.year, ts.month, ts.day) == (2017, 12, 31)


def _write_close(path: Path, closes: dict[str, float]) -> None:
    idx = pd.to_datetime(list(closes))
    pd.DataFrame({"Close": list(closes.values())}, index=idx).to_parquet(path)


def test_load_close_from_cache_weekday_ffill_and_utc(tmp_path: Path) -> None:
    # 2024-01-01 is a Monday; include a Saturday row that must be dropped.
    _write_close(
        tmp_path / "SPY.parquet",
        {
            "2024-01-01": 100.0,
            "2024-01-02": 101.0,
            "2024-01-03": 102.0,
            "2024-01-04": 103.0,
            "2024-01-05": 104.0,
            "2024-01-06": 999.0,  # Saturday
            "2024-01-08": 105.0,
        },
    )
    _write_close(
        tmp_path / "AAA.parquet",
        {"2024-01-01": 10.0, "2024-01-03": 12.0, "2024-01-08": 15.0},
    )
    out = audit.load_close_from_cache(["SPY", "AAA"], tmp_path)
    assert list(out.columns) == ["SPY", "AAA"]
    assert out.index.tz is not None
    assert all(day < 5 for day in out.index.day_of_week)
    assert pd.Timestamp("2024-01-06", tz="UTC") not in out.index
    # AAA forward-filled across the missing weekday rows.
    assert out.loc[pd.Timestamp("2024-01-02", tz="UTC"), "AAA"] == 10.0
    assert out.loc[pd.Timestamp("2024-01-04", tz="UTC"), "AAA"] == 12.0
    assert out.loc[pd.Timestamp("2024-01-05", tz="UTC"), "SPY"] == 104.0
    assert np.isfinite(out.to_numpy()).all()


def test_load_close_from_cache_missing_file_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(audit.AuditError, match="missing cached price"):
        audit.load_close_from_cache(["SPY"], tmp_path)


def _plateau_metrics(sharpe: float) -> dict:
    return {
        "test_metrics": {
            "sharpe_ratio": sharpe,
            "annualized_return": 0.1,
            "max_drawdown": -0.05,
            "trade_count": 42,
            "sortino_ratio": 1.5,
            "profit_factor": 1.2,
        }
    }


def test_run_plateau_counts_only_sharpe_at_least_09(monkeypatch) -> None:
    sharpes = {150: 0.5, 175: 1.0, 200: 0.9, 226: 1.2, 250: 0.0, 277: 0.89}
    monkeypatch.setattr(
        audit,
        "eval_candidate_test_period",
        lambda close, spy_sma_window: _plateau_metrics(sharpes[spy_sma_window]),
    )
    result = audit.run_plateau_for_sma(close=pd.DataFrame())
    assert result["sma_windows"] == [150, 175, 200, 226, 250, 277]
    assert list(result["plateau_df"]["sma_window"]) == [150, 175, 200, 226, 250, 277]
    assert list(result["plateau_df"]["test_sharpe"]) == pytest.approx(
        [sharpes[w] for w in result["sma_windows"]]
    )
    assert result["n_pass"] == 3  # 175 (1.0), 200 (0.9), 226 (1.2)
    assert result["is_robust"] is True


def test_run_plateau_not_robust_when_fewer_than_two_pass(monkeypatch) -> None:
    monkeypatch.setattr(
        audit,
        "eval_candidate_test_period",
        lambda close, spy_sma_window: _plateau_metrics(0.89),
    )
    result = audit.run_plateau_for_sma(close=pd.DataFrame())
    assert result["n_pass"] == 0
    assert result["is_robust"] is False
    assert math.isfinite(result["plateau_df"]["test_sharpe"].iloc[0])


def _payload() -> dict:
    return {
        "candidate_id": audit.CANDIDATE_ID,
        "cycle": audit.CYCLE,
        "sma_baseline": audit.SMA_BASELINE,
        "sma_new": audit.SMA_NEW,
        "run_cycle6_sma_still_baseline": True,
        "walkforward_sma200": {"summary": {"mean_test_sharpe": 1.25, "n_folds": 48}},
        "walkforward_sma175": {"summary": {"mean_test_sharpe": float("nan"), "n_folds": 48}},
        "plateau": {"n_pass": 2, "is_robust": True},
        "checks": [
            {"name": "cache_loaded", "pass": True},
            {"name": "data_unchanged", "pass": False},
        ],
        "read_only": {"data_unchanged": True, "config_unchanged": True},
    }


def test_render_report_and_experiment_strings() -> None:
    report = audit.render_report(_payload())
    assert "# TSMomentum SMA-175 Validation" in report
    assert "Cycle 914" in report
    assert "SPY SMA window 200 -> 175 days" in report
    assert "WF SMA-200 mean Sharpe: 1.2500 (folds 48)" in report
    assert "WF SMA-175 mean Sharpe: N/A (folds 48)" in report
    assert "passes 2/6 (robust=True)" in report
    assert "- [cache_loaded]: PASS" in report
    assert "- [data_unchanged]: FAIL" in report

    experiment = audit.render_experiment(_payload())
    assert "SMA-175 validation for tsmomentum_spytrend_001" in experiment
    assert "WF SMA-200 mean Sharpe: 1.2500 (folds 48)" in experiment


def test_sha256_file_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert audit.sha256_file(path) == hashlib.sha256(b"").hexdigest()


def test_sha256_file_multichunk_forces_multiple_reads(tmp_path: Path) -> None:
    path = tmp_path / "big.bin"
    content = b"x" * (2 * 1024 * 1024 + 13)  # exceeds the 1 MiB read chunk
    path.write_bytes(content)
    assert audit.sha256_file(path) == hashlib.sha256(content).hexdigest()


def test_sha256_file_directory_fail_closed(tmp_path: Path) -> None:
    dir_path = tmp_path / "subdir"
    dir_path.mkdir()
    with pytest.raises(IsADirectoryError):
        audit.sha256_file(dir_path)


def test_sha256_file_missing_file_fail_closed(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        audit.sha256_file(tmp_path / "does_not_exist.bin")


def test_fingerprint_empty_dir(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert audit.fingerprint(empty) == {}


def test_fingerprint_file_input_yields_empty(tmp_path: Path) -> None:
    file_only = tmp_path / "just_a_file.bin"
    file_only.write_bytes(b"x")
    assert audit.fingerprint(file_only) == {}


def test_fingerprint_outside_root_is_skipped(tmp_path: Path) -> None:
    outside = tmp_path / "outside_repo"
    outside.mkdir()
    (outside / "file.bin").write_bytes(b"x")
    assert audit.fingerprint(outside) == {}


def test_tracked_artifact_hashes_match_sha256_file() -> None:
    hashes = audit.tracked_artifact_hashes()
    assert hashes, "tracked trees should contain at least one tracked file"
    for rel, digest in hashes.items():
        assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
        assert digest == audit.sha256_file(REPO_ROOT / rel)


def test_fmt_negative_zero_int_digits_and_inf() -> None:
    assert audit.fmt(-1.25) == "-1.250000"
    assert audit.fmt(0.0) == "0.000000"
    assert audit.fmt(7) == "7.000000"
    assert audit.fmt(0, 0) == "0"
    assert audit.fmt(2.5, 2) == "2.50"
    assert audit.fmt(float("inf")) == "inf"


def test_load_close_from_cache_empty_frame_fail_closed(tmp_path: Path) -> None:
    pd.DataFrame({"Close": []}).to_parquet(tmp_path / "SPY.parquet")
    with pytest.raises(audit.AuditError, match="empty calendar"):
        audit.load_close_from_cache(["SPY"], tmp_path)


def test_load_close_from_cache_missing_close_column(tmp_path: Path) -> None:
    pd.DataFrame({"NotClose": [1.0, 2.0]}).to_parquet(tmp_path / "SPY.parquet")
    with pytest.raises(KeyError):
        audit.load_close_from_cache(["SPY"], tmp_path)


def test_load_close_from_cache_unsorted_index_is_sorted(tmp_path: Path) -> None:
    idx = pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"])
    pd.DataFrame({"Close": [103.0, 101.0, 102.0]}, index=idx).to_parquet(
        tmp_path / "SPY.parquet"
    )
    out = audit.load_close_from_cache(["SPY"], tmp_path)
    assert out.index.is_monotonic_increasing
    assert out["SPY"].tolist() == [101.0, 102.0, 103.0]


def test_run_plateau_exactly_two_passes_is_robust(monkeypatch) -> None:
    sharpes = {150: 0.5, 175: 0.9, 200: 1.0, 226: 0.4, 250: 0.3, 277: 0.2}
    monkeypatch.setattr(
        audit,
        "eval_candidate_test_period",
        lambda close, spy_sma_window: _plateau_metrics(sharpes[spy_sma_window]),
    )
    result = audit.run_plateau_for_sma(close=pd.DataFrame())
    assert result["n_pass"] == 2
    assert result["is_robust"] is True


def test_run_plateau_all_six_pass(monkeypatch) -> None:
    monkeypatch.setattr(
        audit,
        "eval_candidate_test_period",
        lambda close, spy_sma_window: _plateau_metrics(1.0),
    )
    result = audit.run_plateau_for_sma(close=pd.DataFrame())
    assert result["n_pass"] == 6
    assert result["is_robust"] is True


def _payload_all_pass() -> dict:
    return {
        "candidate_id": audit.CANDIDATE_ID,
        "cycle": audit.CYCLE,
        "sma_baseline": audit.SMA_BASELINE,
        "sma_new": audit.SMA_NEW,
        "run_cycle6_sma_still_baseline": True,
        "walkforward_sma200": {"summary": {"mean_test_sharpe": 1.25, "n_folds": 48}},
        "walkforward_sma175": {"summary": {"mean_test_sharpe": 0.9, "n_folds": 48}},
        "plateau": {"n_pass": 6, "is_robust": True},
        "checks": [{"name": "cache_loaded", "pass": True}],
        "read_only": {
            "data_unchanged": True,
            "config_unchanged": True,
            "committed_artifacts_unchanged": True,
        },
    }


def test_main_writes_report_and_experiment_and_passes(
    monkeypatch, tmp_path: Path
) -> None:
    report_path = tmp_path / "report.md"
    exp_path = tmp_path / "experiment.md"
    monkeypatch.setattr(audit, "run_audit", lambda: _payload_all_pass())
    monkeypatch.setattr(audit, "OUT_REPORT", report_path)
    monkeypatch.setattr(audit, "OUT_EXP", exp_path)
    assert audit.main() == 0
    assert report_path.exists() and exp_path.exists()
    report = report_path.read_text()
    assert "# TSMomentum SMA-175 Validation" in report
    assert "Change validated: SPY SMA window 200 -> 175 days" in report
    assert "- [cache_loaded]: PASS" in report
    experiment = exp_path.read_text()
    assert "# Experiment: SMA-175 validation for tsmomentum_spytrend_001" in experiment


def test_main_fails_when_any_check_fails_and_returns_one(
    monkeypatch, tmp_path: Path
) -> None:
    report_path = tmp_path / "report.md"
    exp_path = tmp_path / "experiment.md"
    payload = _payload_all_pass()
    payload["checks"] = [{"name": "cache_loaded", "pass": False}]
    monkeypatch.setattr(audit, "run_audit", lambda: payload)
    monkeypatch.setattr(audit, "OUT_REPORT", report_path)
    monkeypatch.setattr(audit, "OUT_EXP", exp_path)
    assert audit.main() == 1
    assert report_path.exists() and exp_path.exists()
    assert "[cache_loaded]: FAIL" in report_path.read_text()


# --- Pre-existing report-existence guards (retained; check=False added for lint) ---


def test_reports_exist():
    assert (REPO_ROOT / "research/reports/tsmomentum_sma175_validation_001.md").exists()
    assert (REPO_ROOT / "research/experiments/tsmomentum_sma175_validation_001.md").exists()


def test_no_changes_to_run_cycle6():
    result = subprocess.run(
        ["git", "diff", "--name-only"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    changed = [x.strip() for x in result.stdout.splitlines() if x.strip()]
    assert "research/run_cycle6.py" not in changed


def test_data_config_unchanged():
    result = subprocess.run(
        ["git", "diff", "--name-only", "data/", "config/"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""


def test_checks_all_pass():
    report = (REPO_ROOT / "research/reports/tsmomentum_sma175_validation_001.md").read_text()
    assert "- [cache_loaded]: PASS" in report
    assert "- [wf_sma200_folds]: PASS" in report
    assert "- [wf_sma175_folds]: PASS" in report
    for line in report.splitlines():
        if line.strip().startswith("- [") and ": PASS" not in line and ": FAIL" in line:
            raise AssertionError(f"Found failing check: {line}")
