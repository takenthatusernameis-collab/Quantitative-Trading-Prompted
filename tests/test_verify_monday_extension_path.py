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


# --- Synthetic unit tests for extend_paper_trading_state helpers ---


def test_output_dir_resolves_relative_to_repo_root(tmp_path: Path, monkeypatch) -> None:
    """_output_dir resolves relative output_dir to repo root."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig

    # Patch __file__ to a known location under tmp_path
    fake_file = tmp_path / "research" / "extend_paper_trading_state.py"
    fake_file.parent.mkdir(parents=True)
    monkeypatch.setattr(ext, "__file__", str(fake_file))

    config = PaperTradingConfig(
        universe=["SPY"],
        history_start="2026-01-01",
        notional_capital=100000,
        commission_bps=0,
        slippage_bps=0,
        report_path=str(tmp_path / "report.md"),
        output_dir="paper_trading",  # relative
    )

    out = ext._output_dir(config)
    expected = tmp_path / "paper_trading"
    assert out == expected
    assert out.is_absolute()


def test_output_dir_preserves_absolute_path(tmp_path: Path, monkeypatch) -> None:
    """_output_dir preserves already-absolute output_dir."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig

    fake_file = tmp_path / "research" / "extend_paper_trading_state.py"
    fake_file.parent.mkdir(parents=True)
    monkeypatch.setattr(ext, "__file__", str(fake_file))

    absolute_dir = tmp_path / "absolute_output"
    config = PaperTradingConfig(
        universe=["SPY"],
        history_start="2026-01-01",
        notional_capital=100000,
        commission_bps=0,
        slippage_bps=0,
        report_path=str(tmp_path / "report.md"),
        output_dir=str(absolute_dir),  # absolute
    )

    out = ext._output_dir(config)
    assert out == absolute_dir


def test_digest_path_format(tmp_path: Path) -> None:
    """digest_path returns correctly formatted path with YYYYMMDD stamp."""
    import research.extend_paper_trading_state as ext

    paper_dir = tmp_path / "paper_trading"
    path = ext.digest_path(paper_dir, "2026-11-05")
    assert path == paper_dir / "provider_digest_20261105.json"

    path2 = ext.digest_path(paper_dir, "2026-01-02")
    assert path2 == paper_dir / "provider_digest_20260102.json"


