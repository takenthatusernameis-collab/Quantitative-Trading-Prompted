"""The paper book's zero-return/zero-position sessions are regime cash.

`tsmomentum_spytrend_001` applies an SPY 200-day SMA regime filter with
`exposure_below: 0.0` and `exposure_above: 1.0`
(config/simulation_candidate_001.yaml). A session with no open positions must
therefore be a cash session with zero regime exposure, not a stale-price or
flat-data artifact. This pins that structural invariant on the committed paper
record so the long zero-return tail cannot be misread as a data outage or a
silent strategy freeze.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"


def _load_run_history() -> list[dict]:
    assert STATE_PATH.exists(), f"missing committed paper state: {STATE_PATH}"
    with open(STATE_PATH) as fh:
        state = yaml.safe_load(fh)
    run_history = state.get("run_history") or []
    assert run_history, "committed paper state has an empty run_history"
    return run_history


def test_zero_position_sessions_are_regime_cash():
    """n_positions == 0 implies the regime filter is in cash (exposure 0)."""
    flat = [e for e in _load_run_history() if e["n_positions"] == 0]
    assert flat, "expected the committed record to contain flat sessions"
    unexplained = [e for e in flat if float(e["regime_exposure"]) != 0.0]
    assert not unexplained, (
        "sessions with zero positions but nonzero regime exposure are not "
        f"explained as intentional cash; first offenders: {unexplained[:5]}"
    )


def test_zero_return_sessions_have_no_open_positions():
    """A zero-return session with open positions would signal flat prices or a data gap.

    The committed record's zero-return tail is the regime filter sitting in
    cash (SPY below its 200-day SMA), so it must not contain open positions.
    If a future extension adds such a session, it is a flat-price/data-gap
    signal to investigate, not an intentional cash day.
    """
    suspicious = [
        e
        for e in _load_run_history()
        if float(e["daily_return"]) == 0.0 and int(e["n_positions"]) > 0
    ]
    assert not suspicious, (
        "zero-return sessions with open positions would indicate flat prices "
        f"or a data gap; first offenders: {suspicious[:5]}"
    )