import hashlib
import json
import sys
from datetime import UTC, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.extend_paper_trading_state as ext
from research.extend_paper_trading_state import (
    complete_session_view,
    run_extension,
    session_is_complete,
)
from src.simulation.paper_trading import PaperTradingState

TZ = ZoneInfo("America/New_York")
SYMBOLS = ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]


# ---------------------------------------------------------------------------
# Session-completeness guard
# ---------------------------------------------------------------------------


def test_session_guard():
    # completed: now next day
    now = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)
    assert session_is_complete("2026-10-17", now) is True
    # open session: same day before close+1
    now2 = datetime(2026, 10, 17, 15, 0, tzinfo=UTC)  # 11am ET
    assert session_is_complete("2026-10-17", now2) is False
    # after close+1 same day
    now3 = datetime(2026, 10, 17, 22, 0, tzinfo=UTC)  # 6pm ET
    assert session_is_complete("2026-10-17", now3) is True


def test_session_guard_uses_configured_close_hour():
    # 15:30 ET (19:30 UTC): complete under a 14:00 close, not under 16:00.
    now = datetime(2026, 10, 17, 19, 30, tzinfo=UTC)
    assert session_is_complete("2026-10-17", now, close_hour=14) is True
    assert session_is_complete("2026-10-17", now, close_hour=16) is False


# ---------------------------------------------------------------------------
# Incomplete-bar exclusion
# ---------------------------------------------------------------------------


def _market_frame(dates, symbols=SYMBOLS):
    """Synthetic universe frame with (Open, High, Low, Close, Volume) columns."""
    index = pd.DatetimeIndex([pd.Timestamp(d, tz="UTC") for d in dates], name="Date")
    cols = pd.MultiIndex.from_product(
        [["Open", "High", "Low", "Close", "Volume"], list(symbols)]
    )
    data = _constant_rows(index, cols)
    return pd.DataFrame(data, index=index, columns=cols)


def _constant_rows(index, cols):
    n = len(index)
    base = {
        "Open": 100.0,
        "High": 101.0,
        "Low": 99.0,
        "Close": 100.5,
        "Volume": 1_000_000.0,
    }
    out = {}
    for field, _sym in cols:
        out[field] = [base[field]] * n
    return out


def test_complete_session_view_drops_in_progress_bar():
    frame = _market_frame(["2026-10-16", "2026-10-19", "2026-10-20"])
    # 2026-10-19 10:30 ET -> the 10-19 session is still open.
    now = datetime(2026, 10, 19, 14, 30, tzinfo=UTC)
    view = complete_session_view(frame, now, close_hour=16, tz=TZ)
    kept = [pd.Timestamp(t).strftime("%Y-%m-%d") for t in view.index.unique()]
    assert kept == ["2026-10-16"]
    # after the close, the 10-19 session becomes usable
    now2 = datetime(2026, 10, 19, 22, 30, tzinfo=UTC)
    view2 = complete_session_view(frame, now2, close_hour=16, tz=TZ)
    kept2 = [pd.Timestamp(t).strftime("%Y-%m-%d") for t in view2.index.unique()]
    assert kept2 == ["2026-10-16", "2026-10-19"]


# ---------------------------------------------------------------------------
# Extension control flow (offline, no network, canonical state untouched)
# ---------------------------------------------------------------------------


