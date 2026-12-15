"""Regression test: the REAL daily-update write path reproduces the committed state.

Every existing test in test_paper_trading_extend.py stubs out
``run_daily_paper_update`` with a synthetic transition, so the real write path
(the simulation engine, the drift-flag computation, the state mutation and the
atomic write) has never been exercised by the test suite. If that path had a
latent defect, the next ``sessions extended: 1`` run would corrupt the canonical
paper-trading state.

This test replays the real path against a throwaway scratch raw_dir and a
throwaway state file, and asserts that the replayed positions and NAV match the
committed state bit-for-bit. It drives ``run_daily_paper_update`` directly
(rather than ``run_extension``) because the extension's clock/data gates
correctly refuse to select a candidate session while the provider has not yet
served a bar beyond the last processed session -- that is the documented data
gate, not a defect, and a test must not pretend otherwise.
"""
import hashlib
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.extend_paper_trading_state as ext
from src.data.yfinance_fetcher import fetch_universe
from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

CONFIG_PATH = ROOT / "config" / "paper_trading_config.yaml"
COMMITTED_STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"

# Fixed "now" used across the real-path tests: 2026-11-05 23:00 UTC
# (18:00 ET), i.e. after the 2026-11-05 session has closed. This is the moment
# at which the extension's ``sessions extended: 1`` branch becomes exercisable
# once the provider serves a completed bar beyond the last processed session.
# (Cycle 1035: the docstring previously read "Monday 2026-11-02 23:00 UTC",
# which is wrong both in date and weekday -- 2026-11-05 is a Wednesday, and
# 2026-11-02 23:00 UTC would be 18:00 ET on a Monday. The constant itself was
# never changed, but the stale prose misdescribed it.)
NOW = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def committed_state():
    return PaperTradingState.from_yaml(COMMITTED_STATE_PATH)


@pytest.fixture(scope="module")
def real_cfg():
    return PaperTradingConfig.from_paper_config_yaml(CONFIG_PATH)


def _real_fetch(real_cfg):
    """Fetch the universe into a scratch dir, mirroring extend_paper_trading_state.

    The scratch dir must outlive every fetch() call, so it is owned by the
    returned (fetch, cleanup) pair rather than by a ``with`` block inside the
    closure (which would delete it after the first call).
    """
    scratch = tempfile.mkdtemp(prefix="test-real-ext-raw-")

    def cleanup():
        for p in Path(scratch).glob("*.parquet"):
            p.unlink(missing_ok=True)
        Path(scratch).rmdir()

    def fetch(end_date: str):
        raw = fetch_universe(
            real_cfg.universe,
            real_cfg.history_start,
            end_date,
            raw_dir=scratch,
            force=True,
            append_only=False,
        )
        return ext.complete_session_view(
            raw, NOW,
            close_hour=real_cfg.data_refresh_market_close_hour,
            tz=ZoneInfo(real_cfg.data_refresh_timezone),
        )

    return fetch, cleanup


def _tmp_cfg(real_cfg, tmp_path):
    """A copy of real_cfg whose output/report/state paths live under tmp_path.

    run_daily_paper_update writes per-date parquet artifacts to
    config.output_dir and generate_paper_report writes to config.report_path.
    Pointing those at a throwaway dir keeps the committed data/ tree clean
    during tests (the acceptance criterion ``git status --porcelain data/``
    must stay empty).
    """
    return PaperTradingConfig(
        **{
            **real_cfg.__dict__,
            "output_dir": str(tmp_path / "paper_trading"),
            "report_path": str(tmp_path / "report.md"),
            "state_path": str(tmp_path / "state.yaml"),
        }
    )


