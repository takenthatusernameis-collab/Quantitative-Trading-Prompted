"""Synthetic unit tests for extend_paper_trading_state.py pure helpers.

These tests cover the core pure functions used by the live extension path
(research/verify_live_extension_path.py and research/extend_paper_trading_state.py)
without requiring network access or canonical state modification.
"""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.extend_paper_trading_state as ext


class TestSessionIsComplete:
    """Tests for session_is_complete pure function."""

    TZ = ZoneInfo("America/New_York")

    def test_past_session_complete(self) -> None:
        """Session on previous day is complete once next day starts."""
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)  # 2026-11-05
        assert ext.session_is_complete("2026-11-04", fixed_now, close_hour=16, tz=self.TZ) is True

    def test_same_day_past_close_plus_one(self) -> None:
        """Session on same day is complete after close+1 (17:00 ET)."""
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)  # 17:30 ET
        assert ext.session_is_complete("2026-11-05", fixed_now, close_hour=16, tz=self.TZ) is True

    def test_same_day_before_close_plus_one(self) -> None:
        """Session on same day is NOT complete before close+1."""
        fixed_now = datetime(2026, 11, 5, 21, 0, 0, tzinfo=UTC)  # 16:00 ET
        assert ext.session_is_complete("2026-11-05", fixed_now, close_hour=16, tz=self.TZ) is False

    def test_future_session_not_complete(self) -> None:
        """Future session is not complete."""
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        assert ext.session_is_complete("2026-11-06", fixed_now, close_hour=16, tz=self.TZ) is False

    def test_exact_close_plus_one_boundary(self) -> None:
        """At exactly close+1 (17:00 ET), session is complete."""
        fixed_now = datetime(2026, 11, 5, 22, 0, 0, tzinfo=UTC)  # 17:00 ET
        assert ext.session_is_complete("2026-11-05", fixed_now, close_hour=16, tz=self.TZ) is True

    def test_weekend_handling(self) -> None:
        """Session completeness works across weekends."""
        # Friday session, clock on Monday
        fixed_now = datetime(2026, 11, 9, 22, 30, 0, tzinfo=UTC)  # Monday
        assert ext.session_is_complete("2026-11-06", fixed_now, close_hour=16, tz=self.TZ) is True


class TestNextTradingSession:
    """Tests for next_trading_session pure function."""

    TZ = ZoneInfo("America/New_York")

    def test_monday_to_tuesday(self) -> None:
        d = pd.Timestamp("2026-11-02")  # Monday
        nxt = ext.next_trading_session(d, tz=self.TZ)
        assert nxt == pd.Timestamp("2026-11-03")  # Tuesday

    def test_friday_to_monday(self) -> None:
        d = pd.Timestamp("2026-11-06")  # Friday
        nxt = ext.next_trading_session(d, tz=self.TZ)
        assert nxt == pd.Timestamp("2026-11-09")  # Monday (skips weekend)

    def test_thursday_to_friday(self) -> None:
        d = pd.Timestamp("2026-11-05")  # Thursday
        nxt = ext.next_trading_session(d, tz=self.TZ)
        assert nxt == pd.Timestamp("2026-11-06")  # Friday

    def test_strictly_after(self) -> None:
        """Next session is strictly after input date."""
        d = pd.Timestamp("2026-11-05")
        nxt = ext.next_trading_session(d, tz=self.TZ)
        assert nxt > d

    def test_holiday_is_returned_as_documented_upper_bound(self) -> None:
        """2027-01-01 (Friday) is an NYSE holiday. next_trading_session is a
        weekend-only conservative upper bound by documented contract, so it
        returns the holiday itself. The extension path must not treat that date
        as an extendable session: it reports holiday_hold and writes nothing
        (see TestRunExtension::test_holiday_hold_*). This test pins the
        distinction between the readiness upper bound and extendability.
        """
        d = pd.Timestamp("2026-12-31")  # Thursday
        nxt = ext.next_trading_session(d, tz=self.TZ)
        assert nxt == pd.Timestamp("2027-01-01")  # NYSE holiday, upper bound
        assert nxt.weekday() == 4  # Friday, not a weekend skip