def _write_state(path: Path, last_run_date: str = "2026-10-16") -> Path:
    state = {
        "last_run_date": last_run_date,
        "current_positions": {"SPY": 0.5},
        "cumulative_returns": [0.001, -0.002],
        "cumulative_pnl": [100.0, -200.0],
        "cumulative_dates": ["2026-10-15", "2026-10-16"],
        "peak_nav": 100000.0,
        "current_nav": 99900.0,
        "max_drawdown": -0.001,
        "drift_flags": {},
        "run_history": [
            {"date": "2026-10-15", "nav": 100100.0, "daily_return": 0.001,
             "daily_pnl": 100.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
            {"date": "2026-10-16", "nav": 99900.0, "daily_return": -0.002,
             "daily_pnl": -200.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
        ],
        "previous_regime_exposure": 1.0,
    }
    path.write_text(yaml.safe_dump(state, sort_keys=False))
    return path


def _write_state_two_sessions(path: Path, last_run_date: str, prior_date: str) -> Path:
    """State whose last processed session is ``last_run_date``.

    Used by the feed-hole fail-closed tests so the prior session is explicit
    and the fixture stays internally consistent.
    """
    state = {
        "last_run_date": last_run_date,
        "current_positions": {"SPY": 0.5},
        "cumulative_returns": [0.001, -0.002],
        "cumulative_pnl": [100.0, -200.0],
        "cumulative_dates": [prior_date, last_run_date],
        "peak_nav": 100000.0,
        "current_nav": 99900.0,
        "max_drawdown": -0.001,
        "drift_flags": {},
        "run_history": [
            {"date": prior_date, "nav": 100100.0, "daily_return": 0.001,
             "daily_pnl": 100.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
            {"date": last_run_date, "nav": 99900.0, "daily_return": -0.002,
             "daily_pnl": -200.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
        ],
        "previous_regime_exposure": 1.0,
    }
    path.write_text(yaml.safe_dump(state, sort_keys=False))
    return path


def _stub_fetch(frame: pd.DataFrame):
    """Mimic yfinance's exclusive end date semantics."""
    def fetch(end_date: str) -> pd.DataFrame:
        end = pd.Timestamp(end_date, tz="UTC")
        return frame.loc[frame.index < end]
    return fetch


def _stub_update(monkeypatch, target_date: str):
    """Replace the simulation update with a deterministic state transition."""
    calls = []

    def fake_update(config, state, market_data=None):
        calls.append(market_data)
        latest = pd.Timestamp(market_data.index.max()).strftime("%Y-%m-%d")
        state.last_run_date = latest
        state.cumulative_returns.append(0.001)
        state.cumulative_pnl.append(state.current_nav * 0.001)
        state.cumulative_dates.append(latest)
        state.current_nav = state.current_nav * 1.001
        state.run_history.append(
            {
                "date": latest, "nav": state.current_nav, "daily_return": 0.001,
                "daily_pnl": state.current_nav * 0.001, "turnover": 0.1,
                "vol_scale": 1.0, "dd_scale": 1.0, "regime_exposure": 1.0,
                "n_positions": 3,
            }
        )
        return state, {}

    monkeypatch.setattr(ext, "run_daily_paper_update", fake_update)
    monkeypatch.setattr(ext, "generate_paper_report", lambda state, config: "")
    return calls


def _config(tmp_path):
    cfg = ext.PaperTradingConfig.from_paper_config_yaml(
        ROOT / "config" / "paper_trading_config.yaml"
    )
    cfg.report_path = str(tmp_path / "report.md")
    # The extension path writes a provider-price attestation into output_dir on
    # every successful extend. Point it at tmp_path so the committed data tree
    # stays clean when the suite runs (regression: the digest write landed in
    # data/processed/paper_trading/ before this was redirected).
    cfg.output_dir = str(tmp_path / "paper_trading")
    return cfg


def test_extension_is_noop_without_completed_session(tmp_path, monkeypatch):
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    frame = _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])
    # 2026-10-19 10:30 ET -> the next session has not closed yet.
    now = datetime(2026, 10, 19, 14, 30, tzinfo=UTC)
    calls = _stub_update(monkeypatch, "2026-10-19")

    result = run_extension(
        _config(tmp_path), state_path, now, _stub_fetch(frame),
        close_hour=16, tz=TZ,
    )
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert calls == []
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_dry_run_reports_target_without_writing(tmp_path, monkeypatch):
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    frame = _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])
    # 2026-10-19 18:30 ET -> the 10-19 session has closed.
    now = datetime(2026, 10, 19, 22, 30, tzinfo=UTC)
    calls = _stub_update(monkeypatch, "2026-10-19")

    result = run_extension(
        _config(tmp_path), state_path, now, _stub_fetch(frame),
        dry_run=True, close_hour=16, tz=TZ,
    )
    assert result["target"] == "2026-10-19"
    assert result["state_writes"] == 0
    assert calls == []
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_extension_writes_once_and_is_idempotent(tmp_path, monkeypatch):
    state_path = _write_state(tmp_path / "state.yaml")
    frame = _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])
    now = datetime(2026, 10, 19, 22, 30, tzinfo=UTC)
    calls = _stub_update(monkeypatch, "2026-10-19")
    config = _config(tmp_path)

    result = run_extension(
        config, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ
    )
    assert result["target"] == "2026-10-19"
    assert result["sessions_extended"] == 1
    assert result["state_writes"] == 1
    assert result["nav_after"] > result["nav_before"]
    assert len(calls) == 1
    # the market slice handed to the update ends exactly at the target session
    assert pd.Timestamp(calls[0].index.max()).strftime("%Y-%m-%d") == "2026-10-19"
    written = yaml.safe_load(state_path.read_text())
    assert written["last_run_date"] == "2026-10-19"

    # second invocation is a no-op: the session was already processed
    result2 = run_extension(
        config, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ
    )
    assert result2["target"] is None
    assert result2["state_writes"] == 0
    assert len(calls) == 1


def test_extension_slice_stops_at_target_and_does_not_backfill(tmp_path, monkeypatch):
    """A fetch containing later sessions must not backfill them.

    The extension advances the record by exactly one session: the first
    completed session after ``last_run_date``. The market slice handed to the
    update must end at that target, not at the fetch maximum, so a monitor
    gap (or a fetch window spanning several sessions) cannot append history
    that was never processed one session at a time.
    """
    state_path = _write_state(tmp_path / "state.yaml")  # last_run 2026-10-16
    frame = _market_frame(
        ["2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20", "2026-10-21"]
    )
    # 2026-10-21 22:30 UTC = 18:30 ET: 10-19, 10-20 and 10-21 are all
    # complete, but the first candidate after last_run is 10-19.
    now = datetime(2026, 10, 21, 22, 30, tzinfo=UTC)
    calls = _stub_update(monkeypatch, "2026-10-19")

    result = run_extension(
        _config(tmp_path), state_path, now, _stub_fetch(frame),
        close_hour=16, tz=TZ,
    )
    assert result["target"] == "2026-10-19"
    assert result["sessions_extended"] == 1
    assert len(calls) == 1
    # The update receives the slice truncated at the target, not the fetch max.
    assert pd.Timestamp(calls[0].index.max()).strftime("%Y-%m-%d") == "2026-10-19"

    written = yaml.safe_load(state_path.read_text())
    assert written["last_run_date"] == "2026-10-19"
    # No backfill of 10-20/10-21: they remain unprocessed for a future run.
    assert "2026-10-20" not in written["cumulative_dates"]
    assert "2026-10-21" not in written["cumulative_dates"]
    assert len(written["cumulative_dates"]) == 3  # 10-15, 10-16, 10-19


