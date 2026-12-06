"""Guards for the 2026-11-02 paper-trading artifact repair (cycle 868).

``research/repair_missing_paper_trading_artifacts_868.py`` reconstructs the
``risk_state_20261102`` artifact whose ``drawdown`` field must be the *session
running* maximum drawdown of the record NAV series up to and including
2026-11-02 -- the same quantity
``research/paper_trading_artifact_reconciliation_audit.py`` re-derives -- and
NOT the all-time ``state.max_drawdown`` (which is deeper, because later
sessions draw down further). The original repair used the all-time value and
produced the one defect now pinned in the audit's ``KNOWN_DEFECTS`` registry
(observed ``-0.06562469374042057`` vs expected ``-0.049857401112321176``).

The repair script had no test coverage, so a regression back to
``state.max_drawdown`` would silently reintroduce that attested defect. These
tests pin the drawdown reconstruction both on a synthetic series (data
independent, proves the algorithm) and against the committed state (proves the
exact repaired value).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research import repair_missing_paper_trading_artifacts_868 as repair

STATE_PATH = REPO / "data" / "processed" / "paper_trading_state.yaml"

# The value the live path / audit expects for 2026-11-02, and the stale
# all-time value the original buggy repair wrote (kept as the non-vacuity
# target so a revert to state.max_drawdown fails this test).
EXPECTED_RUNNING_DD = -0.049857401112321176
STALE_ALLTIME_DD = -0.06562469374042057


def _running_drawdown(navs: list[float]) -> np.ndarray:
    series = np.asarray(navs, dtype=float)
    peak = np.maximum.accumulate(series)
    return np.minimum.accumulate(np.minimum(series / peak - 1.0, 0.0))


def _state_with_navs(navs: list[float], target_idx: int) -> dict:
    run_history = []
    for i, nav in enumerate(navs):
        row = {
            "date": repair.TARGET_DATE if i == target_idx else f"2026-10-{i + 1:02d}",
            "nav": nav,
            "vol_scale": 1.0,
            "dd_scale": 1.0,
            "regime_exposure": 0.5,
        }
        run_history.append(row)
    return {"run_history": run_history}


def test_reconstruct_drawdown_is_running_max_not_all_time():
    """On a synthetic series the deeper drawdown is *after* the target date.

    NAV: [100, 120, 90, 130, 80] with the target at index 2 (nav 90).
    Running max drawdown up to the target is 90/120 - 1 = -0.25; the all-time
    maximum drawdown (at index 4, 80/130 - 1) is deeper. The reconstruction
    must return the running value, not the all-time one.
    """
    navs = [100.0, 120.0, 90.0, 130.0, 80.0]
    target_idx = 2
    state = _state_with_navs(navs, target_idx)

    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    running = float(_running_drawdown(navs[: target_idx + 1])[-1])
    alltime = float(np.min(_running_drawdown(navs)))

    assert dd == pytest.approx(running)
    assert dd != pytest.approx(alltime), (
        "reconstruct() returned the all-time max drawdown; it must use the "
        "session running max drawdown"
    )


def test_reconstruct_drawdown_on_committed_state_matches_expected():
    """Against the real committed state the repair yields the expected value."""
    state = yaml.safe_load(STATE_PATH.read_text())
    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    assert dd == pytest.approx(EXPECTED_RUNNING_DD)
    assert dd != pytest.approx(STALE_ALLTIME_DD), (
        "reconstruct() reproduced the stale all-time drawdown; a regression to "
        "state.max_drawdown would reintroduce the attested 2026-11-02 defect"
    )


def test_reconstruct_drawdown_matches_audit_running_drawdown():
    """The repair's drawdown equals the audit's independent re-derivation."""
    state = yaml.safe_load(STATE_PATH.read_text())
    navs = [float(e["nav"]) for e in state["run_history"]]
    target_idx = next(
        i for i, e in enumerate(state["run_history"]) if e["date"] == repair.TARGET_DATE
    )
    audit_running = float(_running_drawdown(navs[: target_idx + 1])[-1])

    frames = repair.reconstruct(state, {"SPY": 0.0})
    dd = float(frames["risk_state"]["drawdown"].iloc[0])

    assert dd == pytest.approx(audit_running)


def test_reconstruct_risk_state_schema_unchanged():
    """The reconstructed risk_state row keeps the live-path schema/values."""
    state = yaml.safe_load(STATE_PATH.read_text())
    row = next(e for e in state["run_history"] if e["date"] == repair.TARGET_DATE)
    frames = repair.reconstruct(state, {"SPY": 0.0})
    rec = frames["risk_state"].iloc[0]

    assert str(rec["date"]) == repair.TARGET_DATE
    assert float(rec["vol_scale"]) == pytest.approx(float(row["vol_scale"]))
    assert float(rec["dd_scale"]) == pytest.approx(float(row["dd_scale"]))
    assert float(rec["exposure"]) == pytest.approx(
        float(row["vol_scale"]) * float(row["regime_exposure"])
    )