class TestBuildReadiness:
    """Tests for build_readiness pure function."""

    TZ = ZoneInfo("America/New_York")

    def test_fresh_state_no_last_run(self, monkeypatch) -> None:
        """Fresh state (last_run_date=None) has gate released and candidate available."""
        from src.simulation.paper_trading import PaperTradingState

        # Create a minimal state with no history
        state = PaperTradingState(
            last_run_date=None,
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=[],
            cumulative_returns=[],
            cumulative_pnl=[],
            run_history=[],
        )

        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)

        assert report["last_run_date"] is None
        assert report["clock_gate_released"] is True
        assert report["candidate_available"] is True
        assert "fresh state" in report["candidate_reason"].lower()

    def test_gate_not_released(self, monkeypatch) -> None:
        """Gate not released when calendar day after last_run hasn't started."""
        from src.simulation.paper_trading import PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-05",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-05"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-05", "nav": 100000.0}],
        )

        # Clock at 2026-11-05 20:00 UTC (same day, before close+1)
        fixed_now = datetime(2026, 11, 5, 20, 0, 0, tzinfo=UTC)
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)

        assert report["last_run_date"] == "2026-11-05"
        assert report["clock_gate_released"] is False
        assert report["candidate_available"] is False

    def test_gate_released_candidate_available(self) -> None:
        """Gate released and candidate available when next session complete."""
        from src.simulation.paper_trading import PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-04",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )

        # Clock at 2026-11-05 22:30 UTC (next day, past close+1)
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)

        assert report["clock_gate_released"] is True
        assert report["candidate_available"] is True
        assert report["next_expected_session"] == "2026-11-05"

    def test_next_session_in_future(self) -> None:
        """Candidate not available when next session is in the future."""
        from src.simulation.paper_trading import PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-07",  # Friday
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-07"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-07", "nav": 100000.0}],
        )

        # Clock on Sunday, next session is Monday (in future)
        fixed_now = datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)  # Sunday
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)

        assert report["next_expected_session"] == "2026-11-09"  # Monday
        assert report["candidate_available"] is False
        assert "in the future" in report["candidate_reason"]

    def test_holiday_reports_actual_session_and_upper_bound(self) -> None:
        """build_readiness reports the actual next NYSE session (2027-01-04)
        while exposing the weekend-only upper bound (2027-01-01, a NYSE
        holiday) separately; the extension path must still refuse to extend
        into the holiday and report holiday_hold with no write. This is the
        exact 501->502 2027-01-01 gate path.
        """
        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-12-31",
            current_nav=131258.20887264865,
            peak_nav=131258.20887264865,
            max_drawdown=0.0,
            cumulative_dates=["2026-12-31"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-12-31", "nav": 131258.20887264865}],
        )
        fixed_now = datetime(2027, 1, 1, 22, 5, 0, tzinfo=UTC)
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)
        assert report["next_expected_session"] == "2027-01-04"
        assert report["next_session_weekday"] == "Monday"
        assert report["next_upper_bound_session"] == "2027-01-01"
        assert report["candidate_available"] is False
        assert "not modelled" in report["holidays_note"]

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)
            before = state_path.read_bytes()
            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-12-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            def mock_fetch(end_date: str) -> pd.DataFrame:
                # Includes the 2027-01-01 holiday row; the candidate scan
                # filters it and no later session has closed by the gate.
                dates = pd.date_range("2026-12-30", periods=6, freq="B", tz="UTC")
                return pd.DataFrame({"Close": [100, 101, 102, 102, 103, 104]}, index=dates)

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, close_hour=16, tz=self.TZ
            )
            assert result["sessions_extended"] == 0
            assert result["no_op_reason"] == "holiday_hold"
            assert state_path.read_bytes() == before

    def test_build_readiness_candidate_availability_uses_actual_session_across_holiday(
        self,
    ) -> None:
        """Between a market holiday and the next actual session, the weekend-only
        upper bound is a past complete 'session', but the actual next session
        has not happened; candidate_available must follow the actual session.
        """
        from src.simulation.paper_trading import PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-12-31",
            current_nav=131258.20887264865,
            peak_nav=131258.20887264865,
            max_drawdown=0.0,
            cumulative_dates=["2026-12-31"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-12-31", "nav": 131258.20887264865}],
        )

        fixed_now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=UTC)
        report = ext.build_readiness(state, fixed_now, close_hour=16, tz=self.TZ)
        assert report["next_expected_session"] == "2027-01-04"
        assert report["next_upper_bound_session"] == "2027-01-01"
        assert report["candidate_available"] is False
        assert "2027-01-04" in report["candidate_reason"]

        fixed_now_late = datetime(2027, 1, 4, 22, 5, 0, tzinfo=UTC)
        report_late = ext.build_readiness(
            state, fixed_now_late, close_hour=16, tz=self.TZ
        )
        assert report_late["next_expected_session"] == "2027-01-04"
        assert report_late["candidate_available"] is True
        assert "occurred and closed" in report_late["candidate_reason"]


