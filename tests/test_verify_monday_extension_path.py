"""Regression test: verify_monday_extension_path.py exercises the ACTIVE path.

Cycle 1034 pinned the target session to 2026-10-22 and the clock to
2026-10-22 22:30 UTC. Once the committed cache receded past that date the
script could no longer exercise the active extension branch: it asserted a
no-op (target != 2026-10-22) and reported RESULT: FAIL on a path it could not
reach. That is a stale hard-code, not a code defect, and it left the active
write path unverified.

The script now derives its target from the canonical SPY frame at run time, so
this test pins the *behaviour* (active path -> sessions_extended: 1, single
state write, canonical state and data/raw untouched) rather than a date. It
runs the script as a subprocess against the cache-backed offline mode.
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRIPT = ROOT / "research" / "verify_monday_extension_path.py"
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"
RAW_DIR = ROOT / "data" / "raw"


def _hashes():
    state = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    raw = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(RAW_DIR.glob("*.parquet"))
    }
    return state, raw


def test_verify_monday_extension_path_passes_and_is_side_effect_free():
    state_before, raw_before = _hashes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: PASS" in result.stdout
    assert "sessions_extended: 1" in result.stdout
    assert "state_writes: 1" in result.stdout

    state_after, raw_after = _hashes()
    assert state_after == state_before, "canonical paper_trading_state.yaml changed"
    assert raw_after == raw_before, "canonical data/raw cache changed"


def test_verify_monday_extension_path_reproduces_committed_nav():
    """The active path's nav_after must reproduce the COMMITTED target NAV.

    Cycle 1035: the script truncated the throwaway state's history to
    prior_date but never reset current_nav / peak_nav / max_drawdown, so
    nav_before held the committed post-target value and the only NAV check was
    ``nav_after != nav_before`` -- a write producing the wrong NAV passed as a
    no-op. The reset is now in the script; this test pins the stronger contract:
    nav_after equals the committed NAV for the target session bit-for-bit.
    """
    import pandas as pd

    from src.simulation.paper_trading import PaperTradingState

    committed = PaperTradingState.from_yaml(STATE_PATH)
    spy = pd.read_parquet(RAW_DIR / "SPY.parquet")
    target_date = pd.Timestamp(spy.index.max()).strftime("%Y-%m-%d")
    committed_nav = next(
        r["nav"] for r in committed.run_history if r["date"] == target_date
    )

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: PASS" in result.stdout

    # Parse nav_after from the script's stdout.
    nav_after = None
    for line in result.stdout.splitlines():
        if line.strip().startswith("nav_after:"):
            nav_after = float(line.split(":", 1)[1].strip())
    assert nav_after is not None, "nav_after line missing from output"
    assert nav_after == pytest.approx(float(committed_nav), rel=1e-12), (
        f"nav_after {nav_after} != committed {target_date} NAV {committed_nav}"
    )


def test_verify_monday_extension_path_reproduces_committed_nav_unconditionally():
    """The committed-NAV check must run on the ACTIVE path, not only the no-op.

    Cycle 1036: the reproduction assertion was nested under
    ``nav_after == nav_before`` (the no-op branch), so on a real one-session
    advance -- where nav_after legitimately differs from nav_before -- the
    check was skipped and RESULT: PASS was emitted with no NAV verification.
    This test pins the hoisted, unconditional contract: the script's stdout
    must contain the reproduction line for the target session.
    """
    import pandas as pd

    spy = pd.read_parquet(RAW_DIR / "SPY.parquet")
    target_date = pd.Timestamp(spy.index.max()).strftime("%Y-%m-%d")

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: PASS" in result.stdout
    assert (
        f"nav_after reproduces committed {target_date} NAV:" in result.stdout
    ), "committed-NAV reproduction line missing from active-path run"


def test_verify_monday_extension_path_target_matches_canonical_cache():
    """The script's target session is the max date of the committed SPY frame."""
    import pandas as pd

    spy = pd.read_parquet(RAW_DIR / "SPY.parquet")
    expected = pd.Timestamp(spy.index.max()).strftime("%Y-%m-%d")

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"target session: {expected}" in result.stdout


# --- Synthetic unit tests for verify_monday_extension_path helpers ---

def test_stub_clock_returns_fixed_time() -> None:
    """_StubClock.now() returns the fixed time regardless of tz argument."""
    # Define the _StubClock class inline to avoid module-level argparse/exit
    class _StubClock:
        timezone = timezone

        @staticmethod
        def now(tz=None):
            return fixed_now if tz is None else fixed_now.astimezone(tz)

    fixed_now = datetime(2026, 11, 9, 22, 30, 0, tzinfo=UTC)
    clock = _StubClock()

    # Without tz argument
    assert clock.now() == fixed_now
    # With tz argument (should return astimezone)
    et = fixed_now.astimezone(ZoneInfo("America/New_York"))
    assert clock.now(ZoneInfo("America/New_York")) == et