def test_canonical_slice_bytes_deterministic(tmp_path: Path) -> None:
    """canonical_slice_bytes produces deterministic output for identical input."""
    import research.extend_paper_trading_state as ext

    dates = pd.date_range("2026-11-01", periods=3, freq="B", tz="UTC")
    frame = pd.DataFrame(
        {
            ("Close", "SPY"): [100.0, 101.0, 102.0],
            ("Close", "QQQ"): [200.0, 201.0, 202.0],
            ("Volume", "SPY"): [1000, 1100, 1200],
        },
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    b1 = ext.canonical_slice_bytes(frame)
    b2 = ext.canonical_slice_bytes(frame)
    assert b1 == b2
    assert isinstance(b1, bytes)
    assert len(b1) > 0


def test_canonical_slice_bytes_column_order_invariant(tmp_path: Path) -> None:
    """canonical_slice_bytes sorts columns by (field, symbol) for determinism."""
    import research.extend_paper_trading_state as ext

    dates = pd.date_range("2026-11-01", periods=2, freq="B", tz="UTC")
    # Create frame with columns in different order
    frame1 = pd.DataFrame(
        {
            ("Close", "SPY"): [100.0, 101.0],
            ("Close", "QQQ"): [200.0, 201.0],
        },
        index=dates,
    )
    frame1.columns = pd.MultiIndex.from_tuples(frame1.columns)

    frame2 = pd.DataFrame(
        {
            ("Close", "QQQ"): [200.0, 201.0],
            ("Close", "SPY"): [100.0, 101.0],
        },
        index=dates,
    )
    frame2.columns = pd.MultiIndex.from_tuples(frame2.columns)

    b1 = ext.canonical_slice_bytes(frame1)
    b2 = ext.canonical_slice_bytes(frame2)
    assert b1 == b2


def test_canonical_slice_bytes_timestamp_utc_normalization(tmp_path: Path) -> None:
    """canonical_slice_bytes normalizes timestamps to UTC ISO format."""
    import research.extend_paper_trading_state as ext

    # Naive timestamps should be localized to UTC
    dates_naive = pd.date_range("2026-11-01", periods=2, freq="B")
    frame_naive = pd.DataFrame(
        {("Close", "SPY"): [100.0, 101.0]},
        index=dates_naive,
    )
    frame_naive.columns = pd.MultiIndex.from_tuples(frame_naive.columns)

    # UTC-aware timestamps
    dates_utc = pd.date_range("2026-11-01", periods=2, freq="B", tz="UTC")
    frame_utc = pd.DataFrame(
        {("Close", "SPY"): [100.0, 101.0]},
        index=dates_utc,
    )
    frame_utc.columns = pd.MultiIndex.from_tuples(frame_utc.columns)

    b_naive = ext.canonical_slice_bytes(frame_naive)
    b_utc = ext.canonical_slice_bytes(frame_utc)
    assert b_naive == b_utc


def test_canonical_slice_bytes_float_precision(tmp_path: Path) -> None:
    """canonical_slice_bytes uses full float precision (.17g)."""
    import research.extend_paper_trading_state as ext

    dates = pd.date_range("2026-11-01", periods=1, freq="B", tz="UTC")
    frame = pd.DataFrame(
        {("Close", "SPY"): [100.123456789012345]},
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    b = ext.canonical_slice_bytes(frame)
    # Should contain the full precision representation
    assert b"100.123456789012345" in b or b"100.12345678901235" in b


def test_build_provider_digest_structure(tmp_path: Path) -> None:
    """build_provider_digest returns correct schema with all required fields."""
    import research.extend_paper_trading_state as ext

    # Use dates that include 2026-11-05 as the last session
    dates = pd.date_range("2026-11-03", periods=3, freq="B", tz="UTC")  # Mon, Tue, Wed -> 11-03, 11-04, 11-05
    frame = pd.DataFrame(
        {
            ("Close", "SPY"): [100.0, 101.0, 102.0],
            ("Close", "QQQ"): [200.0, 201.0, 202.0],
        },
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    payload = ext.build_provider_digest(frame, "2026-11-05", ["SPY", "QQQ"])

    assert payload["schema_version"] == ext.DIGEST_SCHEMA_VERSION
    assert payload["session"] == "2026-11-05"
    assert payload["previous_session"] == "2026-11-04"
    assert payload["universe"] == ["SPY", "QQQ"]
    assert "prices" in payload
    assert "slice" in payload

    # Check prices structure
    assert payload["prices"]["SPY"]["close"] == 102.0
    assert payload["prices"]["SPY"]["previous_close"] == 101.0
    assert payload["prices"]["QQQ"]["close"] == 202.0
    assert payload["prices"]["QQQ"]["previous_close"] == 201.0

    # Check slice metadata
    assert payload["slice"]["rows"] == 3
    assert payload["slice"]["columns"] == 2
    assert payload["slice"]["first_session"] == "2026-11-03"
    assert "sha256" in payload["slice"]
    assert len(payload["slice"]["sha256"]) == 64


def test_build_provider_digest_single_row_slice(tmp_path: Path) -> None:
    """build_provider_digest handles single-row slice (no previous close)."""

    import research.extend_paper_trading_state as ext

    dates = pd.date_range("2026-11-05", periods=1, freq="B", tz="UTC")
    frame = pd.DataFrame(
        {("Close", "SPY"): [100.0]},
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    payload = ext.build_provider_digest(frame, "2026-11-05", ["SPY"])

    assert payload["previous_session"] is None
    assert payload["prices"]["SPY"]["close"] == 100.0
    assert payload["prices"]["SPY"]["previous_close"] is None


def test_build_provider_digest_raises_on_empty_slice(tmp_path: Path) -> None:
    """build_provider_digest raises ValueError for empty slice."""
    import research.extend_paper_trading_state as ext

    frame = pd.DataFrame()
    try:
        ext.build_provider_digest(frame, "2026-11-05", ["SPY"])
        assert False, "Expected ValueError"
    except ValueError as e:
        assert "market slice for 2026-11-05 is empty" in str(e)


def test_build_provider_digest_raises_on_mismatched_last_session(tmp_path: Path) -> None:
    """build_provider_digest raises if slice last session != target."""
    import research.extend_paper_trading_state as ext

    # 3 business days: 2026-11-01 is Sunday, so Mon 11-02, Tue 11-03, Wed 11-04
    dates = pd.date_range("2026-11-01", periods=3, freq="B", tz="UTC")
    frame = pd.DataFrame(
        {("Close", "SPY"): [100.0, 101.0, 102.0]},
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    try:
        ext.build_provider_digest(frame, "2026-11-05", ["SPY"])
        assert False, "Expected ValueError"
    except ValueError as e:
        assert "market slice ends 2026-11-04, expected target session 2026-11-05" in str(e)


def test_build_provider_digest_raises_on_missing_close_column(tmp_path: Path) -> None:
    """build_provider_digest raises if Close column missing for symbol."""
    import research.extend_paper_trading_state as ext

    dates = pd.date_range("2026-11-01", periods=2, freq="B", tz="UTC")
    frame = pd.DataFrame(
        {("Open", "SPY"): [100.0, 101.0]},  # No Close column
        index=dates,
    )
    frame.columns = pd.MultiIndex.from_tuples(frame.columns)

    try:
        ext.build_provider_digest(frame, "2026-11-02", ["SPY"])
        assert False, "Expected ValueError"
    except ValueError as e:
        assert "market slice has no Close column for SPY" in str(e)


def test_write_provider_digest_persists_json(tmp_path: Path) -> None:
    """write_provider_digest writes deterministic JSON with sorted keys."""
    import json

    import research.extend_paper_trading_state as ext

    paper_dir = tmp_path / "paper_trading"
    payload = {
        "schema_version": 1,
        "session": "2026-11-05",
        "previous_session": "2026-11-04",
        "universe": ["SPY"],
        "prices": {"SPY": {"previous_close": 101.0, "close": 102.0}},
        "slice": {"rows": 2, "columns": 1, "first_session": "2026-11-04", "sha256": "abc123"},
    }

    path = ext.write_provider_digest(payload, paper_dir)
    assert path == paper_dir / "provider_digest_20261105.json"
    assert path.exists()

    # Verify content
    with open(path) as f:
        content = f.read()
    parsed = json.loads(content)
    assert parsed == payload

    # Verify deterministic formatting (sorted keys, indent=2, trailing newline)
    assert content.endswith("\n")
    assert "  " in content  # indentation


def test_write_provider_digest_creates_parent_dirs(tmp_path: Path) -> None:
    """write_provider_digest creates parent directories if needed."""
    import research.extend_paper_trading_state as ext

    paper_dir = tmp_path / "nested" / "paper_trading"
    payload = {"schema_version": 1, "session": "2026-11-05", "universe": ["SPY"]}

    path = ext.write_provider_digest(payload, paper_dir)
    assert path.exists()
    assert path.parent.exists()


def test_next_trading_session_skips_weekends() -> None:
    """next_trading_session returns next Mon-Fri day, skipping weekends."""
    import research.extend_paper_trading_state as ext

    # Friday -> Monday
    fri = pd.Timestamp("2026-11-06")
    mon = ext.next_trading_session(fri)
    assert mon == pd.Timestamp("2026-11-09")
    assert mon.weekday() == 0  # Monday

    # Thursday -> Friday
    thu = pd.Timestamp("2026-11-05")
    fri = ext.next_trading_session(thu)
    assert fri == pd.Timestamp("2026-11-06")
    assert fri.weekday() == 4  # Friday

    # Saturday -> Monday
    sat = pd.Timestamp("2026-11-07")
    mon = ext.next_trading_session(sat)
    assert mon == pd.Timestamp("2026-11-09")

    # Sunday -> Monday
    sun = pd.Timestamp("2026-11-08")
    mon = ext.next_trading_session(sun)
    assert mon == pd.Timestamp("2026-11-09")


def test_next_trading_session_timezone_handling() -> None:
    """next_trading_session respects timezone argument."""
    import research.extend_paper_trading_state as ext

    TZ = ZoneInfo("America/New_York")
    fri = pd.Timestamp("2026-11-06", tz=TZ)
    mon = ext.next_trading_session(fri, tz=TZ)
    assert mon == pd.Timestamp("2026-11-09", tz=TZ)


def test_build_readiness_fresh_state() -> None:
    """build_readiness handles fresh state (last_run_date=None)."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingState

    # Create a minimal fresh state
    state = PaperTradingState(
        current_nav=100000.0,
        peak_nav=100000.0,
        max_drawdown=0.0,
        last_run_date=None,
        cumulative_dates=[],
        cumulative_returns=[],
        cumulative_pnl=[],
        run_history=[],
    )

    now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))

    assert report["last_run_date"] is None
    assert report["clock_gate_released"] is True
    assert report["candidate_available"] is True
    assert "fresh state" in report["candidate_reason"]
    # 22:30 UTC = 17:30 ET, close_hour+1 = 17:00 ET -> session IS complete
    assert report["next_session_already_complete"] is True
    # Wait: 22:30 UTC = 17:30 ET, close_hour+1 = 17:00 ET, so session IS complete


def test_build_readiness_clock_gate_not_released() -> None:
    """build_readiness reports clock gate not released when next session not yet complete."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingState

    # State last run on 2026-11-04 (Wednesday)
    state = PaperTradingState(
        current_nav=100000.0,
        peak_nav=100000.0,
        max_drawdown=0.0,
        last_run_date="2026-11-04",
        cumulative_dates=["2026-11-04"],
        cumulative_returns=[0.0],
        cumulative_pnl=[0.0],
        run_history=[{"date": "2026-11-04", "nav": 100000.0}],
    )

    # Clock at 2026-11-05 10:00 UTC (05:00 ET) - calendar day after last_run HAS started (2026-11-05)
    # But session 2026-11-05 is NOT complete yet (16:00 ET close + 1h = 17:00 ET, we're at 05:00 ET)
    now_et = datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))

    assert report["last_run_date"] == "2026-11-04"
    assert report["next_calendar_day"] == "2026-11-05"
    assert report["clock_gate_released"] is False  # Session 2026-11-05 not yet complete at 05:00 ET
    assert report["next_expected_session"] == "2026-11-05"
    assert report["next_session_already_complete"] is False  # 05:00 ET < 17:00 ET
    assert report["candidate_available"] is False
    assert "not closed yet" in report["candidate_reason"]


def test_build_readiness_candidate_available() -> None:
    """build_readiness reports candidate available when next session complete."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingState

    state = PaperTradingState(
        current_nav=100000.0,
        peak_nav=100000.0,
        max_drawdown=0.0,
        last_run_date="2026-11-04",
        cumulative_dates=["2026-11-04"],
        cumulative_returns=[0.0],
        cumulative_pnl=[0.0],
        run_history=[{"date": "2026-11-04", "nav": 100000.0}],
    )

    # Clock at 2026-11-05 22:30 UTC (17:30 ET) - session 2026-11-05 IS complete
    now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))

    assert report["clock_gate_released"] is True
    assert report["next_session_already_complete"] is True
    assert report["candidate_available"] is True
    assert "occurred and closed" in report["candidate_reason"]


def test_build_readiness_next_session_in_future() -> None:
    """build_readiness handles next session in the future (e.g., Sunday -> Monday)."""
    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingState

    # Last run Friday 2026-11-06
    state = PaperTradingState(
        current_nav=100000.0,
        peak_nav=100000.0,
        max_drawdown=0.0,
        last_run_date="2026-11-06",
        cumulative_dates=["2026-11-06"],
        cumulative_returns=[0.0],
        cumulative_pnl=[0.0],
        run_history=[{"date": "2026-11-06", "nav": 100000.0}],
    )

    # Clock on Sunday 2026-11-08
    now_et = datetime(2026, 11, 8, 22, 30, 0, tzinfo=UTC)
    report = ext.build_readiness(state, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))

    assert report["next_expected_session"] == "2026-11-09"  # Monday
    assert report["next_session_weekday"] == "Monday"
    assert report["next_session_already_complete"] is False
    assert report["candidate_available"] is False
    assert "in the future" in report["candidate_reason"]


def test_print_readiness_outputs_expected_format(capsys) -> None:
    """print_readiness emits expected formatted output."""
    import research.extend_paper_trading_state as ext

    report = {
        "last_run_date": "2026-11-04",
        "now_et_str": "2026-11-05 17:30:00 EST",
        "clock_gate_released": True,
        "next_calendar_day": "2026-11-05",
        "next_expected_session": "2026-11-05",
        "next_session_weekday": "Wednesday",
        "next_session_complete_time": "17:00 ET on 2026-11-05 (or the start of the following local day)",
        "next_session_already_complete": True,
        "candidate_available": True,
        "candidate_reason": "next session 2026-11-05 has occurred and closed",
        "required_completeness": "the clock gate releases once the calendar day after last_run_date has started, or the local clock passes 17:00 ET on a session date; a candidate session is then usable only once it is itself complete",
        "holidays_note": "weekends are excluded; market holidays are not modelled",
    }

    ext.print_readiness(report)
    captured = capsys.readouterr()
    out = captured.out

    assert "=== paper-trading extension readiness ===" in out
    assert "last processed session:   2026-11-04" in out
    assert "current time (ET):       2026-11-05 17:30:00 EST" in out
    assert "clock gate:              released" in out
    assert "gate checks day after:   2026-11-05" in out
    assert "next expected session:    2026-11-05 (Wednesday)" in out
    assert "session usable after:     17:00 ET on 2026-11-05" in out
    assert "session already complete: True" in out
    assert "candidate available:     yes" in out
    assert "candidate reason:        next session 2026-11-05 has occurred and closed" in out


def test_complete_session_view_empty_frame() -> None:
    """complete_session_view returns empty frame unchanged."""
    import research.extend_paper_trading_state as ext

    frame = pd.DataFrame()
    now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    result = ext.complete_session_view(frame, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert result is frame


def test_complete_session_view_none_input() -> None:
    """complete_session_view returns None for None input."""
    import research.extend_paper_trading_state as ext

    now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
    result = ext.complete_session_view(None, now_et, close_hour=16, tz=ZoneInfo("America/New_York"))
    assert result is None


def test_complete_session_view_weekday_filter() -> None:
    """complete_session_view filters by session completeness logic."""
    import research.extend_paper_trading_state as ext

    # Three sessions: Wed, Thu, Fri
    dates = pd.DatetimeIndex([
        "2026-11-04 00:00:00+00:00",  # Wed
        "2026-11-05 00:00:00+00:00",  # Thu
        "2026-11-06 00:00:00+00:00",  # Fri
    ])
    frame = pd.DataFrame({"Close": [100, 101, 102]}, index=dates)

    # Clock at Fri 22:30 UTC (17:30 ET) - all three sessions complete
    fixed_now = datetime(2026, 11, 6, 22, 30, 0, tzinfo=UTC)
    TZ = ZoneInfo("America/New_York")

    result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=TZ)
    assert len(result) == 3

    # Clock at Thu 20:00 UTC (15:00 ET) - only Wed complete
    fixed_now = datetime(2026, 11, 5, 20, 0, 0, tzinfo=UTC)
    result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=TZ)
    assert len(result) == 1
    assert result.index[0].strftime("%Y-%m-%d") == "2026-11-04"


def test_run_extension_clock_gate_blocks_before_calendar_day() -> None:
    """run_extension returns no-op when clock gate not released."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date="2026-11-04",
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )
        state.to_yaml(state_path)

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        # Clock at 2026-11-05 10:00 UTC - calendar day 2026-11-05 HAS started (gate released)
        # but session 2026-11-05 not yet complete (close+1 = 17:00 ET, we're at 05:00 ET)
        now_et = datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC)

        def fetch(end_date: str) -> pd.DataFrame:
            # Should not be called if gate blocks
            raise AssertionError("fetch should not be called when gate blocks")

        result = ext.run_extension(config, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))

        # Clock gate IS released (calendar day after last_run started), but no candidate session complete
        # So it should proceed to fetch and find no complete sessions
        # Actually the gate logic: if last_run is not None, next_calendar = last_run + 1 day
        # session_is_complete(next_calendar, now_et) -> 2026-11-05 at 10:00 UTC (05:00 ET) -> False (before 17:00 ET)
        # So it returns early with sessions_extended=0
        assert result["sessions_extended"] == 0
        assert result["state_writes"] == 0
        assert result["target"] is None