class TestCompleteSessionView:
    """Tests for complete_session_view pure function."""

    TZ = ZoneInfo("America/New_York")

    def test_filters_incomplete_sessions(self) -> None:
        """Keeps only sessions that are complete per clock."""
        dates = pd.DatetimeIndex([
            "2026-11-04 00:00:00+00:00",
            "2026-11-05 00:00:00+00:00",
            "2026-11-06 00:00:00+00:00",
        ])
        frame = pd.DataFrame({"Close": [100, 101, 102]}, index=dates)

        # Clock at 2026-11-05 20:00 UTC (15:00 ET) - 2026-11-05 not yet complete
        fixed_now = datetime(2026, 11, 5, 20, 0, 0, tzinfo=UTC)
        result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=self.TZ)

        assert len(result) == 1
        assert result.index[0].strftime("%Y-%m-%d") == "2026-11-04"

    def test_includes_same_day_past_close_plus_one(self) -> None:
        """Includes same-day session when clock past close+1."""
        dates = pd.DatetimeIndex([
            "2026-11-04 00:00:00+00:00",
            "2026-11-05 00:00:00+00:00",
        ])
        frame = pd.DataFrame({"Close": [100, 101]}, index=dates)

        # Clock at 2026-11-05 22:30 UTC (17:30 ET) - past close+1
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=self.TZ)

        assert len(result) == 2

    def test_empty_frame_returns_empty(self) -> None:
        """Empty frame returns empty frame."""
        frame = pd.DataFrame({"Close": []})
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        result = ext.complete_session_view(frame, fixed_now, close_hour=16, tz=self.TZ)
        assert len(result) == 0

    def test_none_returns_none(self) -> None:
        """None input returns None."""
        fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
        result = ext.complete_session_view(None, fixed_now, close_hour=16, tz=self.TZ)
        assert result is None