def test_gate_gap_20261224_to_20261228_single_write_digest_idempotent(
    tmp_path, monkeypatch,
):
    """Pin the exact pending 497->498 transition across the 2026-12-25/26/27 gap.

    Last processed session is Thursday 2026-12-24; 25-27 are closed (holiday /
    weekend) and the next session is Monday 2026-12-28. At the gate instant
    (2026-12-28T22:00Z == 17:00 ET, close+1h slack) the extension must advance
    exactly one session to 12-28, write once, emit its provider digest, and be a
    clean no-op on the idempotency re-run (sha unchanged). This is the operation
    the 2026-12-28 gate cycle performs.
    """
    state = {
        "last_run_date": "2026-12-24",
        "current_positions": {"SPY": 0.5},
        "cumulative_returns": [0.001],
        "cumulative_pnl": [100.0],
        "cumulative_dates": ["2026-12-24"],
        "peak_nav": 100000.0,
        "current_nav": 99900.0,
        "max_drawdown": -0.001,
        "drift_flags": {},
        "run_history": [
            {"date": "2026-12-24", "nav": 99900.0, "daily_return": 0.001,
             "daily_pnl": 100.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
        ],
        "previous_regime_exposure": 1.0,
    }
    state_path = tmp_path / "state.yaml"
    state_path.write_text(yaml.safe_dump(state, sort_keys=False))
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    # Provider-style slice: no 12-25/26/27 rows (closed), next session 12-28.
    frame = _market_frame(["2026-12-24", "2026-12-28"])
    now = datetime(2026, 12, 28, 22, 0, tzinfo=UTC)
    calls = _stub_update(monkeypatch, "2026-12-28")
    cfg = _config(tmp_path)

    result = run_extension(
        cfg, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ,
    )
    assert result["target"] == "2026-12-28"
    assert result["sessions_extended"] == 1
    assert result["state_writes"] == 1
    assert len(calls) == 1
    assert pd.Timestamp(calls[0].index.max()).strftime("%Y-%m-%d") == "2026-12-28"
    written = yaml.safe_load(state_path.read_text())
    assert written["last_run_date"] == "2026-12-28"
    assert "2026-12-25" not in written["cumulative_dates"]
    assert "2026-12-26" not in written["cumulative_dates"]
    assert "2026-12-27" not in written["cumulative_dates"]
    digest = tmp_path / "paper_trading" / "provider_digest_20261228.json"
    assert digest.is_file()

    # Idempotency re-run: no second write, sha unchanged.
    after = hashlib.sha256(state_path.read_bytes()).hexdigest()
    result2 = run_extension(
        cfg, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ,
    )
    assert result2["target"] is None
    assert result2["sessions_extended"] == 0
    assert result2["state_writes"] == 0
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == after
    assert before != after  # the first run did write exactly once


def test_501_to_502_holiday_row_is_excluded_from_update_slice_and_digest(
    tmp_path, monkeypatch,
):
    """Pin the exact 501->502 transition with a feed that returns non-sessions.

    Last processed session is Thursday 2026-12-31; the provider also returns
    the 2027-01-01 NYSE holiday row and the 2027-01-02/03 weekend rows. The
    extension must select Monday 2027-01-04 as the target, pass a market slice
    containing only actual trading sessions (2026-12-31 and 2027-01-04) to the
    update, and write a digest whose previous_session is 2026-12-31 -- not the
    weekend row 2027-01-03. This is the exact path the 501->502 gate takes.
    """
    state = {
        "last_run_date": "2026-12-31",
        "current_positions": {symbol: 0.0 for symbol in SYMBOLS},
        "cumulative_returns": [0.001],
        "cumulative_pnl": [100.0],
        "cumulative_dates": ["2026-12-31"],
        "peak_nav": 100000.0,
        "current_nav": 99900.0,
        "max_drawdown": -0.001,
        "drift_flags": {},
        "run_history": [
            {"date": "2026-12-31", "nav": 99900.0, "daily_return": 0.001,
             "daily_pnl": 100.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
        ],
        "previous_regime_exposure": 1.0,
    }
    state_path = tmp_path / "state.yaml"
    state_path.write_text(yaml.safe_dump(state, sort_keys=False))
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()

    # Provider-style frame that still contains non-session rows for 2027-01-01
    # (holiday) and 2027-01-02/03 (weekend), as a merged/stale feed can.
    frame = _market_frame(
        ["2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03", "2027-01-04"]
    )
    now = datetime(2027, 1, 4, 22, 0, tzinfo=UTC)  # exact gate instant, 17:00 ET
    calls = _stub_update(monkeypatch, "2027-01-04")
    cfg = _config(tmp_path)

    result = run_extension(
        cfg, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ,
    )

    assert result["target"] == "2027-01-04"
    assert result["sessions_extended"] == 1
    assert result["state_writes"] == 1
    assert len(calls) == 1
    # The update receives trading sessions only: no 2027-01-01/02/03 rows.
    assert [d.strftime("%Y-%m-%d") for d in calls[0].index] == [
        "2026-12-31",
        "2027-01-04",
    ]
    written = yaml.safe_load(state_path.read_text())
    assert written["last_run_date"] == "2027-01-04"
    assert written["cumulative_dates"] == ["2026-12-31", "2027-01-04"]
    assert "2027-01-01" not in written["cumulative_dates"]
    assert "2027-01-02" not in written["cumulative_dates"]
    assert "2027-01-03" not in written["cumulative_dates"]

    digest = tmp_path / "paper_trading" / "provider_digest_20270104.json"
    assert digest.is_file()
    payload = json.loads(digest.read_text())
    assert payload["session"] == "2027-01-04"
    assert payload["previous_session"] == "2026-12-31"
    assert payload["slice"]["rows"] == 2

    # Idempotency re-run at the same gate instant: no second write, sha unchanged.
    after = hashlib.sha256(state_path.read_bytes()).hexdigest()
    result2 = run_extension(
        cfg, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ,
    )
    assert result2["target"] is None
    assert result2["sessions_extended"] == 0
    assert result2["state_writes"] == 0
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == after
    assert before != after  # the first run did write exactly once


@pytest.mark.parametrize(
    "last_run_date, prior_date, frame_dates",
    [
        # Prior session missing from the feed (the reproduced feed hole).
        ("2026-10-16", "2026-10-15", ["2026-10-15", "2026-10-19"]),
        # Intermediate session missing while the prior session is present.
        ("2026-10-15", "2026-10-14", ["2026-10-15", "2026-10-19"]),
    ],
)
def test_feed_hole_between_prior_and_target_fails_closed(
    tmp_path, monkeypatch, last_run_date, prior_date, frame_dates
):
    """A feed hole must not be simulated as a fabricated zero-return session.

    The slice must contain every actual NYSE session from the prior processed
    session through the target. A missing prior or intermediate session aborts
    before the state write or digest, leaving the state byte-identical.
    """
    state_path = _write_state_two_sessions(
        tmp_path / "state.yaml", last_run_date, prior_date
    )
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    frame = _market_frame(frame_dates)
    now = datetime(2026, 10, 19, 22, 0, tzinfo=UTC)  # 18:00 ET, target complete
    calls = _stub_update(monkeypatch, "2026-10-19")
    cfg = _config(tmp_path)

    with pytest.raises(RuntimeError, match="missing actual NYSE session"):
        run_extension(
            cfg, state_path, now, _stub_fetch(frame),
            close_hour=16, tz=TZ,
        )

    assert calls == []  # the simulation was never invoked
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before
    digest_dir = tmp_path / "paper_trading"
    assert not digest_dir.exists() or not list(
        digest_dir.glob("provider_digest_*.json")
    )


def test_gate_gap_pre_close_no_write_before_20261228_close(tmp_path, monkeypatch):
    """Fail-closed: before 2026-12-28 close the pending target must not be written.

    2026-12-28T21:00Z is 16:00 ET, before the 17:00 ET completion slack, so the
    12-28 session is not complete even though the 12-25 calendar day is long
    past. The extension must be a no-op with zero writes and no digest.
    """
    state = {
        "last_run_date": "2026-12-24",
        "current_positions": {"SPY": 0.5},
        "cumulative_returns": [0.001],
        "cumulative_pnl": [100.0],
        "cumulative_dates": ["2026-12-24"],
        "peak_nav": 100000.0,
        "current_nav": 99900.0,
        "max_drawdown": -0.001,
        "drift_flags": {},
        "run_history": [
            {"date": "2026-12-24", "nav": 99900.0, "daily_return": 0.001,
             "daily_pnl": 100.0, "turnover": 0.1, "vol_scale": 1.0,
             "dd_scale": 1.0, "regime_exposure": 1.0, "n_positions": 3},
        ],
        "previous_regime_exposure": 1.0,
    }
    state_path = tmp_path / "state.yaml"
    state_path.write_text(yaml.safe_dump(state, sort_keys=False))
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    frame = _market_frame(["2026-12-24", "2026-12-28"])
    now = datetime(2026, 12, 28, 21, 0, tzinfo=UTC)  # 16:00 ET, not complete
    calls = _stub_update(monkeypatch, "2026-12-28")
    cfg = _config(tmp_path)

    result = run_extension(
        cfg, state_path, now, _stub_fetch(frame), close_hour=16, tz=TZ,
    )
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert calls == []
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before
    assert not (tmp_path / "paper_trading" / "provider_digest_20261228.json").exists()


def test_extension_aborts_when_update_does_not_reach_target(tmp_path, monkeypatch):
    """A state update that lands on another date must not be written."""
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    frame = _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])
    now = datetime(2026, 10, 19, 22, 30, tzinfo=UTC)

    def wrong_update(config, state, market_data=None):
        state.last_run_date = "2026-10-20"
        return state, {}

    monkeypatch.setattr(ext, "run_daily_paper_update", wrong_update)
    monkeypatch.setattr(ext, "generate_paper_report", lambda state, config: "")

    with pytest.raises(RuntimeError):
        run_extension(
            _config(tmp_path), state_path, now, _stub_fetch(frame),
            close_hour=16, tz=TZ,
        )
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_extension_removes_backup_on_success_and_failure(tmp_path, monkeypatch):
    """The pre-write ``.backup`` must not survive the extension (Cycle 868).

    A leftover ``.backup`` under ``data/`` would surface in
    ``git status --porcelain data/`` and break the acceptance criterion that
    the data tree stays clean after an extension.
    """
    state_path = _write_state(tmp_path / "state.yaml")
    frame = _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])
    now = datetime(2026, 10, 19, 22, 30, tzinfo=UTC)
    backup = state_path.with_suffix(state_path.suffix + ".backup")

    # --- success path ---
    _stub_update(monkeypatch, "2026-10-19")
    run_extension(
        _config(tmp_path), state_path, now, _stub_fetch(frame),
        close_hour=16, tz=TZ,
    )
    assert not backup.exists(), "backup file left behind after successful extension"

    # --- failure path (update lands on the wrong date -> RuntimeError) ---
    state_path2 = _write_state(tmp_path / "state2.yaml")
    backup2 = state_path2.with_suffix(state_path2.suffix + ".backup")

    def wrong_update(config, state, market_data=None):
        state.last_run_date = "2026-10-20"
        return state, {}

    monkeypatch.setattr(ext, "run_daily_paper_update", wrong_update)
    monkeypatch.setattr(ext, "generate_paper_report", lambda state, config: "")
    with pytest.raises(RuntimeError):
        run_extension(
            _config(tmp_path), state_path2, now, _stub_fetch(frame),
            close_hour=16, tz=TZ,
        )
    assert not backup2.exists(), "backup file left behind after failed extension"