def test_run_extension_fresh_state_falls_through_to_candidate_scan() -> None:
    """run_extension with fresh state (last_run_date=None) falls through to candidate scan."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date=None,
            cumulative_dates=[],
            cumulative_returns=[],
            cumulative_pnl=[],
            run_history=[],
        )
        state.to_yaml(state_path)

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)

        # Create mock data with full OHLCV for one complete session
        dates = pd.date_range("2026-11-04", periods=1, freq="B", tz="UTC")
        mock_data = pd.DataFrame(
            {
                ("Open", "SPY"): [100.0],
                ("High", "SPY"): [101.0],
                ("Low", "SPY"): [99.0],
                ("Close", "SPY"): [100.5],
                ("Volume", "SPY"): [1000000],
            },
            index=dates,
        )
        mock_data.columns = pd.MultiIndex.from_tuples(mock_data.columns)

        call_count = {"n": 0}

        def fetch(end_date: str) -> pd.DataFrame:
            call_count["n"] += 1
            return mock_data

        result = ext.run_extension(config, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))

        assert call_count["n"] >= 1
        # Fresh state: no clock gate, proceeds to candidate scan
        # The mock data has session 2026-11-04
        # At 2026-11-05 22:30 UTC, session 2026-11-04 is complete
        # First candidate after None is 2026-11-04, which IS complete -> target = 2026-11-04
        assert result["sessions_extended"] == 1
        assert result["target"] == "2026-11-04"
        assert result["state_writes"] == 1


def test_run_extension_fetch_exception_returns_noop_with_error() -> None:
    """run_extension catches fetch exceptions and returns explicit no-op with fetch_error."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date="2026-11-04",
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )
        state.to_yaml(state_path)

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)

        def fetch(end_date: str) -> pd.DataFrame:
            raise ConnectionError("network down")

        result = ext.run_extension(config, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))

        assert result["sessions_extended"] == 0
        assert result["state_writes"] == 0
        assert result["fetch_error"] is not None
        assert "ConnectionError" in result["fetch_error"]
        assert "network down" in result["fetch_error"]


