"""Regression guards for the commodity relative-value feasibility screen (Cycle 951).

The screen tool documents its reproduction as::

    python research/commodity_relative_value_screen_001.py
    python -m pytest -q tests/test_commodity_relative_value_screen_001.py

This file supplies the test referenced by that command.  It pins:

1. the tool runs read-only and passes its own structural checks;
2. two runs render byte-identical stdout (determinism);
3. the committed report/experiment records are reproduced byte-identically by
   a fresh run (no stale documents);
4. ``data/`` and ``config/`` are unchanged by a ``--no-report`` run;
5. the frozen constants (universe, windows, rebalance, cost gate, data-gate
   deadline) match the committed record; and
6. the screen did not pre-register a candidate: with a positive net excess but
   a net Sharpe below 0.9, the documented decision is "exploratory signal at
   best", no hypothesis/config is written, and the decision label is recorded.

The tool is exercised with ``--no-report`` for the read-only/determinism
checks and with a snapshot/restore for the full-render reproduction check, so
the tracked tree is never left modified by the test run.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import commodity_relative_value_screen_001 as mod
from research.commodity_relative_value_screen_001 import (
    CANDIDATE_ID,
    DATA_GATE_DEADLINE,
    LOOKBACK_SESSIONS,
    MIN_FOLDS,
    REBALANCE,
    SIGNAL_LAG_SESSIONS,
    SKIP_SESSIONS,
    SYMBOLS,
    build_payload,
    render_experiment,
    render_report,
)

TOOL = "research/commodity_relative_value_screen_001.py"
OUT_REPORT = REPO_ROOT / "research" / "reports" / "commodity_relative_value_screen_001.md"
OUT_EXP = REPO_ROOT / "research" / "experiments" / "commodity_relative_value_screen_001.md"

# The Cycle 951 screen itself does not pre-register a candidate: with a
# positive net excess but a net Sharpe below 0.9, its documented decision is
# "exploratory signal at best" and no hypothesis/config is written by the
# screen cycle. Pre-registration for evaluation belongs to the next cycle
# (Cycle 952, `research/commodityrel_001_evaluation.py`) and is asserted
# there, not by this screen regression guard."


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(REPO_ROOT)): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, TOOL, *args],
        check=False,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def runs() -> dict:
    data_before = _tree_hashes(REPO_ROOT / "data")
    config_before = _tree_hashes(REPO_ROOT / "config")
    first = _run("--no-report")
    second = _run("--no-report")
    return {
        "first": first,
        "second": second,
        "data_before": data_before,
        "data_after": _tree_hashes(REPO_ROOT / "data"),
        "config_before": config_before,
        "config_after": _tree_hashes(REPO_ROOT / "config"),
    }


@pytest.fixture(scope="module")
def payload() -> dict:
    return build_payload()


def test_tool_runs_read_only_and_passes_its_own_checks(runs):
    proc = runs["first"]
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "CHECK|read_only_fingerprint|PASS" in proc.stdout
    assert "CHECK|data_gate|PASS" in proc.stdout
    assert "CHECK|single_configuration|PASS" in proc.stdout
    assert "CHECK|determinism_shape|PASS" in proc.stdout
    assert runs["data_before"] == runs["data_after"]
    assert runs["config_before"] == runs["config_after"]


def test_deterministic_stdout(runs):
    assert runs["first"].stdout == runs["second"].stdout


def test_committed_artifacts_are_reproducible_from_a_fresh_run(payload):
    committed_report = OUT_REPORT.read_bytes()
    committed_exp = OUT_EXP.read_bytes()
    try:
        proc = _run()
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh_report = OUT_REPORT.read_bytes()
        fresh_exp = OUT_EXP.read_bytes()
    finally:
        OUT_REPORT.write_bytes(committed_report)
        OUT_EXP.write_bytes(committed_exp)
    assert fresh_report == committed_report, (
        "the committed commodity_relative_value_screen_001 report is not "
        "reproduced byte-identically by a fresh run and must be regenerated "
        "and re-committed"
    )
    assert fresh_exp == committed_exp, (
        "the committed commodity_relative_value_screen_001 experiment record "
        "is not reproduced byte-identically by a fresh run and must be "
        "regenerated and re-committed"
    )
    # The in-memory renderer must also match: this catches a tool whose CLI
    # writes a different document than the render functions used by the test.
    assert render_report(payload).encode() == committed_report
    assert render_experiment(payload).encode() == committed_exp


def test_frozen_constants_match_the_committed_record(payload):
    assert mod.CANDIDATE_ID == CANDIDATE_ID
    assert tuple(mod.SYMBOLS) == tuple(SYMBOLS) == ("GLD", "DBC")
    assert mod.LOOKBACK_SESSIONS == LOOKBACK_SESSIONS == 252
    assert mod.SKIP_SESSIONS == SKIP_SESSIONS == 21
    assert mod.SIGNAL_LAG_SESSIONS == SIGNAL_LAG_SESSIONS == 1
    assert mod.REBALANCE == REBALANCE == "month_end"
    assert mod.MIN_FOLDS == MIN_FOLDS == 15
    assert mod.DATA_GATE_DEADLINE == DATA_GATE_DEADLINE == "2011-10-20"
    assert payload["candidate_id"] == CANDIDATE_ID
    assert payload["symbols"] == ["GLD", "DBC"]
    assert payload["lookback_sessions"] == 252
    assert payload["skip_sessions"] == 21
    assert payload["signal_lag_sessions"] == 1
    assert payload["rebalance"] == "month_end"
    assert payload["data_gate_deadline"] == "2011-10-20"
    assert payload["min_folds"] == 15
    assert payload["panel_rows"] == 5201
    assert payload["first"] == "2006-02-06"
    assert payload["investable_first"] == "2006-03-01"
    assert payload["round_trip_bps"] == pytest.approx(3.0, abs=1e-9)
    assert payload["risk_free_annual"] == 0.02


def test_screen_does_not_pre_register_a_candidate(payload):
    # Positive net excess but net Sharpe below the 0.9 promotion floor: the
    # screen's documented decision is "exploratory signal at best", so no
    # hypothesis or frozen config may be written by this cycle.
    assert payload["excess_net_annual"] > 0.0
    assert payload["net_sharpe"] < 0.9
    report = render_report(payload)
    experiment = render_experiment(payload)
    assert "exploratory signal at best" in report
    assert "no candidate promoted" in report
    assert "exploratory signal at best" in experiment
    assert "no candidate promoted" in experiment
    # The screen itself writes no hypothesis/config; Cycle 952 owns
    # pre-registration for evaluation (research/commodityrel_001_evaluation.py)
    # and asserts it there, not in this screen regression guard.


def test_committed_metrics_match_a_fresh_measurement(payload):
    # Freeze the measured values from the committed record so a silent change
    # in the frozen rule or the cached data fails this guard loudly.
    assert payload["excess_net_annual"] == pytest.approx(0.01264097, abs=1e-8)
    assert payload["net_sharpe"] == pytest.approx(0.296158, abs=1e-6)
    assert payload["turnover_units_per_year"] == pytest.approx(2.916104, abs=1e-6)
    assert payload["cost_drag_annual"] == pytest.approx(0.000874831, abs=1e-9)
    # The reported drag must be the simple annualized cost, not the gross/net
    # annualized difference; a 252x inflation here would signal the old bug.
    assert 0.0008 < payload["cost_drag_annual"] < 0.00095
    assert payload["switches"] == 30
    assert payload["rebalances"] == 248
    assert payload["relative_spread_vol_annual"] == pytest.approx(0.21554959, abs=1e-8)