# ---------------------------------------------------------------------------
# Canonical raw cache must never be written by the monitoring tool
# ---------------------------------------------------------------------------


def test_main_uses_scratch_raw_dir_and_leaves_cache_untouched(tmp_path, monkeypatch):
    raw_dir = ROOT / "data" / "raw"
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raw_dir.glob("*.parquet"))
    }
    assert before, "expected canonical raw cache files"

    # Drive main() against a controlled state written to tmp, so the test
    # does not depend on whatever the *committed* last_run_date happens to be
    # (which advances every real extension run). last_run 2026-10-16 (Friday)
    # -> next calendar day Saturday 2026-10-17 -> gate releases from
    # 2026-10-18 00:00 UTC onward.
    state_path = _write_state(tmp_path / "state.yaml", last_run_date="2026-10-16")
    real_safe_load = yaml.safe_load

    def fake_safe_load(stream):
        d = real_safe_load(stream)
        if isinstance(d, dict) and "state_path" in d:
            d = dict(d)
            d["state_path"] = str(state_path)
        return d

    monkeypatch.setattr(ext.yaml, "safe_load", fake_safe_load)
    monkeypatch.setattr(ext, "generate_paper_report", lambda state, config: "")

    recorded = {}

    def fake_fetch_universe(symbols, start, end, raw_dir=None, force=False,
                            append_only=True):
        recorded["raw_dir"] = Path(raw_dir) if raw_dir else None
        recorded["force"] = force
        recorded["append_only"] = append_only
        return _market_frame(["2026-10-15", "2026-10-16", "2026-10-19"])

    monkeypatch.setattr(ext, "fetch_universe", fake_fetch_universe)
    # Sunday 2026-10-18 00:00 UTC (Saturday 20:00 ET): gate released, but the
    # next session (Monday 2026-10-19) has not closed yet, so no write happens
    # to the tmp state and the canonical cache is untouched either way.
    fixed_now = datetime(2026, 10, 18, 0, 0, tzinfo=UTC)

    class _StubClock:
        timezone = timezone

        @staticmethod
        def now(tz=None):
            return fixed_now if tz is None else fixed_now.astimezone(tz)

    monkeypatch.setattr(ext, "datetime", _StubClock)
    monkeypatch.setattr(sys, "argv", ["extend_paper_trading_state.py"])
    ext.main()

    assert recorded["raw_dir"] is not None
    assert recorded["raw_dir"].resolve() != raw_dir.resolve()
    assert recorded["force"] is True
    # The scratch dir is a throwaway TemporaryDirectory, so the closure must
    # opt out of the append-only guard that protects the canonical cache.
    # Without this the second fetch() into the same scratch dir (a shorter
    # window for the target session) trips the guard and the extension
    # crashes (Cycle 1036).
    assert recorded["append_only"] is False

    after = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raw_dir.glob("*.parquet"))
    }
    assert after == before
    # The state write (had one occurred) would go to the tmp path, not the
    # canonical one, because main() reads state_path from the config and we
    # redirected that config value to tmp.
    assert state_path.exists()