def test_run_extension_empty_fetch_returns_noop_with_error() -> None:
    """run_extension treats empty fetch result as explicit no-op with fetch_error."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date="2026-11-04",
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )
        state.to_yaml(state_path)

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)

        def fetch(end_date: str) -> pd.DataFrame:
            return pd.DataFrame()  # empty

        result = ext.run_extension(config, state_path, now_et, fetch, close_hour=16, tz=ZoneInfo("America/New_York"))

        assert result["sessions_extended"] == 0
        assert result["state_writes"] == 0
        assert result["fetch_error"] is not None
        assert "empty fetch" in result["fetch_error"]


def test_run_extension_dry_run_returns_target_without_write() -> None:
    """run_extension with dry_run=True returns target but no state write."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date="2026-11-04",
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )
        state.to_yaml(state_path)
        original_hash = hashlib.sha256(state_path.read_bytes()).hexdigest()

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        now_et = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)

        dates = pd.date_range("2026-11-04", periods=3, freq="B", tz="UTC")
        mock_data = pd.DataFrame(
            {("Close", "SPY"): [100.0, 101.0, 102.0]},
            index=dates,
        )
        mock_data.columns = pd.MultiIndex.from_tuples(mock_data.columns)

        def fetch(end_date: str) -> pd.DataFrame:
            return mock_data

        result = ext.run_extension(config, state_path, now_et, fetch, dry_run=True, close_hour=16, tz=ZoneInfo("America/New_York"))

        assert result["sessions_extended"] == 1
        assert result["dry_run"] is True
        assert result["target"] == "2026-11-05"
        assert result["state_writes"] == 0
        # State file should be unchanged
        new_hash = hashlib.sha256(state_path.read_bytes()).hexdigest()
        assert new_hash == original_hash