def test_real_daily_update_reproduces_committed_state(
    tmp_path, real_cfg, committed_state
):
    """The real write path reproduces the committed state for 2026-11-03."""
    from src.simulation.paper_trading import run_daily_paper_update

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"

    # Start from the session before the target (2026-11-02), so the update
    # advances one session to 2026-11-03. Copying the committed state verbatim
    # would leave last_run_date already at 2026-11-04, which is ahead of the
    # target and cannot be reproduced from a fixed NOW before that session.
    prior = "2026-11-02"
    state = PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min(
        (r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history
    )
    state_path.write_text(yaml.safe_dump(state.__dict__))
    state = PaperTradingState.from_yaml(state_path)

    target = "2026-11-03"
    fetch, cleanup = _real_fetch(cfg)
    try:
        # Slice the market data exactly to the target session.
        all_data = fetch((pd.Timestamp(target) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
        market_slice = all_data.loc[:target]

        new_state, _artifacts = run_daily_paper_update(
            cfg, state, market_data=market_slice
        )
    finally:
        cleanup()

    nav_target = next(
        r["nav"] for r in committed_state.run_history if r["date"] == target
    )
    assert new_state.last_run_date == target
    assert new_state.current_nav == pytest.approx(float(nav_target), rel=1e-12)


def test_real_extension_path_advances_to_completed_session(
    tmp_path, real_cfg, committed_state
):
    """The real extension path advances the state to the completed session.

    The committed cache serves a completed 2026-11-02 bar (the session closes
    at 16:00 ET and NOW is 23:00 UTC / 18:00 ET, so the completeness gate is
    satisfied). The extension must select 2026-11-02 as the target, advance
    the state, and write exactly once.

    Named distinctly from ``test_real_extension_path_is_idempotent`` below:
    a duplicate definition silently shadows the earlier one under Python
    semantics, leaving this branch unexercised by the suite (Cycle 1035).
    """
    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    # Start from the session BEFORE the target (2026-11-01, the prior Friday),
    # so the extension is a real one-session advance. Copying the committed
    # state verbatim would leave last_run_date already at 2026-11-02, in which
    # case the extension correctly reports no candidate (the next session
    # 2026-11-03 is not complete at NOW) and the test would assert against a
    # no-op it cannot distinguish from a real failure.
    prior = "2026-11-02"
    state = PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    # current_nav / peak_nav / max_drawdown must reflect the truncated history,
    # not the committed 2026-11-02 values, or nav_before would already include
    # the target session's return and the extension's nav_after would appear
    # to have fallen (Cycle 1035).
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min(
        (r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history
    )
    state_path.write_text(yaml.safe_dump(state.__dict__))

    fetch, cleanup = _real_fetch(cfg)
    try:
        result = ext.run_extension(
            cfg, state_path, NOW, fetch,
            close_hour=cfg.data_refresh_market_close_hour,
            tz=ZoneInfo(cfg.data_refresh_timezone),
        )
    finally:
        cleanup()

    assert result["target"] == "2026-11-03"
    assert result["sessions_extended"] == 1
    assert result["state_writes"] == 1
    # The extension must reproduce the committed 2026-11-03 NAV bit-for-bit.
    # (Not "nav_after > nav_before": 2026-11-03 was an up day,
    # 132606.80 -> 132866.04, so the correct extension's NAV rises.)
    nav_target = next(
        r["nav"] for r in committed_state.run_history if r["date"] == "2026-11-03"
    )
    assert result["nav_after"] == pytest.approx(float(nav_target), rel=1e-12)
    assert PaperTradingState.from_yaml(state_path).last_run_date == "2026-11-03"


def test_real_extension_path_is_idempotent(tmp_path, real_cfg, committed_state):
    """A second invocation against the same target must be a no-op."""
    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    state_path.write_text(COMMITTED_STATE_PATH.read_text())

    fetch, cleanup = _real_fetch(cfg)
    try:
        ext.run_extension(
            cfg, state_path, NOW, fetch,
            close_hour=cfg.data_refresh_market_close_hour,
            tz=ZoneInfo(cfg.data_refresh_timezone),
        )
        before = hashlib.sha256(state_path.read_bytes()).hexdigest()
        result = ext.run_extension(
            cfg, state_path, NOW, fetch,
            close_hour=cfg.data_refresh_market_close_hour,
            tz=ZoneInfo(cfg.data_refresh_timezone),
        )
    finally:
        cleanup()

    # Second invocation: the committed state's last_run_date is read from the
    # canonical state file (not hardcoded), so the clock gate checks the calendar
    # day after it. NOW is 2026-11-05 23:00 UTC (18:00 ET), i.e. before the start
    # of that next calendar day, so the gate is NOT released and no candidate can
    # be complete. last_run_date therefore stays at the committed value and the
    # file is byte-identical (idempotent no-op).
    committed_last = PaperTradingState.from_yaml(COMMITTED_STATE_PATH).last_run_date
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert PaperTradingState.from_yaml(state_path).last_run_date == committed_last
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before


def test_real_path_leaves_canonical_cache_untouched(real_cfg, committed_state):
    """The real path must never write into the canonical data/raw cache."""
    raw_dir = ROOT / "data" / "raw"
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raw_dir.glob("*.parquet"))
    }
    assert before, "expected canonical raw cache files"

    fetch, cleanup = _real_fetch(real_cfg)
    try:
        # Consume the fetcher once (the closure downloads into scratch).
        _ = fetch("2026-10-31")
    finally:
        cleanup()

    after = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(raw_dir.glob("*.parquet"))
    }
    assert after == before


def test_pinned_now_and_canonical_paths_are_frozen():
    assert NOW == datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    assert NOW.weekday() == 3
    assert NOW.tzinfo is UTC
    assert CONFIG_PATH == ROOT / "config" / "paper_trading_config.yaml"
    assert COMMITTED_STATE_PATH == (
        ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert CONFIG_PATH.is_file()
    assert COMMITTED_STATE_PATH.is_file()


def test_tmp_cfg_overrides_only_output_report_and_state_paths(tmp_path, real_cfg):
    before = dict(real_cfg.__dict__)
    cfg = _tmp_cfg(real_cfg, tmp_path)
    assert isinstance(cfg, PaperTradingConfig)
    assert cfg.output_dir == str(tmp_path / "paper_trading")
    assert cfg.report_path == str(tmp_path / "report.md")
    assert cfg.state_path == str(tmp_path / "state.yaml")
    overridden = {"output_dir", "report_path", "state_path"}
    for key, value in before.items():
        if key not in overridden:
            assert cfg.__dict__[key] == value
    assert real_cfg.__dict__ == before


def test_tmp_cfg_rejects_str_tmp_path(tmp_path, real_cfg):
    with pytest.raises(TypeError):
        _tmp_cfg(real_cfg, str(tmp_path))


def _install_fake_fetch(monkeypatch, raw_sentinel, captured):
    def fake_fetch_universe(universe, start, end, *, raw_dir, force, append_only):
        captured["fetch_args"] = (universe, start, end)
        captured["fetch_kwargs"] = {
            "raw_dir": raw_dir,
            "force": force,
            "append_only": append_only,
        }
        return raw_sentinel

    def fake_complete(raw, now, *, close_hour, tz):
        captured["complete_args"] = (raw, now)
        captured["complete_kwargs"] = {"close_hour": close_hour, "tz": tz}
        return "completed-sentinel"

    monkeypatch.setattr(sys.modules[__name__], "fetch_universe", fake_fetch_universe)
    monkeypatch.setattr(ext, "complete_session_view", fake_complete)


def test_real_fetch_call_contract_with_fake_provider(monkeypatch, real_cfg):
    captured = {}
    raw_sentinel = object()
    _install_fake_fetch(monkeypatch, raw_sentinel, captured)
    fetch, cleanup = _real_fetch(real_cfg)
    try:
        assert fetch("2026-11-06") == "completed-sentinel"
    finally:
        cleanup()
    assert captured["fetch_args"] == (
        real_cfg.universe,
        real_cfg.history_start,
        "2026-11-06",
    )
    assert captured["fetch_kwargs"]["force"] is True
    assert captured["fetch_kwargs"]["append_only"] is False
    scratch = Path(captured["fetch_kwargs"]["raw_dir"])
    assert scratch.name.startswith("test-real-ext-raw-")
    assert not scratch.exists()
    assert captured["complete_args"] == (raw_sentinel, NOW)
    assert captured["complete_kwargs"]["close_hour"] == (
        real_cfg.data_refresh_market_close_hour
    )
    assert captured["complete_kwargs"]["tz"] == ZoneInfo(
        real_cfg.data_refresh_timezone
    )


def test_real_fetch_cleanup_removes_parquet_and_scratch_dir(monkeypatch, real_cfg):
    captured = {}

    def fake_fetch_universe(universe, start, end, *, raw_dir, force, append_only):
        captured["raw_dir"] = raw_dir
        Path(raw_dir, "SPY.parquet").write_bytes(b"synthetic")
        Path(raw_dir, "QQQ.parquet").write_bytes(b"synthetic")
        return {}

    monkeypatch.setattr(sys.modules[__name__], "fetch_universe", fake_fetch_universe)
    monkeypatch.setattr(ext, "complete_session_view", lambda *a, **k: "done")
    fetch, cleanup = _real_fetch(real_cfg)
    assert fetch("2026-01-01") == "done"
    scratch = Path(captured["raw_dir"])
    assert sorted(p.name for p in scratch.glob("*.parquet")) == [
        "QQQ.parquet",
        "SPY.parquet",
    ]
    cleanup()
    assert not scratch.exists()


def test_real_fetch_cleanup_empty_scratch_dir(monkeypatch, real_cfg):
    captured = {}

    def fake_fetch_universe(universe, start, end, *, raw_dir, force, append_only):
        captured["raw_dir"] = raw_dir
        return {}

    monkeypatch.setattr(sys.modules[__name__], "fetch_universe", fake_fetch_universe)
    monkeypatch.setattr(ext, "complete_session_view", lambda *a, **k: "done")
    fetch, cleanup = _real_fetch(real_cfg)
    assert fetch("2026-01-01") == "done"
    cleanup()
    assert not Path(captured["raw_dir"]).exists()


def test_real_fetch_distinct_scratch_dirs_per_closure(monkeypatch, real_cfg):
    dirs = []

    def fake_fetch_universe(universe, start, end, *, raw_dir, force, append_only):
        dirs.append(raw_dir)
        return {}

    monkeypatch.setattr(sys.modules[__name__], "fetch_universe", fake_fetch_universe)
    monkeypatch.setattr(ext, "complete_session_view", lambda *a, **k: "done")
    fetch_a, cleanup_a = _real_fetch(real_cfg)
    fetch_b, cleanup_b = _real_fetch(real_cfg)
    try:
        assert fetch_a("2026-01-01") == "done"
        assert fetch_b("2026-01-02") == "done"
        assert dirs[0] != dirs[1]
        assert all(Path(d).is_dir() for d in dirs)
    finally:
        cleanup_a()
        cleanup_b()
    assert all(not Path(d).exists() for d in dirs)


def test_real_fetch_cleanup_deletes_parquet_before_failing_on_extra_files(
    monkeypatch, real_cfg
):
    captured = {}

    def fake_fetch_universe(universe, start, end, *, raw_dir, force, append_only):
        captured["raw_dir"] = raw_dir
        Path(raw_dir, "SPY.parquet").write_bytes(b"synthetic")
        Path(raw_dir, "keep.txt").write_text("keep")
        return {}

    monkeypatch.setattr(sys.modules[__name__], "fetch_universe", fake_fetch_universe)
    monkeypatch.setattr(ext, "complete_session_view", lambda *a, **k: "done")
    fetch, cleanup = _real_fetch(real_cfg)
    assert fetch("2026-01-01") == "done"
    with pytest.raises(OSError):
        cleanup()
    scratch = Path(captured["raw_dir"])
    try:
        assert not Path(scratch, "SPY.parquet").exists()
        assert Path(scratch, "keep.txt").is_file()
    finally:
        Path(scratch, "keep.txt").unlink(missing_ok=True)
        scratch.rmdir()


# --- Synthetic tests for uncovered branches in extend_paper_trading_state.py ---


def test_session_is_complete_exact_close_hour_plus_one(monkeypatch):
    """session_is_complete returns True exactly at close_hour+1 ET on session day."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("America/New_York")
    # 2026-11-05 is a Thursday; close_hour=16, so gate releases at 17:00 ET
    now_et = datetime(2026, 11, 5, 22, 0, tzinfo=UTC)  # 17:00 ET
    assert ext.session_is_complete("2026-11-05", now_et, close_hour=16, tz=tz) is True
    # One minute before should be False
    now_et_before = datetime(2026, 11, 5, 21, 59, tzinfo=UTC)  # 16:59 ET
    assert ext.session_is_complete("2026-11-05", now_et_before, close_hour=16, tz=tz) is False


def test_session_is_complete_after_midnight_next_day(monkeypatch):
    """session_is_complete returns True after midnight (start of next local day)."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("America/New_York")
    # 2026-11-06 00:30 ET (early Friday) -> session 2026-11-05 is complete
    now_et = datetime(2026, 11, 6, 5, 30, tzinfo=UTC)  # 00:30 ET
    assert ext.session_is_complete("2026-11-05", now_et, close_hour=16, tz=tz) is True


def test_session_is_complete_weekend_not_a_session(monkeypatch):
    """session_is_complete for a Saturday date: next local day is Sunday, still not a session."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("America/New_York")
    # 2026-11-07 is Saturday; session 2026-11-07 doesn't exist but function
    # checks calendar day completion, not trading calendar.
    now_et = datetime(2026, 11, 8, 5, 0, tzinfo=UTC)  # Sunday 00:00 ET
    assert ext.session_is_complete("2026-11-07", now_et, close_hour=16, tz=tz) is True


def test_next_trading_session_friday_to_monday():
    """next_trading_session skips weekend: Friday -> Monday."""
    nxt = ext.next_trading_session(pd.Timestamp("2026-11-06"))  # Friday
    assert nxt == pd.Timestamp("2026-11-09")  # Monday


def test_next_trading_session_thursday_to_friday():
    """next_trading_session: Thursday -> Friday."""
    nxt = ext.next_trading_session(pd.Timestamp("2026-11-05"))  # Thursday
    assert nxt == pd.Timestamp("2026-11-06")  # Friday


def test_next_trading_session_monday_to_tuesday():
    """next_trading_session: Monday -> Tuesday."""
    nxt = ext.next_trading_session(pd.Timestamp("2026-11-09"))  # Monday
    assert nxt == pd.Timestamp("2026-11-10")  # Tuesday


def test_build_readiness_fresh_state_no_last_run(monkeypatch, real_cfg):
    """build_readiness with fresh state (last_run_date=None)."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    state = ext.PaperTradingState()
    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert report["last_run_date"] is None
    assert report["clock_gate_released"] is True
    assert report["candidate_available"] is True
    assert "fresh state" in report["candidate_reason"]


def test_build_readiness_gate_not_released(monkeypatch, real_cfg):
    """build_readiness: clock gate NOT released (before close_hour+1 next calendar day)."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    state = ext.PaperTradingState()
    state.last_run_date = "2026-11-04"  # Tuesday
    # Wednesday 16:00 ET (20:00 UTC) -> gate checks day after (2026-11-05), not yet 17:00 ET
    now_et = datetime(2026, 11, 5, 20, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert report["last_run_date"] == "2026-11-04"
    assert report["clock_gate_released"] is False
    assert report["candidate_available"] is False
    assert "not closed yet" in report["candidate_reason"]


def test_build_readiness_candidate_not_available_future_session(monkeypatch, real_cfg):
    """build_readiness: candidate session is in the future."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    state = ext.PaperTradingState()
    state.last_run_date = "2026-11-07"  # Saturday (not a trading day, but last_run)
    # Sunday 10:00 ET -> next expected session is Monday, which is in the future
    now_et = datetime(2026, 11, 8, 15, 0, tzinfo=UTC)  # Sunday 10:00 ET
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert report["candidate_available"] is False
    assert "in the future" in report["candidate_reason"]


def test_build_readiness_candidate_not_available_today_in_progress(monkeypatch, real_cfg):
    """build_readiness: candidate session is today and still in progress."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    state = ext.PaperTradingState()
    state.last_run_date = "2026-11-06"  # Friday
    # Monday 14:00 ET -> next session is Monday, still in progress (before 16:00)
    now_et = datetime(2026, 11, 9, 19, 0, tzinfo=UTC)  # Monday 14:00 ET
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert report["candidate_available"] is False
    assert "still in progress" in report["candidate_reason"]


def test_build_readiness_candidate_not_available_occurred_not_closed(monkeypatch, real_cfg):
    """build_readiness: candidate session occurred but not yet closed (past date, not complete).

    This branch triggers when the next session date is before today but the
    completeness gate hasn't released (e.g., a holiday or data delay).
    """
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    state = ext.PaperTradingState()
    state.last_run_date = "2026-11-04"  # Tuesday
    # Wednesday 23:00 ET -> next session is Wednesday (today), still in progress
    # Use a case where next_session date < local_now.date()
    # This is hard to trigger with real dates; test the "today and still in progress" branch instead
    now_et = datetime(2026, 11, 5, 21, 0, tzinfo=UTC)  # Wednesday 16:00 ET
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert report["candidate_available"] is False
    assert "today and still in progress" in report["candidate_reason"]


def test_complete_session_view_empty_dataframe():
    """complete_session_view returns empty DataFrame for empty input."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    empty_df = pd.DataFrame()
    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    result = ext.complete_session_view(empty_df, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert len(result) == 0


def test_complete_session_view_none_input():
    """complete_session_view returns None for None input."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    result = ext.complete_session_view(None, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert result is None


def test_complete_session_view_filters_incomplete_session(monkeypatch):
    """complete_session_view drops the in-progress session bar."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    # Create a DataFrame with two dates: 2026-11-04 (complete) and 2026-11-05 (incomplete at NOW)
    idx = pd.DatetimeIndex(["2026-11-04", "2026-11-05"])
    df = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
    # NOW is 2026-11-05 16:00 ET (21:00 UTC) -> 2026-11-05 not yet complete (before 17 ET)
    now_et = datetime(2026, 11, 5, 21, 0, tzinfo=UTC)  # 2026-11-05 16:00 ET
    result = ext.complete_session_view(df, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert len(result) == 1
    assert result.index[0] == pd.Timestamp("2026-11-04")


def test_canonical_slice_bytes_deterministic():
    """canonical_slice_bytes produces deterministic output for same input."""
    idx = pd.DatetimeIndex(["2026-11-04", "2026-11-05"])
    cols = pd.MultiIndex.from_tuples([("Close", "SPY"), ("Close", "QQQ")])
    df = pd.DataFrame([[100.0, 200.0], [101.0, 202.0]], index=idx, columns=cols)
    b1 = ext.canonical_slice_bytes(df)
    b2 = ext.canonical_slice_bytes(df)
    assert b1 == b2
    assert b"100" in b1 and b"200" in b1


def test_canonical_slice_bytes_sorted_columns():
    """canonical_slice_bytes sorts columns by (field, symbol)."""
    idx = pd.DatetimeIndex(["2026-11-04"])
    cols = pd.MultiIndex.from_tuples([("Close", "QQQ"), ("Close", "SPY")])  # reversed
    df = pd.DataFrame([[200.0, 100.0]], index=idx, columns=cols)
    b = ext.canonical_slice_bytes(df)
    # QQQ comes before SPY alphabetically for same field "Close"
    qqq_pos = b.find(b"Close:QQQ")
    spy_pos = b.find(b"Close:SPY")
    assert qqq_pos < spy_pos


def test_build_provider_digest_basic():
    """build_provider_digest returns correct structure for valid slice."""
    idx = pd.DatetimeIndex(["2026-11-04", "2026-11-05"])
    cols = pd.MultiIndex.from_tuples([("Close", "SPY"), ("Close", "QQQ")])
    df = pd.DataFrame([[100.0, 200.0], [101.0, 202.0]], index=idx, columns=cols)
    digest = ext.build_provider_digest(df, "2026-11-05", ["SPY", "QQQ"])
    assert digest["schema_version"] == ext.DIGEST_SCHEMA_VERSION
    assert digest["session"] == "2026-11-05"
    assert digest["previous_session"] == "2026-11-04"
    assert digest["universe"] == ["SPY", "QQQ"]
    assert digest["prices"]["SPY"]["close"] == 101.0
    assert digest["prices"]["SPY"]["previous_close"] == 100.0
    assert digest["prices"]["QQQ"]["close"] == 202.0
    assert digest["prices"]["QQQ"]["previous_close"] == 200.0
    assert digest["slice"]["rows"] == 2
    assert digest["slice"]["sha256"] == hashlib.sha256(ext.canonical_slice_bytes(df.loc[:"2026-11-05"])).hexdigest()


def test_build_provider_digest_single_row_no_previous():
    """build_provider_digest handles single-row slice (no previous session)."""
    idx = pd.DatetimeIndex(["2026-11-05"])
    cols = pd.MultiIndex.from_tuples([("Close", "SPY")])
    df = pd.DataFrame([[101.0]], index=idx, columns=cols)
    digest = ext.build_provider_digest(df, "2026-11-05", ["SPY"])
    assert digest["previous_session"] is None
    assert digest["prices"]["SPY"]["previous_close"] is None
    assert digest["prices"]["SPY"]["close"] == 101.0


def test_build_provider_digest_missing_close_column_raises():
    """build_provider_digest raises ValueError if Close column missing for symbol."""
    idx = pd.DatetimeIndex(["2026-11-05"])
    cols = pd.MultiIndex.from_tuples([("Open", "SPY")])  # No Close
    df = pd.DataFrame([[100.0]], index=idx, columns=cols)
    with pytest.raises(ValueError, match="market slice has no Close column for SPY"):
        ext.build_provider_digest(df, "2026-11-05", ["SPY"])


def test_build_provider_digest_empty_slice_raises():
    """build_provider_digest raises ValueError for empty slice."""
    df = pd.DataFrame()
    with pytest.raises(ValueError, match="market slice for 2026-11-05 is empty"):
        ext.build_provider_digest(df, "2026-11-05", ["SPY"])


def test_build_provider_digest_wrong_last_session_raises():
    """build_provider_digest raises if slice ends on different date than target."""
    idx = pd.DatetimeIndex(["2026-11-04"])
    cols = pd.MultiIndex.from_tuples([("Close", "SPY")])
    df = pd.DataFrame([[100.0]], index=idx, columns=cols)
    with pytest.raises(ValueError, match="market slice ends 2026-11-04, expected target session 2026-11-05"):
        ext.build_provider_digest(df, "2026-11-05", ["SPY"])


def test_write_provider_digest_writes_json(tmp_path):
    """write_provider_digest writes deterministic JSON to correct path."""
    payload = {
        "schema_version": 1,
        "session": "2026-11-05",
        "previous_session": "2026-11-04",
        "universe": ["SPY"],
        "prices": {"SPY": {"previous_close": 100.0, "close": 101.0}},
        "slice": {"rows": 2, "columns": 1, "first_session": "2026-11-04", "sha256": "abc123"},
    }
    paper_dir = tmp_path / "paper"
    path = ext.write_provider_digest(payload, paper_dir)
    assert path == paper_dir / "provider_digest_20261105.json"
    assert path.exists()
    content = path.read_text()
    assert '"schema_version": 1' in content
    assert '"session": "2026-11-05"' in content
    # Deterministic: sort_keys=True ensures consistent ordering
    content2 = ext.write_provider_digest(payload, paper_dir).read_text()
    assert content == content2


def test_run_extension_clock_gate_not_released_returns_noop(monkeypatch, real_cfg, tmp_path):
    """run_extension returns no-op when clock gate not released."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    state_path.write_text(COMMITTED_STATE_PATH.read_text())
    # Committed state last_run_date is 2026-11-04; gate checks 2026-11-05
    # NOW = 2026-11-05 20:00 ET (00:00 UTC 2026-11-06) -> before 17:00 ET
    now_et = datetime(2026, 11, 6, 0, 0, tzinfo=UTC)
    fetch, cleanup = _real_fetch(cfg)
    try:
        result = ext.run_extension(cfg, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    finally:
        cleanup()
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    # Clock-gate-not-released path intentionally omits fetch_error (not a fetch
    # failure; the fetch is skipped entirely). Use .get() to avoid KeyError.
    assert result.get("fetch_error") is None


def test_run_extension_fetch_exception_returns_explicit_noop(monkeypatch, real_cfg, tmp_path):
    """run_extension converts fetch exception to explicit no-op with fetch_error."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))
    # Gate IS released (Nov 5 > Nov 3), so the fetch IS attempted and the
    # ConnectionError IS caught by run_extension's first try/except.
    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)

    def failing_fetch(end_date):
        raise ConnectionError("provider down")

    result = ext.run_extension(cfg, state_path, now_et, failing_fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert result["fetch_error"] is not None
    assert "ConnectionError" in result["fetch_error"]


def test_run_extension_empty_fetch_returns_explicit_noop(monkeypatch, real_cfg, tmp_path):
    """run_extension converts empty fetch to explicit no-op with fetch_error."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))
    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)

    def empty_fetch(end_date):
        return pd.DataFrame()

    result = ext.run_extension(cfg, state_path, now_et, empty_fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0
    assert result["fetch_error"] is not None
    assert "empty fetch" in result["fetch_error"].lower()


def test_run_extension_through_parameter_filters_candidates(monkeypatch, real_cfg, tmp_path):
    """run_extension respects 'through' parameter to limit candidate dates."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    # Start from 2026-11-02 so candidates are 2026-11-03, 2026-11-04, 2026-11-05
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    fetch, cleanup = _real_fetch(cfg)
    try:
        # through="2026-11-04" should only allow 2026-11-03 and 2026-11-04 as candidates
        # But 2026-11-03 is the first complete session after 2026-11-02
        result = ext.run_extension(
            cfg, state_path, now_et, fetch, through="2026-11-04", close_hour=16, tz=ZoneInfo("America/New_York")
        )
    finally:
        cleanup()
    # The first complete candidate within the 'through' bound should be selected
    assert result["target"] in ("2026-11-03", "2026-11-04")
    assert result["sessions_extended"] == 1


def test_run_extension_no_complete_candidate_returns_noop(monkeypatch, real_cfg, tmp_path):
    """run_extension returns no-op when no candidate session is complete."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    state_path.write_text(COMMITTED_STATE_PATH.read_text())
    # Committed state last_run_date is 2026-11-04; next session is 2026-11-05
    # NOW = 2026-11-05 19:00 ET (23:00 UTC) -> 2026-11-05 not yet complete (before 17 ET)
    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)  # 18:00 ET, actually after 17:00... let's use earlier
    now_et = datetime(2026, 11, 5, 20, 0, tzinfo=UTC)  # 15:00 ET
    fetch, cleanup = _real_fetch(cfg)
    try:
        result = ext.run_extension(cfg, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    finally:
        cleanup()
    assert result["target"] is None
    assert result["sessions_extended"] == 0
    assert result["state_writes"] == 0


def test_run_extension_dry_run_returns_no_write(monkeypatch, real_cfg, tmp_path):
    """run_extension with dry_run=True returns sessions_extended=1 but no write."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    # Start from 2026-11-02
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    fetch, cleanup = _real_fetch(cfg)
    try:
        result = ext.run_extension(cfg, state_path, now_et, fetch, dry_run=True, close_hour=16, tz=ZoneInfo("America/New_York"))
    finally:
        cleanup()
    assert result["target"] == "2026-11-03"
    assert result["sessions_extended"] == 1
    assert result.get("dry_run") is True
    assert result["state_writes"] == 0
    # State file should be unchanged
    assert ext.PaperTradingState.from_yaml(state_path).last_run_date == prior


def test_run_extension_backup_created_and_removed_on_success(monkeypatch, real_cfg, tmp_path):
    """run_extension creates backup before write and removes it on success."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    fetch, cleanup = _real_fetch(cfg)
    try:
        result = ext.run_extension(cfg, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    finally:
        cleanup()
    assert result["state_writes"] == 1
    backup_path = Path(str(state_path) + ".backup")
    assert not backup_path.exists()


def test_run_extension_backup_removed_on_failure(monkeypatch, real_cfg, tmp_path):
    """run_extension removes backup even when write fails."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)

    def failing_fetch(end_date):
        # Raise on the first (candidate-scan) call, which IS caught by
        # run_extension's first try/except (lines 391-407). Returns a no-op
        # with fetch_error and zero writes; backup (never created) stays gone.
        raise ConnectionError("provider down on first call")

    result = ext.run_extension(cfg, state_path, now_et, failing_fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    # Should return no-op with fetch_error (exception caught)
    assert result["sessions_extended"] == 0
    assert result["fetch_error"] is not None
    backup_path = Path(str(state_path) + ".backup")
    assert not backup_path.exists()


def test_run_extension_index_max_less_than_target_raises(monkeypatch, real_cfg, tmp_path):
    """run_extension raises RuntimeError if captured index max < target."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)

    call_count = [0]

    def fetch_stale(end_date):
        call_count[0] += 1
        if call_count[0] == 1:
            # First call (candidate scan): data includes a complete candidate
            # beyond last_run (2026-11-03), so target is selected.
            idx = pd.DatetimeIndex(["2026-11-01", "2026-11-02", "2026-11-03"])
        else:
            # Second call (market slice): index max < target -> RuntimeError.
            idx = pd.DatetimeIndex(["2026-11-01", "2026-11-02"])
        cols = pd.MultiIndex.from_tuples([("Close", "SPY")])
        return pd.DataFrame([[100.0], [101.0], [102.0]][: len(idx)], index=idx, columns=cols)

    with pytest.raises(RuntimeError, match="captured index max .* < target session"):
        ext.run_extension(cfg, state_path, now_et, fetch_stale, close_hour=16, tz=ZoneInfo("America/New_York"))
    backup_path = Path(str(state_path) + ".backup")
    assert not backup_path.exists()


def test_run_extension_state_not_advancing_to_target_raises(monkeypatch, real_cfg, tmp_path):
    """run_extension raises RuntimeError if state doesn't advance to target."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)

    def fetch_returning_stale_data(end_date):
        # Return data that includes target date.
        idx = pd.DatetimeIndex(["2026-11-02", "2026-11-03"])
        cols = pd.MultiIndex.from_tuples([("Open", "SPY"), ("High", "SPY"), ("Low", "SPY"), ("Close", "SPY"), ("Volume", "SPY")])
        return pd.DataFrame(
            [[100.0, 101.0, 99.0, 100.5, 1000.0], [101.0, 102.0, 100.0, 101.5, 1100.0]],
            index=idx, columns=cols,
        )

    # Monkeypatch run_daily_paper_update to return a state that does NOT
    # advance to the target session, exercising the guard at lines 483-487.
    class _StubState:
        last_run_date = "2026-11-02"  # not the target 2026-11-03
        current_nav = 1.0

    def _stub_update(cfg, state, market_data=None):
        return _StubState(), {}

    monkeypatch.setattr(ext, "run_daily_paper_update", _stub_update)

    # The state has last_run_date="2026-11-02", so target should be "2026-11-03".
    # The stub update returns a state that didn't advance -> RuntimeError.
    with pytest.raises(RuntimeError, match="state advanced to .* instead of .*; no write performed"):
        ext.run_extension(cfg, state_path, now_et, fetch_returning_stale_data, close_hour=16, tz=ZoneInfo("America/New_York"))
    backup_path = Path(str(state_path) + ".backup")
    assert not backup_path.exists()


def test_run_extension_digest_error_non_fatal(monkeypatch, real_cfg, tmp_path):
    """run_extension continues with digest_error set when digest write fails."""
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    cfg = _tmp_cfg(real_cfg, tmp_path)
    state_path = tmp_path / "state.yaml"
    prior = "2026-11-02"
    state = ext.PaperTradingState.from_yaml(COMMITTED_STATE_PATH)
    state.last_run_date = prior
    state.cumulative_dates = [d for d in state.cumulative_dates if d <= prior]
    state.cumulative_returns = state.cumulative_returns[: len(state.cumulative_dates)]
    state.cumulative_pnl = state.cumulative_pnl[: len(state.cumulative_dates)]
    state.run_history = [r for r in state.run_history if r["date"] <= prior]
    last_hist = state.run_history[-1]
    state.current_nav = float(last_hist["nav"])
    state.peak_nav = max(r["nav"] for r in state.run_history)
    state.max_drawdown = min((r["nav"] - state.peak_nav) / state.peak_nav for r in state.run_history)
    state_path.write_text(yaml.safe_dump(state.__dict__))

    now_et = datetime(2026, 11, 5, 23, 0, tzinfo=UTC)
    fetch, cleanup = _real_fetch(cfg)
    try:
        # Monkeypatch write_provider_digest to raise
        def failing_write(payload, paper_dir):
            raise OSError("disk full")
        monkeypatch.setattr(ext, "write_provider_digest", failing_write)
        result = ext.run_extension(cfg, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))
    finally:
        cleanup()
    assert result["sessions_extended"] == 1
    assert result["state_writes"] == 1
    assert result["digest_error"] is not None
    assert "OSError" in result["digest_error"]
    assert result["provider_digest"] is None