def test_clock_gate_skips_fetch_when_session_not_complete(tmp_path, monkeypatch):
    """A no-op monitoring run must not touch the network at all."""
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()

    called = {"fetch": False}

    def fake_fetch(end_date):
        called["fetch"] = True
        return _market_frame(["2026-10-15", "2026-10-16"])

    # 2026-10-17 10:30 ET -> the 10-17 session is still open, so the gate
    # releases only once the following day has started.
    now = datetime(2026, 10, 17, 14, 30, tzinfo=UTC)
    result = run_extension(
        _config(tmp_path), state_path, now, fake_fetch, close_hour=16, tz=TZ,
    )
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert called["fetch"] is False
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_fetch_failure_records_noop_instead_of_crashing(tmp_path, monkeypatch):
    """A transient provider outage at gate-release must not abort the run.

    The live fetch (yfinance) sits past the clock gate, so a 429 or dropped
    connection at the gate-release moment previously crashed the whole
    monitoring invocation with no durable record. The acceptance contract
    requires sessions_extended==0 with an explicit reason and zero writes;
    that outcome must be produced even when the download dies.
    """
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()

    def failing_fetch(end_date):
        raise RuntimeError("Simulated yfinance 429 Too Many Requests")

    # Friday 2026-10-16 last_run -> gate releases Monday 2026-10-19 00:00 UTC;
    # 22:00 UTC on 10-19 (17:00 ET) leaves the 10-19 session complete, so the
    # extension would attempt the real download and hit the failing fetch.
    now = datetime(2026, 10, 19, 22, 0, tzinfo=UTC)

    result = run_extension(
        _config(tmp_path), state_path, now, failing_fetch,
        close_hour=16, tz=TZ,
    )
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert result["nav_before"] == result["nav_after"]
    assert "fetch_error" in result
    assert "429" in result["fetch_error"]
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_empty_fetch_records_noop_instead_of_clean_noop(tmp_path, monkeypatch):
    """A provider that returns zero rows must surface as a fetch failure.

    The exception path (above) covers a provider that dies mid-download. A
    provider that returns an empty frame silently would otherwise produce
    ``fetch_error: None`` with ``sessions_extended: 0`` -- indistinguishable
    from a legitimate "no completed candidate bar yet" and therefore invisible
    to the monitoring loop. The acceptance contract requires the same explicit
    no-op record with a reason and zero writes (Cycle 1191).
    """
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()

    def empty_fetch(end_date):
        return _market_frame([])  # zero rows, same frame type as a real fetch

    # Friday 2026-10-16 last_run -> gate releases Monday 2026-10-19 00:00 UTC;
    # 22:00 UTC on 10-19 leaves the 10-19 session complete, so the extension
    # would attempt the real download and hit the empty fetch.
    now = datetime(2026, 10, 19, 22, 0, tzinfo=UTC)

    result = run_extension(
        _config(tmp_path), state_path, now, empty_fetch,
        close_hour=16, tz=TZ,
    )
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert result["nav_before"] == result["nav_after"]
    assert "fetch_error" in result
    assert result["fetch_error"] is not None
    assert "empty fetch" in result["fetch_error"]
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------------------
# Readiness diagnostic (acceptance criterion 2)
# ---------------------------------------------------------------------------