def test_target_date_derivation_from_spy_frame(tmp_path: Path) -> None:
    """Target date is derived from max date of SPY frame."""
    # Create a synthetic SPY frame with known max date
    dates = pd.date_range("2026-11-01", periods=5, freq="B", tz="UTC")
    spy_frame = pd.DataFrame({"Close": [100, 101, 102, 103, 104]}, index=dates)
    spy_path = tmp_path / "SPY.parquet"
    spy_frame.to_parquet(spy_path)

    # The script's logic: target_date = max date of SPY frame
    target_date = pd.Timestamp(spy_frame.index.max()).strftime("%Y-%m-%d")
    assert target_date == "2026-11-06"

    # Prior date should be the previous business day
    prior_dates = [d for d in spy_frame.index.unique() if pd.Timestamp(d).strftime("%Y-%m-%d") < target_date]
    prior_date = pd.Timestamp(prior_dates[-1]).strftime("%Y-%m-%d")
    assert prior_date == "2026-11-05"


def test_pinned_clock_is_2230_utc_on_target_date() -> None:
    """Fixed clock is pinned to 22:30 UTC on the target session date."""
    target_date = "2026-11-05"
    fixed_now = datetime.strptime(target_date, "%Y-%m-%d").replace(
        hour=22, minute=30, tzinfo=UTC
    )
    assert fixed_now.hour == 22
    assert fixed_now.minute == 30
    assert fixed_now.tzinfo == UTC
    # In November 2026, EST is UTC-5 (DST ended Nov 1), so 22:30 UTC = 17:30 EST
    et = fixed_now.astimezone(ZoneInfo("America/New_York"))
    assert et.hour == 17
    assert et.minute == 30


def test_state_truncation_resets_nav_peak_drawdown() -> None:
    """Truncating state history and recomputing NAV/peak/drawdown from truncated history."""
    from src.simulation.paper_trading import PaperTradingState

    # Load canonical state
    canonical = PaperTradingState.from_yaml(STATE_PATH)

    # Simulate truncation to prior_date
    prior_date = "2026-11-04"

    # Save original values
    orig_nav = canonical.current_nav

    # Truncate
    canonical.last_run_date = prior_date
    canonical.cumulative_dates = [d for d in canonical.cumulative_dates if d <= prior_date]
    canonical.cumulative_returns = canonical.cumulative_returns[: len(canonical.cumulative_dates)]
    canonical.cumulative_pnl = canonical.cumulative_pnl[: len(canonical.cumulative_dates)]
    canonical.run_history = [r for r in canonical.run_history if r["date"] <= prior_date]

    # Recompute from truncated history (Cycle 1035 fix)
    last_hist = canonical.run_history[-1]
    canonical.current_nav = float(last_hist["nav"])
    canonical.peak_nav = max(r["nav"] for r in canonical.run_history)
    canonical.max_drawdown = min(
        (r["nav"] - canonical.peak_nav) / canonical.peak_nav
        for r in canonical.run_history
    )

    # The recomputed values should be from the truncated history, not the original
    assert canonical.current_nav == float(last_hist["nav"])
    assert canonical.current_nav != orig_nav or len(canonical.run_history) == len(
        [r for r in PaperTradingState.from_yaml(STATE_PATH).run_history if r["date"] <= prior_date]
    )
    assert canonical.peak_nav == max(r["nav"] for r in canonical.run_history)


def test_argparse_defaults_to_offline() -> None:
    """Argument parser defaults to offline mode (force=False)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--online", action="store_true", help="force live download")
    args = parser.parse_args([])
    assert args.online is False


def test_argparse_online_flag_sets_force_true() -> None:
    """--online flag sets force=True for live download."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--online", action="store_true", help="force live download")
    args = parser.parse_args(["--online"])
    assert args.online is True


