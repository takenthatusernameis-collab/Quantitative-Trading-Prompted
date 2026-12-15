"""Regression tests for the read-only rolling 63d gate evidence refresh.

The refresh tool (``research/rolling_63d_gate_refresh.py``) publishes the
rolling 63d Sharpe / max-drawdown evidence and the gap to the promotion
thresholds.  These tests pin the invariants that make that evidence
trustworthy:

* the tool runs standalone from the repository root and never mutates the
  committed state or the raw cache,
* the canonical full-period Sharpe it publishes (1.748401) is re-derivable
  from the committed record alone,
* its independent recomputation of the four numeric gates agrees with the
  production code in ``src/`` to the last bit, and
* the empirical base rate of the rolling 63d Sharpe gate that it publishes
  (287 of 387 windows pass) is reproducible from the committed record.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.rolling_63d_gate_refresh as refresh
from src.evaluation.sharpe import backtest_sharpe_ratio, sharpe_ratio
from src.evaluation.utils import max_drawdown
from src.simulation.evaluation import _compute_rolling_metrics

STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"

# The committed record this tool was written against.  If the record is
# extended, the pinned values are re-derived and checked against the
# record that is actually on disk instead of against stale constants.
REFERENCE_SESSIONS = 449
REFERENCE_CANONICAL_SHARPE = 1.748401
REFERENCE_PASSING_WINDOWS = 287
REFERENCE_WINDOWS = 387


def _state() -> dict:
    with open(STATE_PATH) as fh:
        return yaml.safe_load(fh) or {}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_tool_runs_standalone_and_is_read_only():
    before = _sha256(STATE_PATH)
    proc = subprocess.run(
        [sys.executable, "research/rolling_63d_gate_refresh.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "state file and raw cache byte-identical before/after" in proc.stdout
    assert _sha256(STATE_PATH) == before


def test_canonical_full_period_sharpe_is_re_derivable():
    state = _state()
    returns = np.asarray(state["cumulative_returns"], dtype=float)
    value = sharpe_ratio(returns)
    if len(returns) == REFERENCE_SESSIONS:
        assert abs(value - REFERENCE_CANONICAL_SHARPE) < 5e-7
    # the published value must always be the canonical convention applied to
    # the committed record, whatever the record length is
    assert value == pytest.approx(refresh.sharpe_ratio(returns), abs=0.0)


def test_independent_recomputation_matches_production_code():
    state = _state()
    returns = [float(r) for r in state["cumulative_returns"]]
    dates = [str(d) for d in state["cumulative_dates"]]

    production = _compute_rolling_metrics(returns, dates, window=refresh.WINDOW)
    assert refresh.window_max_drawdown(np.asarray(returns[-refresh.WINDOW:])) == pytest.approx(
        production["rolling_max_dd"], abs=1e-15
    )
    assert sharpe_ratio(returns[-refresh.WINDOW:]) == pytest.approx(
        production["rolling_sharpe"], abs=1e-15
    )
    assert refresh.full_max_drawdown(np.asarray(returns)) == pytest.approx(
        max_drawdown(pd.Series(returns)), abs=1e-12
    )


def test_rolling_window_base_rate_is_reproducible():
    state = _state()
    returns = np.asarray(state["cumulative_returns"], dtype=float)
    window = refresh.WINDOW
    roll = np.array(
        [sharpe_ratio(returns[i - window + 1: i + 1]) for i in range(window - 1, len(returns))]
    )
    passes = roll >= 0.9
    if len(returns) == REFERENCE_SESSIONS:
        assert len(roll) == REFERENCE_WINDOWS
        assert int(passes.sum()) == REFERENCE_PASSING_WINDOWS
    # the currently published window must be the last one of the series
    assert sharpe_ratio(returns[-window:]) == pytest.approx(roll[-1], abs=0.0)


def test_failing_runs_and_recovery_lags():
    # three failing windows, one passing, one trailing failing window
    passes = np.array([False, False, False, True, False])
    assert refresh.failing_runs(passes) == [3, 1]
    # for every failing window, the number of windows until the next pass
    # (the trailing failing window has no next pass and is not counted)
    assert refresh.recovery_lags(passes) == [3, 2, 1]
    # no failing window at all
    assert refresh.failing_runs(np.array([True, True])) == []
    assert refresh.recovery_lags(np.array([True, True])) == []


def test_thresholds_come_from_the_committed_gate_table():
    table = refresh.load_gate_table()
    thresholds = {g["name"]: g for g in table["gates"]}
    assert thresholds["rolling_63d_sharpe"]["threshold"] == 0.9
    assert thresholds["max_drawdown"]["threshold"] == -0.15
    assert thresholds["rolling_63d_max_dd"]["threshold"] == -0.15
    assert thresholds["psr"]["threshold"] == 0.95


def test_frozen_constants_and_canonical_paths_are_pinned():
    assert refresh.WINDOW == 63
    assert refresh.ANNUAL == 252
    assert refresh.REFERENCE_SESSIONS == REFERENCE_SESSIONS == 449
    assert refresh.CANONICAL_FULL_SHARPE_REFERENCE == REFERENCE_CANONICAL_SHARPE == 1.748401
    assert refresh.BACKTEST_BASELINE_SHARPE == 1.4178
    assert refresh.Z_95 == pytest.approx(1.6448536269514722, abs=0.0)
    assert refresh.REPO_ROOT == ROOT
    assert refresh.STATE_PATH == STATE_PATH
    assert refresh.CONFIG_PATH == ROOT / "config" / "paper_trading_config.yaml"
    assert refresh.GATES_PATH == ROOT / "config" / "promotion_gates.yaml"
    assert refresh.RAW_DIR == ROOT / "data" / "raw"


def test_sha256_file_known_vectors_and_missing_file(tmp_path):
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    abc = tmp_path / "abc.bin"
    abc.write_bytes(b"abc")
    assert refresh.sha256_file(empty) == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    assert refresh.sha256_file(abc) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    with pytest.raises(FileNotFoundError):
        refresh.sha256_file(tmp_path / "missing.bin")


def test_fingerprint_scopes_state_and_top_level_parquet_only(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    nested = raw_dir / "nested"
    nested.mkdir(parents=True)
    state_path = tmp_path / "state.yaml"
    state_path.write_text("sessions: 1\n")
    (raw_dir / "b.parquet").write_bytes(b"b")
    (raw_dir / "a.parquet").write_bytes(b"a")
    (raw_dir / "ignore.txt").write_bytes(b"x")
    (nested / "c.parquet").write_bytes(b"c")
    monkeypatch.setattr(refresh, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(refresh, "STATE_PATH", state_path)
    monkeypatch.setattr(refresh, "RAW_DIR", raw_dir)
    result = refresh.fingerprint()
    assert list(result) == ["state.yaml", "raw/a.parquet", "raw/b.parquet"]
    assert result["state.yaml"] == refresh.sha256_file(state_path)
    assert result["raw/a.parquet"] == refresh.sha256_file(raw_dir / "a.parquet")
    assert result["raw/b.parquet"] == refresh.sha256_file(raw_dir / "b.parquet")


def test_fingerprint_empty_raw_dir_and_missing_state_fail_closed(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    state_path = tmp_path / "state.yaml"
    state_path.write_text("sessions: 0\n")
    monkeypatch.setattr(refresh, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(refresh, "STATE_PATH", state_path)
    monkeypatch.setattr(refresh, "RAW_DIR", raw_dir)
    assert refresh.fingerprint() == {"state.yaml": refresh.sha256_file(state_path)}
    state_path.unlink()
    with pytest.raises(FileNotFoundError):
        refresh.fingerprint()


def test_load_state_and_gate_table_tmp_roundtrip_and_empty(tmp_path, monkeypatch):
    state_path = tmp_path / "state.yaml"
    state_path.write_text(yaml.safe_dump({"cumulative_returns": [0.01, -0.02]}))
    gates_path = tmp_path / "gates.yaml"
    gates_path.write_text(yaml.safe_dump({"gates": [{"name": "psr", "threshold": 0.95}]}))
    monkeypatch.setattr(refresh, "STATE_PATH", state_path)
    monkeypatch.setattr(refresh, "GATES_PATH", gates_path)
    assert refresh.load_state() == {"cumulative_returns": [0.01, -0.02]}
    assert refresh.load_gate_table() == {"gates": [{"name": "psr", "threshold": 0.95}]}
    state_path.write_text("")
    gates_path.write_text("null\n")
    assert refresh.load_state() == {}
    assert refresh.load_gate_table() == {}
    state_path.unlink()
    with pytest.raises(FileNotFoundError):
        refresh.load_state()


def test_window_max_drawdown_closed_forms_and_input_unmutated():
    # cumprod [1.1, 0.88, 0.924]; worst is 0.88/1.1 - 1 = -0.2
    window = np.array([0.1, -0.2, 0.05])
    original = window.copy()
    assert refresh.window_max_drawdown(window) == pytest.approx(-0.2, abs=1e-15)
    assert np.array_equal(window, original)
    assert refresh.window_max_drawdown(np.array([0.01, 0.02, 0.03])) == 0.0
    assert refresh.window_max_drawdown(np.array([0.0, 0.0, 0.0])) == 0.0
    # a single negative session is its own running peak, so drawdown is 0
    # (the window-internal peak convention, not a full-record anchor)
    assert refresh.window_max_drawdown(np.array([-0.1])) == 0.0
    # cumprod [0.9, 0.81]; worst is 0.81/0.9 - 1 = -0.1, not -0.19
    assert refresh.window_max_drawdown(np.array([-0.1, -0.1])) == pytest.approx(-0.1, abs=1e-15)


def test_full_max_drawdown_closed_forms_and_window_equivalence():
    returns = np.array([0.1, -0.2, 0.05, -0.1])
    assert refresh.full_max_drawdown(returns) == pytest.approx(-0.244, abs=1e-15)
    assert refresh.full_max_drawdown(returns) == refresh.window_max_drawdown(returns)
    assert refresh.full_max_drawdown(np.array([0.05, 0.05])) == 0.0
    assert refresh.full_max_drawdown(np.array([-0.5, 0.0])) == 0.0
    flat = np.array([0.0, 0.0])
    assert refresh.full_max_drawdown(flat) == refresh.window_max_drawdown(flat) == 0.0


def test_drawdown_helpers_reject_empty_input():
    with pytest.raises(ValueError):
        refresh.window_max_drawdown(np.array([]))
    with pytest.raises(ValueError):
        refresh.full_max_drawdown(np.array([]))


def test_failing_runs_boundaries():
    assert refresh.failing_runs(np.array([], dtype=bool)) == []
    assert refresh.failing_runs(np.array([True])) == []
    assert refresh.failing_runs(np.array([False])) == [1]
    assert refresh.failing_runs(np.array([False, False, False])) == [3]
    assert refresh.failing_runs(np.array([True, False, False, True])) == [2]
    assert refresh.failing_runs(np.array([False, True, False, False, True, False])) == [1, 2, 1]
    assert refresh.failing_runs([False, False, True, False]) == [2, 1]


def test_recovery_lags_boundaries_and_trailing_exclusion():
    assert refresh.recovery_lags(np.array([], dtype=bool)) == []
    assert refresh.recovery_lags(np.array([True, True])) == []
    # trailing failing windows have no next pass and are never counted
    assert refresh.recovery_lags(np.array([False, False])) == []
    assert refresh.recovery_lags(np.array([False])) == []
    assert refresh.recovery_lags(np.array([False, True])) == [1]
    assert refresh.recovery_lags(np.array([False, False, True, False, True, False])) == [2, 1, 1]
    assert refresh.recovery_lags([True, False, False, False, True]) == [3, 2, 1]


def test_sharpe_ratio_delegatee_degenerate_and_closed_form_contract():
    assert refresh.sharpe_ratio(np.array([])) == 0.0
    assert refresh.sharpe_ratio(np.array([0.01])) == 0.0
    assert refresh.sharpe_ratio(np.array([0.01, 0.01, 0.01])) == 0.0
    returns = np.array([0.0, 0.02])
    expected = 0.01 * 252 / (float(np.std(returns, ddof=1)) * np.sqrt(252))
    assert refresh.sharpe_ratio(returns) == pytest.approx(expected, abs=1e-15)
    negative = np.array([-0.02, 0.0])
    assert refresh.sharpe_ratio(negative) == pytest.approx(-expected, abs=1e-15)


def test_sharpe_ratio_constant_nonzero_series_has_no_dispersion():
    # Exactly-constant nonzero series: floating-point std is tiny but > 0
    # (e.g. [0.01]*63 -> std ~1.7e-18), so the vol<=0 guard alone yields a
    # spurious ~1e17 Sharpe. The ptp==0 guard returns the documented 0.0.
    for sample in ([0.0] * 63, [0.01] * 63, [0.005] * 100, [-0.01] * 63):
        assert sharpe_ratio(sample) == 0.0
        assert backtest_sharpe_ratio(sample) == 0.0
    nonconstant = np.array([0.01, 0.011] * 31)
    expected = float(nonconstant.mean()) * 252 / (
        float(np.std(nonconstant, ddof=1)) * np.sqrt(252)
    )
    assert sharpe_ratio(nonconstant) == pytest.approx(expected, rel=1e-12)


def test_reference_sample_sharpe_pin_from_committed_record():
    state = _state()
    returns = np.asarray(state["cumulative_returns"], dtype=float)
    if len(returns) >= REFERENCE_SESSIONS:
        value = sharpe_ratio(returns[:REFERENCE_SESSIONS])
        assert abs(value - REFERENCE_CANONICAL_SHARPE) < 5e-7
        assert value == pytest.approx(
            refresh.sharpe_ratio(returns[:REFERENCE_SESSIONS]), abs=0.0
        )