def test_next_trading_session_skips_weekends():
    # Friday 2026-10-23 -> Monday 2026-10-26
    assert ext.next_trading_session(pd.Timestamp("2026-10-23")).strftime(
        "%Y-%m-%d"
    ) == "2026-10-26"
    # Saturday 2026-10-24 -> Monday 2026-10-26
    assert ext.next_trading_session(pd.Timestamp("2026-10-24")).strftime(
        "%Y-%m-%d"
    ) == "2026-10-26"
    # Sunday 2026-10-25 -> Monday 2026-10-26
    assert ext.next_trading_session(pd.Timestamp("2026-10-25")).strftime(
        "%Y-%m-%d"
    ) == "2026-10-26"
    # Thursday 2026-10-22 -> Friday 2026-10-23
    assert ext.next_trading_session(pd.Timestamp("2026-10-22")).strftime(
        "%Y-%m-%d"
    ) == "2026-10-23"


def test_readiness_reports_clock_gate_and_next_session():
    state = PaperTradingState(last_run_date="2026-10-23")
    # Friday 20:00 ET -> gate not released; next session Monday
    now = datetime(2026, 10, 23, 20, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["last_run_date"] == "2026-10-23"
    assert r["clock_gate_released"] is False
    assert r["next_calendar_day"] == "2026-10-24"
    assert r["next_expected_session"] == "2026-10-26"
    assert r["next_session_weekday"] == "Monday"
    assert r["next_session_already_complete"] is False
    assert "17:00 ET on 2026-10-26" in r["next_session_complete_time"]


def test_readiness_gate_releases_after_close_on_session_date():
    state = PaperTradingState(last_run_date="2026-10-22")
    # Thursday 17:30 ET -> the calendar day after last_run (Friday) has
    # started, so the gate releases; the next session is Friday itself and it
    # is already complete.
    now = datetime(2026, 10, 23, 21, 30, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["clock_gate_released"] is True
    assert r["next_expected_session"] == "2026-10-23"
    assert r["next_session_already_complete"] is True


def test_readiness_fresh_state_has_no_last_run():
    state = PaperTradingState()  # last_run_date is None
    now = datetime(2026, 10, 23, 20, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["last_run_date"] is None
    assert r["next_calendar_day"] is None
    assert r["clock_gate_released"] is True
    assert r["next_expected_session"] == "2026-10-23"


def test_readiness_is_pure_and_untouched_by_extension(tmp_path, monkeypatch):
    """build_readiness must not write state or touch the raw cache."""
    state_path = _write_state(tmp_path / "state.yaml")
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    state = PaperTradingState.from_yaml(state_path)
    now = datetime(2026, 10, 23, 20, 0, tzinfo=UTC)
    ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------------------
# Candidate availability (Cycle 1032): "gate released" != "ready to extend"
# ---------------------------------------------------------------------------


def test_readiness_candidate_unavailable_when_next_session_future():
    """Sunday after a Friday last_run: gate released but no candidate bar.

    This is the live production blocker. The clock gate releases once the
    calendar day after last_run_date has started, but the next expected
    session (Monday) has not occurred yet, so no completed candidate bar
    exists to extend into. The diagnostic must state that explicitly rather
    than letting a released gate be misread as actionable.
    """
    state = PaperTradingState(last_run_date="2026-10-23")
    # Sunday 2026-10-25 08:00 UTC (04:00 EDT): gate released, Monday pending.
    now = datetime(2026, 10, 25, 8, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["clock_gate_released"] is True
    assert r["next_expected_session"] == "2026-10-26"
    assert r["next_session_already_complete"] is False
    assert r["candidate_available"] is False
    assert "2026-10-26" in r["candidate_reason"]
    assert "future" in r["candidate_reason"]


def test_readiness_candidate_unavailable_across_weekend_bridge():
    """Weekend bridge: gate released on Saturday, candidate is Monday.

    last_run Friday -> next_calendar Saturday. The gate releases once the
    clock passes 17:00 ET on Saturday (i.e. the calendar day after last_run
    has started); next_trading_session skips the weekend and returns Monday,
    which has not occurred yet.
    """
    state = PaperTradingState(last_run_date="2026-10-23")  # Friday
    # Saturday 2026-10-24 22:00 UTC (18:00 EDT): gate released, Monday pending.
    now = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["clock_gate_released"] is True
    assert r["next_expected_session"] == "2026-10-26"
    assert r["next_session_already_complete"] is False
    assert r["candidate_available"] is False
    assert "2026-10-26" in r["candidate_reason"]
    assert "future" in r["candidate_reason"]


def test_readiness_candidate_unavailable_same_session_in_progress():
    """Weekend bridge crossed: gate released on Monday before close.

    last_run Friday -> next_calendar Saturday has started -> gate releases
    Monday morning; the candidate session (Monday itself) is still open.
    """
    state = PaperTradingState(last_run_date="2026-10-23")  # Friday
    # Monday 2026-10-26 10:00 ET (14:00 UTC): gate released, session open.
    now = datetime(2026, 10, 26, 14, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["clock_gate_released"] is True
    assert r["next_expected_session"] == "2026-10-26"
    assert r["next_session_already_complete"] is False
    assert r["candidate_available"] is False
    assert "still in progress" in r["candidate_reason"]


def test_readiness_candidate_available_when_session_complete():
    """Gate released AND next session closed -> candidate available."""
    state = PaperTradingState(last_run_date="2026-10-22")
    now = datetime(2026, 10, 23, 21, 30, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["clock_gate_released"] is True
    assert r["next_session_already_complete"] is True
    assert r["candidate_available"] is True
    assert "2026-10-23" in r["candidate_reason"]


def test_readiness_candidate_available_for_fresh_state():
    state = PaperTradingState()  # last_run_date is None
    now = datetime(2026, 10, 23, 20, 0, tzinfo=UTC)
    r = ext.build_readiness(state, now, close_hour=16, tz=TZ)
    assert r["candidate_available"] is True
    assert "fresh state" in r["candidate_reason"]


# ---------------------------------------------------------------------------
# Gate-epoch / session-close alignment (durable invariant)
# ---------------------------------------------------------------------------

# The documented 2026-11-16 gate (NEXT_AGENT_TASK.md, scripts/*.sh, tests/
# test_pre_gate_check.py) is 2026-11-16T22:00:00Z. The extend refuses to run
# until session_is_complete(target, now, close_hour=config) flips True, i.e.
# close_hour+1 on the session date in the configured exchange timezone. These
# two clocks must agree EXACTLY for the target session. If they drift, a
# released gate can still no-op (cheap path stopped, extend withheld) or, worse,
# fire into a not-yet-closed (partial) session. This pins the alignment against
# the LIVE config so a market_close_hour change that silently breaks it fails
# here instead of in the post-gate production run.
DOCUMENTED_GATE_20261116 = 1794866400  # 2026-11-16T22:00:00Z


def test_gate_epoch_matches_configured_session_close_boundary():
    cfg = yaml.safe_load((ROOT / "config" / "paper_trading_config.yaml").read_text())
    close_hour = cfg["data_refresh"]["market_close_hour"]
    tz = ZoneInfo(cfg["data_refresh"]["timezone"])

    gate_dt = datetime.fromtimestamp(DOCUMENTED_GATE_20261116, tz=UTC)
    # The gate instant must be exactly close_hour+1 on the target session date.
    assert gate_dt.astimezone(tz) == datetime(
        2026, 11, 16, close_hour + 1, 0, tzinfo=tz
    ), "documented gate epoch is not close_hour+1 on 2026-11-16 in the exchange tz"

    # Exactly at the gate the target session is complete (extend may run)...
    assert (
        session_is_complete(
            "2026-11-16", gate_dt, close_hour=close_hour, tz=tz
        )
        is True
    )
    # ...and one second earlier it is NOT (no early extend into a partial bar).
    before = datetime.fromtimestamp(DOCUMENTED_GATE_20261116 - 1, tz=UTC)
    assert (
        session_is_complete(
            "2026-11-16", before, close_hour=close_hour, tz=tz
        )
        is False
    )


# The 2026-11-23 gate (epoch 1795471200 = 2026-11-23T22:00:00Z) is the CURRENT
# active mutating gate per NEXT_AGENT_TASK.md, scripts/pre_gate_check.sh and
# scripts/post_gate_orchestrator.sh. The 2026-11-16 alignment test above pins
# the invariant for a gate whose session has ALREADY closed; the live 2026-11-23
# gate is the one the next mutating cycle will actually run against, and until now
# it was pinned by prose only (NEXT_AGENT_TASK.md "Decision tree") -- a silent
# drift of market_close_hour, the documented epoch, or session_is_complete would
# release the cheap path while the extend still no-ops, or fire into a not-yet-
# closed partial session bar. Same invariant, same live-config anchoring, same
# False->True boundary check, for the gate that is actually in force.
DOCUMENTED_GATE_20261123 = 1795471200  # 2026-11-23T22:00:00Z


def test_gate_epoch_20261123_matches_configured_session_close_boundary():
    cfg = yaml.safe_load((ROOT / "config" / "paper_trading_config.yaml").read_text())
    close_hour = cfg["data_refresh"]["market_close_hour"]
    tz = ZoneInfo(cfg["data_refresh"]["timezone"])

    gate_dt = datetime.fromtimestamp(DOCUMENTED_GATE_20261123, tz=UTC)
    assert gate_dt.astimezone(tz) == datetime(
        2026, 11, 23, close_hour + 1, 0, tzinfo=tz
    ), "documented 2026-11-23 gate epoch is not close_hour+1 on 2026-11-23 in the exchange tz"

    assert (
        session_is_complete("2026-11-23", gate_dt, close_hour=close_hour, tz=tz)
        is True
    )
    before = datetime.fromtimestamp(DOCUMENTED_GATE_20261123 - 1, tz=UTC)
    assert (
        session_is_complete("2026-11-23", before, close_hour=close_hour, tz=tz)
        is False
    )


# The 2026-11-24 gate (epoch 1795557600 = 2026-11-24T22:00:00Z) is the CURRENT
# active mutating gate per NEXT_AGENT_TASK.md ("Decision tree" / "Validation
# commands"), and it is the epoch the next mutating cycle will actually pass to
# scripts/pre_gate_check.sh and scripts/post_gate_orchestrator.sh. The two tests
# above pin gates whose sessions have ALREADY closed (2026-11-16) or that are now
# past (2026-11-23); neither exercises the live epoch, so a drift of
# market_close_hour, a mistyped documented epoch, or a change to
# session_is_complete would release the cheap path (pre_gate_check.sh sees
# now < GATE_EPOCH) while the extend still no-ops (session_is_complete never
# flips True at the gate), or, worse, fire into a not-yet-closed partial bar.
# Same invariant, same live-config anchoring, same False->True boundary check,
# pinned for the gate that is actually in force. When the live gate advances this
# test must advance with it (as test_gate_epoch_20261123_* did for the prior gate).
DOCUMENTED_GATE_20261124 = 1795557600  # 2026-11-24T22:00:00Z


def test_gate_epoch_20261124_matches_configured_session_close_boundary():
    cfg = yaml.safe_load((ROOT / "config" / "paper_trading_config.yaml").read_text())
    close_hour = cfg["data_refresh"]["market_close_hour"]
    tz = ZoneInfo(cfg["data_refresh"]["timezone"])

    gate_dt = datetime.fromtimestamp(DOCUMENTED_GATE_20261124, tz=UTC)
    assert gate_dt.astimezone(tz) == datetime(
        2026, 11, 24, close_hour + 1, 0, tzinfo=tz
    ), "documented 2026-11-24 gate epoch is not close_hour+1 on 2026-11-24 in the exchange tz"

    assert (
        session_is_complete("2026-11-24", gate_dt, close_hour=close_hour, tz=tz)
        is True
    )
    before = datetime.fromtimestamp(DOCUMENTED_GATE_20261124 - 1, tz=UTC)
    assert (
        session_is_complete("2026-11-24", before, close_hour=close_hour, tz=tz)
        is False
    )


# The 2026-11-25 gate (epoch 1795644000 = 2026-11-25T22:00:00Z) is the CURRENT
# active mutating gate per NEXT_AGENT_TASK.md ("Decision tree" / "Validation
# commands"), and it is the epoch the next mutating cycle will actually pass to
# scripts/pre_gate_check.sh and scripts/post_gate_orchestrator.sh. The tests above
# pin gates whose sessions have ALREADY closed (2026-11-16, 2026-11-23) or that
# are now past (2026-11-24); none exercises the live epoch, so a drift of
# market_close_hour, a mistyped documented epoch, or a change to
# session_is_complete would release the cheap path (pre_gate_check.sh sees
# now < GATE_EPOCH) while the extend still no-ops (session_is_complete never
# flips True at the gate), or, worse, fire into a not-yet-closed partial bar.
# Same invariant, same live-config anchoring, same False->True boundary check,
# pinned for the gate that is actually in force. When the live gate advances this
# test must advance with it (as test_gate_epoch_20261124_* did for the prior gate).
DOCUMENTED_GATE_20261125 = 1795644000  # 2026-11-25T22:00:00Z


def test_gate_epoch_20261125_matches_configured_session_close_boundary():
    cfg = yaml.safe_load((ROOT / "config" / "paper_trading_config.yaml").read_text())
    close_hour = cfg["data_refresh"]["market_close_hour"]
    tz = ZoneInfo(cfg["data_refresh"]["timezone"])

    gate_dt = datetime.fromtimestamp(DOCUMENTED_GATE_20261125, tz=UTC)
    assert gate_dt.astimezone(tz) == datetime(
        2026, 11, 25, close_hour + 1, 0, tzinfo=tz
    ), "documented 2026-11-25 gate epoch is not close_hour+1 on 2026-11-25 in the exchange tz"

    assert (
        session_is_complete("2026-11-25", gate_dt, close_hour=close_hour, tz=tz)
        is True
    )
    before = datetime.fromtimestamp(DOCUMENTED_GATE_20261125 - 1, tz=UTC)
    assert (
        session_is_complete("2026-11-25", before, close_hour=close_hour, tz=tz)
        is False
    )