class TestCanonicalSliceBytes:
    """Tests for canonical_slice_bytes pure function."""

    def test_deterministic_serialization(self) -> None:
        """Same frame produces same bytes."""
        dates = pd.date_range("2026-11-01", periods=3, freq="B", tz="UTC")
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, 101, 102],
            ("Close", "QQQ"): [200, 202, 204],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        bytes1 = ext.canonical_slice_bytes(frame)
        bytes2 = ext.canonical_slice_bytes(frame)
        assert bytes1 == bytes2

    def test_column_sorting(self) -> None:
        """Columns are sorted by (field, symbol) - QQQ before SPY alphabetically."""
        dates = pd.date_range("2026-11-02", periods=2, freq="B", tz="UTC")
        # Create frame with columns in non-sorted order
        frame = pd.DataFrame({
            ("Close", "QQQ"): [200, 202],
            ("Close", "SPY"): [100, 101],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        bytes_out = ext.canonical_slice_bytes(frame)
        # QQQ comes before SPY alphabetically
        assert b"Close:QQQ" in bytes_out
        assert b"Close:SPY" in bytes_out
        # Find positions
        qqq_pos = bytes_out.index(b"Close:QQQ")
        spy_pos = bytes_out.index(b"Close:SPY")
        assert qqq_pos < spy_pos

    def test_timezone_normalization(self) -> None:
        """Timestamps are normalized to UTC."""
        dates = pd.date_range("2026-11-01", periods=2, freq="B", tz="America/New_York")
        frame = pd.DataFrame({"Close": [100, 101]}, index=dates)
        frame.columns = pd.MultiIndex.from_tuples([("Close", "SPY")])

        bytes_out = ext.canonical_slice_bytes(frame)
        # Should contain UTC timestamps (ending with Z)
        assert b"Z" in bytes_out

    def test_nan_handling(self) -> None:
        """NaN values are serialized as empty strings (trailing comma)."""
        dates = pd.date_range("2026-11-02", periods=2, freq="B", tz="UTC")
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, float("nan")],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        bytes_out = ext.canonical_slice_bytes(frame)
        # NaN should produce empty value (trailing comma on last line)
        # The last line should end with comma (empty value)
        lines = bytes_out.split(b"\n")
        last_line = lines[-1]
        assert last_line.endswith(b","), f"Last line should end with comma: {last_line}"


class TestBuildProviderDigest:
    """Tests for build_provider_digest pure function."""

    def test_basic_digest_structure(self) -> None:
        """Digest has all required fields."""
        dates = pd.date_range("2026-11-01", periods=3, freq="B", tz="UTC")
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, 101, 102],
            ("Close", "QQQ"): [200, 202, 204],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        digest = ext.build_provider_digest(frame, "2026-11-03", ["SPY", "QQQ"])

        assert digest["schema_version"] == ext.DIGEST_SCHEMA_VERSION
        assert digest["session"] == "2026-11-03"
        assert digest["previous_session"] == "2026-11-02"
        assert digest["universe"] == ["SPY", "QQQ"]
        assert "prices" in digest
        assert "slice" in digest

    def test_prices_contain_close_and_previous(self) -> None:
        """Prices dict has close and previous_close for each symbol."""
        # Use explicit dates to avoid freq="B" offset confusion
        dates = pd.DatetimeIndex([
            "2026-11-02 00:00:00+00:00",  # Monday
            "2026-11-03 00:00:00+00:00",  # Tuesday
            "2026-11-04 00:00:00+00:00",  # Wednesday
        ])
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, 101, 102],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        digest = ext.build_provider_digest(frame, "2026-11-04", ["SPY"])

        assert "SPY" in digest["prices"]
        assert "close" in digest["prices"]["SPY"]
        assert "previous_close" in digest["prices"]["SPY"]
        assert digest["prices"]["SPY"]["close"] == 102.0
        assert digest["prices"]["SPY"]["previous_close"] == 101.0

    def test_single_session_previous_is_nan(self) -> None:
        """With only one session, previous_close is NaN (None in JSON)."""
        dates = pd.DatetimeIndex(["2026-11-03 00:00:00+00:00"])
        frame = pd.DataFrame({
            ("Close", "SPY"): [102],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        digest = ext.build_provider_digest(frame, "2026-11-03", ["SPY"])

        assert digest["previous_session"] is None
        # NaN becomes None in JSON
        assert digest["prices"]["SPY"]["previous_close"] is None
        assert digest["prices"]["SPY"]["close"] == 102.0

    def test_raises_on_empty_slice(self) -> None:
        """Raises ValueError for empty market slice."""
        frame = pd.DataFrame()
        with pytest.raises(ValueError, match="market slice for 2026-11-03 is empty"):
            ext.build_provider_digest(frame, "2026-11-03", ["SPY"])

    def test_raises_on_wrong_target(self) -> None:
        """Raises ValueError if slice doesn't end at target."""
        dates = pd.DatetimeIndex([
            "2026-11-02 00:00:00+00:00",
            "2026-11-03 00:00:00+00:00",
        ])
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, 101],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        with pytest.raises(ValueError, match="market slice ends 2026-11-03"):
            ext.build_provider_digest(frame, "2026-11-04", ["SPY"])

    def test_raises_on_missing_close_column(self) -> None:
        """Raises ValueError if Close column missing for symbol."""
        dates = pd.date_range("2026-11-01", periods=2, freq="B", tz="UTC")
        frame = pd.DataFrame({
            ("Open", "SPY"): [100, 101],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        with pytest.raises(ValueError, match="no Close column for SPY"):
            ext.build_provider_digest(frame, "2026-11-02", ["SPY"])

    def test_slice_metadata(self) -> None:
        """Slice metadata contains rows, columns, first_session, sha256."""
        dates = pd.DatetimeIndex([
            "2026-11-02 00:00:00+00:00",
            "2026-11-03 00:00:00+00:00",
            "2026-11-04 00:00:00+00:00",
        ])
        frame = pd.DataFrame({
            ("Close", "SPY"): [100, 101, 102],
            ("Close", "QQQ"): [200, 202, 204],
        }, index=dates)
        frame.columns = pd.MultiIndex.from_tuples(frame.columns)

        digest = ext.build_provider_digest(frame, "2026-11-04", ["SPY", "QQQ"])

        slice_meta = digest["slice"]
        assert slice_meta["rows"] == 3
        assert slice_meta["columns"] == 2
        assert slice_meta["first_session"] == "2026-11-02"
        assert "sha256" in slice_meta
        assert len(slice_meta["sha256"]) == 64  # hex digest


class TestWriteProviderDigest:
    """Tests for write_provider_digest pure function."""

    def test_writes_deterministic_json(self, tmp_path: Path) -> None:
        """Writes deterministic JSON with sorted keys."""
        payload = {
            "schema_version": 1,
            "session": "2026-11-03",
            "universe": ["SPY"],
            "prices": {"SPY": {"close": 102.0, "previous_close": 101.0}},
            "slice": {"rows": 3, "columns": 1, "first_session": "2026-11-01", "sha256": "abc123"},
        }

        path = ext.write_provider_digest(payload, tmp_path)
        content = path.read_text()

        # Should be valid JSON
        parsed = json.loads(content)
        assert parsed == payload

        # Should end with newline
        assert content.endswith("\n")

        # Keys should be sorted (json.dumps with sort_keys=True)
        # Check that the order is deterministic by writing twice
        path2 = ext.write_provider_digest(payload, tmp_path / "digest2.json")
        assert path.read_text() == path2.read_text()

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        """Creates parent directories if they don't exist."""
        payload = {"session": "2026-11-03", "universe": ["SPY"]}
        nested_dir = tmp_path / "nested" / "deep"
        path = ext.write_provider_digest(payload, nested_dir)
        assert path.exists()
        assert path.parent == nested_dir


class TestOutputDir:
    """Tests for _output_dir helper."""

    def test_resolves_relative_path(self) -> None:
        """Resolves relative output_dir to absolute path."""
        from src.simulation.paper_trading import PaperTradingConfig

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-11-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path="report.md",
            output_dir="data/processed/paper_trading",
        )

        out = ext._output_dir(config)
        assert out.is_absolute()
        assert out.name == "paper_trading"

    def test_keeps_absolute_path(self) -> None:
        """Keeps absolute output_dir as-is."""
        from src.simulation.paper_trading import PaperTradingConfig

        config = PaperTradingConfig(
            universe=["SPY"],
            history_start="2026-11-01",
            notional_capital=100000,
            commission_bps=0,
            slippage_bps=0,
            report_path="report.md",
            output_dir="/absolute/path/paper_trading",
        )

        out = ext._output_dir(config)
        assert out == Path("/absolute/path/paper_trading")


class TestDigestPath:
    """Tests for digest_path helper."""

    def test_generates_correct_filename(self) -> None:
        """Generates provider_digest_YYYYMMDD.json filename."""
        paper_dir = Path("/tmp/paper")
        path = ext.digest_path(paper_dir, "2026-11-03")
        assert path == paper_dir / "provider_digest_20261103.json"

    def test_handles_datetime_input(self) -> None:
        """Handles pd.Timestamp input for session."""
        paper_dir = Path("/tmp/paper")
        ts = pd.Timestamp("2026-11-03")
        path = ext.digest_path(paper_dir, ts)
        assert path == paper_dir / "provider_digest_20261103.json"


class TestRunExtensionPurePaths:
    """Tests for run_extension pure logic paths (no network, no state writes)."""

    def test_clock_gate_blocks_before_release(self, monkeypatch) -> None:
        """Clock gate returns no-op when not released."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-05",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-05"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-05", "nav": 100000.0}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-11-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            # Clock at 2026-11-05 20:00 UTC (before close+1 on 2026-11-06)
            fixed_now = datetime(2026, 11, 5, 20, 0, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def mock_fetch(end_date: str) -> pd.DataFrame:
                return pd.DataFrame()

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["state_writes"] == 0
            assert result["nav_after"] == result["nav_before"]

    def test_fetch_exception_returns_no_op_with_error(self, monkeypatch) -> None:
        """Fetch exception returns no-op with fetch_error."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-04",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-11-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def failing_fetch(end_date: str) -> pd.DataFrame:
                raise ConnectionError("network down")

            result = ext.run_extension(
                config, state_path, fixed_now, failing_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["state_writes"] == 0
            assert "fetch_error" in result
            assert "ConnectionError" in result["fetch_error"]

    def test_empty_fetch_returns_no_op_with_error(self, monkeypatch) -> None:
        """Empty fetch returns no-op with fetch_error."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-04",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-11-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def empty_fetch(end_date: str) -> pd.DataFrame:
                return pd.DataFrame()

            result = ext.run_extension(
                config, state_path, fixed_now, empty_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["state_writes"] == 0
            assert "fetch_error" in result
            assert "empty fetch" in result["fetch_error"].lower()

    def test_no_candidate_session_returns_no_op(self, monkeypatch) -> None:
        """No completed candidate session returns no-op."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-07",  # Friday
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-07"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-07", "nav": 100000.0}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-11-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            # Clock on Sunday, next session Monday not yet occurred
            fixed_now = datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def mock_fetch(end_date: str) -> pd.DataFrame:
                dates = pd.date_range("2026-11-07", periods=2, freq="B", tz="UTC")
                return pd.DataFrame({"Close": [100, 101]}, index=dates)

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["target"] is None

    def test_holiday_hold_filters_holiday_row_and_writes_nothing(self, monkeypatch) -> None:
        """The 2027-01-01 gate date is a NYSE holiday (the day after the last
        processed session 2026-12-31). A feed that still returns a row for the
        holiday must never become a run_history entry, and the zero-write hold
        must be reported as holiday_hold -- not fetch_error and not a silent
        incomplete no-op. This is the exact path the 501->502 gate cycle takes.
        """
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-12-31",  # Thursday
            current_nav=131258.20887264865,
            peak_nav=131258.20887264865,
            max_drawdown=0.0,
            cumulative_dates=["2026-12-31"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-12-31", "nav": 131258.20887264865}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)
            before = state_path.read_bytes()

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-12-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            # Gate moment: 2027-01-01T17:05 ET (22:05 UTC), after the 22:00Z
            # gate release, with a holiday row still present in the feed.
            fixed_now = datetime(2027, 1, 1, 22, 5, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def mock_fetch(end_date: str) -> pd.DataFrame:
                # Business-day range including 2027-01-01 (Friday, NYSE holiday).
                dates = pd.date_range("2026-12-30", periods=6, freq="B", tz="UTC")
                return pd.DataFrame({"Close": [100, 101, 102, 102, 103, 104]}, index=dates)

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["state_writes"] == 0
            assert result["no_op_reason"] == "holiday_hold"
            assert result["nav_after"] == result["nav_before"]
            assert state_path.read_bytes() == before

    def test_holiday_hold_when_feed_omits_holiday_row(self, monkeypatch) -> None:
        """Same hold when the provider omits the holiday row entirely: the
        candidate scan finds nothing and the state is already at the latest
        completed session, so the reason must still be holiday_hold."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-12-31",
            current_nav=131258.20887264865,
            peak_nav=131258.20887264865,
            max_drawdown=0.0,
            cumulative_dates=["2026-12-31"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-12-31", "nav": 131258.20887264865}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-12-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            fixed_now = datetime(2027, 1, 1, 22, 5, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            def mock_fetch(end_date: str) -> pd.DataFrame:
                # No row for the holiday; last bar is the prior session.
                dates = pd.date_range("2026-12-29", periods=2, freq="B", tz="UTC")
                return pd.DataFrame({"Close": [100, 101]}, index=dates)

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 0
            assert result["state_writes"] == 0
            assert result["no_op_reason"] == "holiday_hold"
            assert PaperTradingState.from_yaml(state_path).last_run_date == "2026-12-31"

    def test_dry_run_returns_extended_no_write(self, monkeypatch) -> None:
        """Dry run returns sessions_extended=1 but no state write."""
        from pathlib import Path

        from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

        state = PaperTradingState(
            last_run_date="2026-11-04",
            current_nav=100000.0,
            peak_nav=100000.0,
            max_drawdown=0.0,
            cumulative_dates=["2026-11-04"],
            cumulative_returns=[0.0],
            cumulative_pnl=[0.0],
            run_history=[{"date": "2026-11-04", "nav": 100000.0}],
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.yaml"
            state.to_yaml(state_path)

            config = PaperTradingConfig(
                universe=["SPY"],
                history_start="2026-11-01",
                notional_capital=100000,
                commission_bps=0,
                slippage_bps=0,
                report_path=str(Path(tmp) / "report.md"),
                output_dir=str(Path(tmp) / "paper_trading"),
            )

            fixed_now = datetime(2026, 11, 5, 22, 30, 0, tzinfo=UTC)
            TZ = ZoneInfo("America/New_York")

            dates = pd.date_range("2026-11-04", periods=3, freq="B", tz="UTC")
            frame = pd.DataFrame({
                ("Close", "SPY"): [100, 101, 102],
            }, index=dates)
            frame.columns = pd.MultiIndex.from_tuples(frame.columns)

            def mock_fetch(end_date: str) -> pd.DataFrame:
                return frame

            result = ext.run_extension(
                config, state_path, fixed_now, mock_fetch, dry_run=True, close_hour=16, tz=TZ
            )

            assert result["sessions_extended"] == 1
            assert result["dry_run"] is True
            assert result["state_writes"] == 0
            # State file should be unchanged
            reloaded = PaperTradingState.from_yaml(state_path)
            assert reloaded.last_run_date == "2026-11-04"