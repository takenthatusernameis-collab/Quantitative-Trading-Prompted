"""Tests for the SMA-175 candidate evaluation hook (Cycle 918)."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import pytest

from research import tsmomentum_sma175_candidate_eval as cand
from research.tsmomentum_sma175_candidate_eval import (
    OUT_REPORT,
    run_candidate_eval,
)

TOOL = "research/tsmomentum_sma175_candidate_eval.py"


@pytest.fixture(scope="module", autouse=True)
def _restore_report_after_module():
    """Keep the tracked report byte-identical after the module runs.

    ``run_candidate_eval`` rewrites ``OUT_REPORT`` with today's date, so the
    subprocess run and the ``payload`` fixture would otherwise leave the
    tracked artifact dirty. Snapshot and restore it so this suite upholds the
    same read-only guarantee it asserts for ``run_cycle6.py`` and ``data/``.
    """
    original = OUT_REPORT.read_bytes() if OUT_REPORT.exists() else None
    try:
        yield
    finally:
        if original is not None:
            OUT_REPORT.write_bytes(original)
        elif OUT_REPORT.exists():
            OUT_REPORT.unlink()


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
    return run_candidate_eval()


def test_tool_runs_and_passes():
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout


def test_artifacts_exist():
    assert OUT_REPORT.exists()


def test_report_contains_metrics():
    content = OUT_REPORT.read_text()
    assert "Mean test Sharpe" in content
    assert "Folds" in content
    assert "tsmomentum_sma175_candidate_eval" in content


def test_read_only_no_mutation_of_run_cycle6():
    result = subprocess.run(
        ["git", "diff", "--name-only"],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )
    changed = [x.strip() for x in result.stdout.splitlines() if x.strip()]
    assert "research/run_cycle6.py" not in changed


def test_data_config_unchanged():
    result = subprocess.run(
        ["git", "diff", "--name-only", "data/", "config/"],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""


def test_returns_metrics_dict(payload):
    assert isinstance(payload, dict)
    assert "summary" in payload
    assert "walkforward_sma175" in payload
    summary = payload["summary"]
    assert "n_folds" in summary
    assert summary["n_folds"] == 48
    assert "mean_test_sharpe" in summary


# --- Synthetic seam tests (tmp/monkeypatched only; no canonical writes) ---


def test_frozen_candidate_constants_and_paths():
    assert cand.SMA_NEW == 175
    assert cand.CANDIDATE_ID == "tsmomentum_sma175_candidate_eval"
    assert cand.CYCLE == 918
    # Candidate changes only the SMA window vs the frozen incumbent (200).
    assert cand.SPY_SMA_WINDOW == 200
    assert cand.SMA_NEW != cand.SPY_SMA_WINDOW
    assert cand.OUT_REPORT == (
        cand.REPO_ROOT / "research" / "reports" / "tsmomentum_sma175_candidate_eval_001.md"
    )
    assert cand.REPORTS_DIR == cand.REPO_ROOT / "research" / "reports"
    assert cand.RAW_DIR == cand.REPO_ROOT / "data" / "raw"
    assert cand.REPO_ROOT == REPO


def test_fmt_contract():
    assert cand.fmt(1.23456) == "1.2346"
    assert cand.fmt(-1.5, 2) == "-1.50"
    assert cand.fmt(0) == "0.0000"
    assert cand.fmt(2) == "2.0000"
    assert cand.fmt(None) == "N/A"
    assert cand.fmt(float("nan")) == "N/A"
    assert cand.fmt(np.nan) == "N/A"
    assert cand.fmt(np.float64("nan")) == "N/A"
    with pytest.raises(ValueError, match="could not convert"):
        cand.fmt("abc")


def test_git_hash_is_source_sha256_and_stable():
    expected = hashlib.sha256(Path(cand.__file__).resolve().read_bytes()).hexdigest()
    assert cand._git_hash() == expected
    assert len(cand._git_hash()) == 64
    assert cand._git_hash() == cand._git_hash()


def test_today_format():
    today = cand._today()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", today)
    parsed = datetime.strptime(today, "%Y-%m-%d").date()
    assert parsed.isoformat() == today
    assert today in {datetime.now(UTC).strftime("%Y-%m-%d")}


def _write_parquet(path: Path, closes, index) -> None:
    pd.DataFrame({"Close": closes}, index=index).to_parquet(path)


def test_load_close_from_cache_weekday_tz_and_ffill(tmp_path, monkeypatch):
    monkeypatch.setattr(cand, "RAW_DIR", tmp_path)
    naive_idx = pd.DatetimeIndex(["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-10"])
    _write_parquet(tmp_path / "SPY.parquet", [1.0, 2.0, 3.0, 4.0], naive_idx)
    aware_idx = naive_idx.tz_localize("UTC")
    _write_parquet(tmp_path / "AAA.parquet", [10.0, np.nan, 30.0, 40.0], aware_idx)
    out = cand.load_close_from_cache(["SPY", "AAA"])
    # Saturday 2026-01-10 dropped; naive index localized to UTC.
    assert list(out.index) == list(aware_idx[:3])
    assert all(ts.tz is not None for ts in out.index)
    assert list(out.columns) == ["SPY", "AAA"]
    assert out["SPY"].tolist() == [1.0, 2.0, 3.0]
    # Interior NaN forward-filled.
    assert out["AAA"].tolist() == [10.0, 10.0, 30.0]


def test_load_close_from_cache_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(cand, "RAW_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="missing cached price"):
        cand.load_close_from_cache(["NOPE"])
    (tmp_path / "BAD.parquet").write_bytes(b"not parquet")
    with pytest.raises(RuntimeError, match="unreadable"):
        cand.load_close_from_cache(["BAD"])
    idx = pd.DatetimeIndex(["2026-01-05"])
    pd.DataFrame({"Open": [1.0]}, index=idx).to_parquet(tmp_path / "NC.parquet")
    with pytest.raises(RuntimeError, match="missing Close for NC"):
        cand.load_close_from_cache(["NC"])
    _write_parquet(tmp_path / "WK.parquet", [1.0], pd.DatetimeIndex(["2026-01-10"]))
    with pytest.raises(RuntimeError, match="empty calendar"):
        cand.load_close_from_cache(["WK"])


def _install_eval_seams(monkeypatch, captured):
    def fake_build_weights(close, lookback, skip, top_fraction):
        captured["bw_args"] = (lookback, skip, top_fraction)
        return pd.DataFrame({s: [0.0] * len(close) for s in close.columns}, index=close.index)

    def fake_apply_overlay(daily_ret, weights, exposure_factor=None):
        captured["exposure"] = list(exposure_factor)
        captured["daily_ret"] = daily_ret.copy()
        return daily_ret["SPY"].copy(), daily_ret["SPY"].copy(), None

    monkeypatch.setattr(cand, "build_weights", fake_build_weights)
    monkeypatch.setattr(cand, "_apply_overlay", fake_apply_overlay)


def test_eval_candidate_period_exposure_and_mask(monkeypatch):
    captured: dict = {}
    _install_eval_seams(monkeypatch, captured)
    idx = pd.bdate_range("2026-01-05", periods=8, tz="UTC")
    close = pd.DataFrame(
        {"SPY": [100.0, 100.0, 100.0, 90.0, 90.0, 110.0, 110.0, 110.0], "AAA": 100.0},
        index=idx,
    )
    before = close.copy(deep=True)
    net_ret, cw = cand._eval_candidate_period(
        close, list(close.columns), "2026-01-06", "2026-01-13", spy_sma_window=3
    )
    assert captured["bw_args"] == (cand.LOOKBACK, cand.SKIP, cand.TOP_FRACTION)
    # Warmup (NaN SMA) -> 0; SPY<SMA -> 0; otherwise 1 (window=3 closed form).
    assert captured["exposure"] == [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0]
    # Inclusive string-date mask keeps 2026-01-06..2026-01-13 business days.
    assert len(net_ret) == 6
    assert net_ret.index[0] == pd.Timestamp("2026-01-06", tz="UTC")
    assert net_ret.index[-1] == pd.Timestamp("2026-01-13", tz="UTC")
    assert list(cw.index) == list(net_ret.index)
    pd.testing.assert_frame_equal(close, before)


def test_eval_candidate_period_flat_spy_equals_sma_is_committed(monkeypatch):
    captured: dict = {}
    _install_eval_seams(monkeypatch, captured)
    idx = pd.bdate_range("2026-01-05", periods=5, tz="UTC")
    close = pd.DataFrame({"SPY": [100.0] * 5, "AAA": 50.0}, index=idx)
    cand._eval_candidate_period(close, list(close.columns), "2026-01-05", "2026-01-09", 3)
    # spy == sma is not "< sma", so committed after warmup.
    assert captured["exposure"] == [0.0, 0.0, 1.0, 1.0, 1.0]


def test_eval_candidate_period_intersection_trims_to_weights(monkeypatch):
    captured: dict = {}

    def fake_build_weights(close, lookback, skip, top_fraction):
        captured["bw_args"] = (lookback, skip, top_fraction)
        trimmed = close.index[2:-1]
        return pd.DataFrame({s: [0.0] * len(trimmed) for s in close.columns}, index=trimmed)

    def fake_apply_overlay(daily_ret, weights, exposure_factor=None):
        captured["exposure"] = exposure_factor
        return daily_ret["SPY"].copy(), weights.copy(), object()

    monkeypatch.setattr(cand, "build_weights", fake_build_weights)
    monkeypatch.setattr(cand, "_apply_overlay", fake_apply_overlay)
    idx = pd.bdate_range("2026-01-05", periods=6, tz="UTC")
    close = pd.DataFrame({"SPY": [100.0] * 6}, index=idx)
    net_ret, cw = cand._eval_candidate_period(close, ["SPY"], "2026-01-05", "2026-01-12", 2)
    assert list(net_ret.index) == list(idx[2:-1])
    assert list(cw.index) == list(idx[2:-1])
    assert len(captured["exposure"]) == 3


def test_run_walkforward_for_sma_delegation(monkeypatch):
    captured: dict = {}

    def fake_evaluate(symbols, start, end, config_fn, **kwargs):
        captured["eval_args"] = (symbols, start, end, kwargs)
        captured["config_fn"] = config_fn
        return pd.DataFrame({"x": [1]})

    def fake_summarize(wf_df):
        captured["summarized"] = wf_df
        return {"n_folds": 1}

    def fake_eval_period(close, symbols, start, end, spy_sma_window):
        return (f"ret:{spy_sma_window}", f"cw:{start}:{end}:{symbols}:{close}")

    monkeypatch.setattr(cand, "evaluate_walkforward", fake_evaluate)
    monkeypatch.setattr(cand, "summarize_walkforward", fake_summarize)
    monkeypatch.setattr(cand, "_eval_candidate_period", fake_eval_period)
    result = cand.run_walkforward_for_sma("CLOSE", 175)
    symbols, start, end, kwargs = captured["eval_args"]
    assert symbols == cand.SYMBOLS
    assert (start, end) == (cand.START_DATE, cand.END_DATE)
    assert kwargs == {
        "train_years": cand.WF_TRAIN_YEARS,
        "test_months": cand.WF_TEST_MONTHS,
        "step_months": cand.WF_STEP_MONTHS,
        "purge_days": cand.WF_PURGE_DAYS,
        "embargo_days": cand.WF_EMBARGO_DAYS,
    }
    assert captured["config_fn"](["SPY"], "2020-01-01", "2021-01-01") == (
        "ret:175",
        "cw:2020-01-01:2021-01-01:['SPY']:CLOSE",
    )
    assert result["summary"] == {"n_folds": 1}
    assert result["wf_df"].equals(captured["summarized"])


def _synthetic_payload(summary_overrides=None) -> dict:
    summary = {
        "n_folds": 48,
        "mean_test_sharpe": 1.23,
        "pct_positive_sharpe": 0.5,
        "mean_test_max_dd": -0.1,
        "total_test_trades": 100,
    }
    if summary_overrides:
        summary.update(summary_overrides)
    return {
        "candidate_id": cand.CANDIDATE_ID,
        "cycle": cand.CYCLE,
        "sma_new": cand.SMA_NEW,
        "sma_baseline_incumbent": cand.SPY_SMA_WINDOW,
        "summary": summary,
        "config": {"lookback": cand.LOOKBACK},
        "costs": {"total_bps": 3.0},
        "git_rev": "abc123",
        "date": "2026-01-01",
    }


def test_render_report_full_and_nan_branches():
    report = cand.render_report(_synthetic_payload())
    assert report.startswith(
        "# TSMomentum SMA-175 Candidate Eval (tsmomentum_sma175_candidate_eval, Cycle 918)"
    )
    assert "- SMA window (candidate): 175" in report
    assert "- Incumbent SMA window (run_cycle6): 200 (unchanged)" in report
    assert "- Folds: 48" in report
    assert "- Mean test Sharpe: 1.2300" in report
    assert "- % Positive Sharpe: 50.0%" in report
    assert "- Mean test max DD: -10.00%" in report
    assert "- Total test trades: 100" in report
    assert "- lookback: 226" in report
    assert "- total_bps: 3.0" in report
    assert "Git rev: abc123" in report
    assert "Date: 2026-01-01" in report

    nan_report = cand.render_report(
        _synthetic_payload(
            {
                "mean_test_sharpe": None,
                "pct_positive_sharpe": float("nan"),
                "mean_test_max_dd": float("nan"),
            }
        )
    )
    assert "- Mean test Sharpe: N/A" in nan_report
    assert "- % Positive Sharpe: N/A" in nan_report
    assert "- Mean test max DD: N/A" in nan_report


def test_render_report_missing_positive_share_fails_closed():
    payload = _synthetic_payload()
    del payload["summary"]["pct_positive_sharpe"]
    with pytest.raises(TypeError):
        cand.render_report(payload)


def test_run_candidate_eval_payload_and_tmp_report(tmp_path, monkeypatch):
    captured: dict = {}
    sentinel_close = object()
    sentinel_summary = {
        "n_folds": 48,
        "mean_test_sharpe": 1.23,
        "pct_positive_sharpe": 0.5,
        "mean_test_max_dd": -0.1,
        "total_test_trades": 100,
    }
    sentinel_wf = {"wf_df": pd.DataFrame({"x": [1]}), "summary": sentinel_summary}

    def fake_load(symbols):
        captured["load_symbols"] = symbols
        return sentinel_close

    def fake_walkforward(close, spy_sma_window):
        captured["wf_close"] = close
        captured["wf_window"] = spy_sma_window
        return sentinel_wf

    reports_dir = tmp_path / "reports"
    out_report = reports_dir / "tsmomentum_sma175_candidate_eval_001.md"
    monkeypatch.setattr(cand, "load_close_from_cache", fake_load)
    monkeypatch.setattr(cand, "run_walkforward_for_sma", fake_walkforward)
    monkeypatch.setattr(cand, "get_cost_params", lambda: (0.0001, 0.0002))
    monkeypatch.setattr(cand, "get_risk_free_rate", lambda: 0.02)
    monkeypatch.setattr(cand, "_git_hash", lambda: "deadbeef")
    monkeypatch.setattr(cand, "_today", lambda: "2026-01-01")
    monkeypatch.setattr(cand, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(cand, "OUT_REPORT", out_report)

    payload = cand.run_candidate_eval()
    assert captured["load_symbols"] == list(cand.SYMBOLS)
    assert captured["wf_close"] is sentinel_close
    assert captured["wf_window"] == 175
    assert payload["candidate_id"] == cand.CANDIDATE_ID
    assert payload["cycle"] == 918
    assert payload["sma_new"] == 175
    assert payload["sma_baseline_incumbent"] == 200
    assert payload["walkforward_sma175"] is sentinel_wf
    assert payload["summary"] == sentinel_summary
    assert payload["costs"]["commission_bps"] == pytest.approx(1.0)
    assert payload["costs"]["slippage_bps"] == pytest.approx(2.0)
    assert payload["costs"]["total_bps"] == pytest.approx(3.0)
    assert payload["costs"]["rf_annual"] == pytest.approx(0.02)
    assert payload["config"]["lookback"] == cand.LOOKBACK
    assert payload["config"]["skip"] == cand.SKIP
    assert payload["config"]["symbols"] == list(cand.SYMBOLS)
    assert payload["config"]["wf_purge_days"] == cand.WF_PURGE_DAYS
    assert payload["config"]["wf_embargo_days"] == cand.WF_EMBARGO_DAYS
    assert payload["git_rev"] == "deadbeef"
    assert payload["date"] == "2026-01-01"
    assert payload["report_path"] == str(out_report)
    assert out_report.exists()
    assert "Mean test Sharpe" in out_report.read_text()
    # Canonical report untouched by the tmp-redirected run.
    assert out_report.parent != REPO / "research" / "reports"


def test_main_prints_overall_and_returns_zero(monkeypatch, capsys):
    monkeypatch.setattr(
        cand,
        "run_candidate_eval",
        lambda: {
            "summary": {"n_folds": 48, "mean_test_sharpe": 1.23},
            "report_path": "/tmp/example-report.md",
        },
    )
    assert cand.main() == 0
    out = capsys.readouterr().out
    assert "OVERALL: PASS (folds=48, mean_sharpe=1.2300)" in out
    assert "REPORT: /tmp/example-report.md" in out
