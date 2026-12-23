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

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"

REQUIRED_KEYS = {
    "date",
    "nav",
    "daily_return",
    "daily_pnl",
    "turnover",
    "vol_scale",
    "dd_scale",
    "regime_exposure",
    "n_positions",
}


def _load_run_history() -> list[dict]:
    assert STATE_PATH.exists(), f"missing committed paper state: {STATE_PATH}"
    with open(STATE_PATH) as fh:
        state = yaml.safe_load(fh)
    run_history = state.get("run_history") or []
    assert run_history, "committed paper state has an empty run_history"
    return run_history


def _load_state() -> dict:
    assert STATE_PATH.exists(), f"missing committed paper state: {STATE_PATH}"
    with open(STATE_PATH) as fh:
        return yaml.safe_load(fh)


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


def test_entry_has_all_required_keys():
    """Every run_history entry carries the full required key set."""
    for entry in _load_run_history():
        missing = REQUIRED_KEYS - set(entry)
        assert not missing, f"entry missing required keys: {missing}"


def test_regime_exposure_is_binary():
    """regime_exposure is always 0.0 (cash) or 1.0 (invested)."""
    for entry in _load_run_history():
        assert float(entry["regime_exposure"]) in (0.0, 1.0), entry


def test_n_positions_non_negative():
    """n_positions is never negative."""
    for entry in _load_run_history():
        assert int(entry["n_positions"]) >= 0, entry


def test_dates_strictly_increasing():
    """run_history dates are strictly increasing with no duplicates."""
    dates = [str(e["date"]) for e in _load_run_history()]
    assert dates == sorted(dates), "run_history dates are not sorted"
    assert len(dates) == len(set(dates)), "run_history contains duplicate dates"


def test_last_run_date_matches_final_entry():
    """The committed last_run_date equals the final run_history entry's date."""
    state = _load_state()
    history = state.get("run_history") or []
    assert history, "run_history is empty"
    assert str(state["last_run_date"]) == str(history[-1]["date"]), (
        f"last_run_date {state['last_run_date']} != final entry date "
        f"{history[-1]['date']}"
    )


def test_daily_pnl_matches_return_and_nav():
    """daily_pnl is consistent with nav and daily_return (prev_nav = nav / (1+r))."""
    for entry in _load_run_history():
        nav = float(entry["nav"])
        ret = float(entry["daily_return"])
        pnl = float(entry["daily_pnl"])
        prev_nav = nav / (1.0 + ret)
        assert pnl == pytest.approx(nav - prev_nav, rel=1e-6), entry


def test_zero_return_implies_cash_regime():
    """A zero daily return is always paired with zero regime exposure (cash)."""
    for entry in _load_run_history():
        if float(entry["daily_return"]) == 0.0:
            assert float(entry["regime_exposure"]) == 0.0, entry


def test_flat_tail_is_contiguous_suffix():
    """Zero-return sessions, if any at the tail, form a contiguous suffix."""
    returns = [float(e["daily_return"]) for e in _load_run_history()]
    last_nonzero = None
    for i in range(len(returns) - 1, -1, -1):
        if returns[i] != 0.0:
            last_nonzero = i
            break
    if last_nonzero is None:
        return
    tail = returns[last_nonzero + 1 :]
    assert all(r == 0.0 for r in tail), (
        f"non-zero return appears after the zero-return tail: {tail[:5]}"
    )


def test_nav_positive_and_returns_finite():
    """nav is always positive and daily_return is always finite."""
    import math

    for entry in _load_run_history():
        assert float(entry["nav"]) > 0.0, entry
        assert math.isfinite(float(entry["daily_return"])), entry


def test_turnover_non_negative():
    """turnover is never negative."""
    for entry in _load_run_history():
        assert float(entry["turnover"]) >= 0.0, entry


def test_vol_scale_in_unit_interval():
    """vol_scale is always a fraction of gross exposure in [0, 1]."""
    for entry in _load_run_history():
        vs = float(entry["vol_scale"])
        assert 0.0 <= vs <= 1.0, entry


def test_dd_scale_in_unit_interval():
    """dd_scale is always a fraction of gross exposure in [0, 1]."""
    for entry in _load_run_history():
        ds = float(entry["dd_scale"])
        assert 0.0 <= ds <= 1.0, entry


def test_invested_sessions_have_positive_positions():
    """A session with nonzero regime exposure must carry open positions."""
    for entry in _load_run_history():
        if float(entry["regime_exposure"]) == 1.0:
            assert int(entry["n_positions"]) > 0, entry


def test_current_nav_matches_final_entry():
    """Top-level current_nav equals the final run_history nav."""
    state = _load_state()
    history = state.get("run_history") or []
    assert history
    assert float(state["current_nav"]) == pytest.approx(float(history[-1]["nav"]), rel=1e-12)


def test_peak_nav_at_least_current_nav():
    """peak_nav never falls below current_nav."""
    state = _load_state()
    assert float(state["peak_nav"]) >= float(state["current_nav"])