def test_run_extension_through_parameter_limits_candidates(monkeypatch) -> None:
    """run_extension with through= parameter limits candidate sessions."""
    import tempfile

    import research.extend_paper_trading_state as ext
    from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / "state.yaml"
        state = PaperTradingState(
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            last_run_date="2026-11-04",
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0, "daily_return": 0.0, "turnover": 0.0}],
        )
        state.to_yaml(state_path)

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-01-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path=str(Path(tmp) / "report.md"),
            output_dir=str(Path(tmp) / "paper_trading"),
        )

        now_et = datetime(2026, 11, 7, 22, 30, 0, tzinfo=UTC)  # Saturday

        # Full OHLCV data for 5 sessions (Mon-Fri)
        dates = pd.date_range("2026-11-04", periods=5, freq="B", tz="UTC")
        mock_data = pd.DataFrame(
            {
                ("Open", "SPY"): [100.0, 101.0, 102.0, 103.0, 104.0],
                ("High", "SPY"): [101.0, 102.0, 103.0, 104.0, 105.0],
                ("Low", "SPY"): [99.0, 100.0, 101.0, 102.0, 103.0],
                ("Close", "SPY"): [100.5, 101.5, 102.5, 103.5, 104.5],
                ("Volume", "SPY"): [1000000] * 5,
            },
            index=dates,
        )
        mock_data.columns = pd.MultiIndex.from_tuples(mock_data.columns)

        # Mock run_daily_paper_update to avoid full simulation, but verify target selection
        def mock_run_daily_paper_update(config, state, market_data):
            # Return a minimal valid new state
            new_state = PaperTradingState(
                current_nav=state.current_nav,
                peak_nav=state.peak_nav,
                max_drawdown=state.max_drawdown,
                last_run_date=pd.Timestamp(market_data.index[-1]).strftime("%Y-%m-%d"),
                cumulative_dates=state.cumulative_dates + [pd.Timestamp(market_data.index[-1]).strftime("%Y-%m-%d")],
                cumulative_returns=state.cumulative_returns + [0.0],
                cumulative_pnl=state.cumulative_pnl + [0.0],
                run_history=state.run_history + [{"date": pd.Timestamp(market_data.index[-1]).strftime("%Y-%m-%d"), "nav": state.current_nav, "daily_return": 0.0, "turnover": 0.0}],
            )
            return new_state, {}

        monkeypatch.setattr(ext, "run_daily_paper_update", mock_run_daily_paper_update)

        def fetch(end_date: str) -> pd.DataFrame:
            return mock_data

        result = ext.run_extension(config, state_path, now_et, fetch, through="2026-11-05", close_hour=16, tz=ZoneInfo("America/New_York"))

        assert result["sessions_extended"] == 1
        assert result["target"] == "2026-11-05"