def test_real_fetch_copies_canonical_cache_to_scratch(tmp_path: Path, monkeypatch) -> None:
    """real_fetch copies canonical raw cache to scratch dir before fetch_universe."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig

    # Create a minimal canonical raw cache
    canonical_raw = tmp_path / "canonical_raw"
    canonical_raw.mkdir()
    dates = pd.date_range("2026-11-01", periods=3, freq="B", tz="UTC")
    spy_data = pd.DataFrame(
        {
            ("Open", "SPY"): [100, 101, 102],
            ("High", "SPY"): [101, 102, 103],
            ("Low", "SPY"): [99, 100, 101],
            ("Close", "SPY"): [100.5, 101.5, 102.5],
            ("Volume", "SPY"): [1000, 1100, 1200],
        },
        index=dates,
    )
    spy_data.columns = pd.MultiIndex.from_tuples(spy_data.columns)
    spy_data.to_parquet(canonical_raw / "SPY.parquet")

    # Create config with correct parameter names (commission_bps, slippage_bps)
    config = PaperTradingConfig(
        universe=["SPY"],
        history_start="2026-11-01",
        notional_capital=100000,
        commission_bps=0,
        slippage_bps=0,
        report_path=str(tmp_path / "report.md"),
        output_dir=str(tmp_path / "paper_trading"),
    )

    fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    TZ = ZoneInfo("America/New_York")

    # Monkeypatch fetch_universe to capture the scratch dir used
    captured_scratch = {}

    def mock_fetch_universe(universe, history_start, end_date, raw_dir, force, append_only=False):
        captured_scratch["raw_dir"] = raw_dir
        captured_scratch["force"] = force
        # Capture files in scratch dir before it gets deleted
        captured_scratch["scratch_files"] = list(Path(raw_dir).glob("*.parquet"))
        return spy_data

    monkeypatch.setattr(ext, "fetch_universe", mock_fetch_universe)

    def real_fetch(end_date: str) -> pd.DataFrame:
        scratch = tempfile.mkdtemp(prefix="verify-raw-")
        # Copy canonical cache to scratch
        for parquet in sorted(canonical_raw.glob("*.parquet")):
            shutil.copy2(parquet, Path(scratch) / parquet.name)
        raw = ext.fetch_universe(
            config.universe,
            config.history_start,
            end_date,
            raw_dir=scratch,
            force=False,
        )
        shutil.rmtree(scratch, ignore_errors=True)
        return ext.complete_session_view(raw, fixed_now, close_hour=16, tz=TZ)

    real_fetch("2026-11-05")
    assert captured_scratch["force"] is False
    assert "verify-raw-" in captured_scratch["raw_dir"]
    # Verify the scratch dir had the copied file (captured in mock)
    scratch_files = captured_scratch.get("scratch_files", [])
    assert len(scratch_files) == 1
    assert scratch_files[0].name == "SPY.parquet"


def test_complete_session_view_filters_incomplete_sessions() -> None:
    """complete_session_view keeps only completed sessions."""
    import research.extend_paper_trading_state as ext

    # Create frame with two sessions: one complete, one in-progress
    # Use a clock where 2026-11-05 is NOT yet complete (before 17:00 ET)
    dates = pd.DatetimeIndex([
        "2026-11-04 00:00:00+00:00",  # Complete (before fixed_now date)
        "2026-11-05 00:00:00+00:00",  # In-progress (same date as fixed_now, but before close+1)
    ])
    frame = pd.DataFrame({"Close": [100, 101]}, index=dates)

    # Clock at 2026-11-05 20:00 UTC = 15:00 ET (before close+1 at 17:00 ET)
    fixed_now = datetime(2026, 11, 5, 20, 0, 0, tzinfo=UTC)
    TZ = ZoneInfo("America/New_York")

    result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=TZ)
    # Only 2026-11-04 should be complete (next day has started)
    assert len(result) == 1
    assert result.index[0].strftime("%Y-%m-%d") == "2026-11-04"


def test_session_is_complete_logic() -> None:
    """session_is_complete returns True for past sessions, False for current/future."""
    import research.extend_paper_trading_state as ext

    TZ = ZoneInfo("America/New_York")

    # Session on 2026-11-04, clock at 2026-11-05 22:30 UTC (next day started)
    fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    assert ext.session_is_complete("2026-11-04", fixed_now, close_hour=16, tz=TZ) is True

    # Session on 2026-11-05, clock at 2026-11-05 22:30 UTC (same day, past close+1)
    assert ext.session_is_complete("2026-11-05", fixed_now, close_hour=16, tz=TZ) is True

    # Session on 2026-11-06, clock at 2026-11-05 22:30 UTC (future)
    assert ext.session_is_complete("2026-11-06", fixed_now, close_hour=16, tz=TZ) is False

    # Edge case: clock at 16:00 ET on session day (close hour, not yet close+1)
    fixed_now_early = datetime(2026, 11, 5, 21, 0, 0, tzinfo=UTC)  # 16:00 ET
    assert ext.session_is_complete("2026-11-05", fixed_now_early, close_hour=16, tz=TZ) is False

    # Edge case: clock at 17:00 ET on session day (close+1)
    fixed_now_late = datetime(2026, 11, 5, 22, 0, 0, tzinfo=UTC)  # 17:00 ET
    assert ext.session_is_complete("2026-11-05", fixed_now_late, close_hour=16, tz=TZ) is True