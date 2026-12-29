"""End-to-end regression test for the Monday forward-extension rehearsal.

Runs ``research/verify_forward_extension_path.py``, which builds a synthetic
finalized bar for the session after the committed state's ``last_run_date`` and
exercises the real extension path. The rehearsal asserts the full acceptance
path: one extension with one state write, a valid provider digest (schema 1 and
a complete universe), a byte-identical idempotent re-run (orchestrator cmd4),
and that the canonical state and ``data/raw`` are untouched.

The rehearsal is offline: it seeds a scratch cache from the committed
``data/raw`` and never writes the canonical dataset.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import research.verify_forward_extension_path as fwd

SCRIPT = ROOT / "research" / "verify_forward_extension_path.py"


def test_forward_extension_rehearsal_passes_end_to_end() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    assert "RESULT: PASS" in output, output
    assert "idempotent RESULT" in output, output
    assert "canonical state hash unchanged: True" in output, output
    assert "canonical data/raw unchanged: True" in output
    # The rehearsal must target the actual next US session after the committed
    # state's last_run_date (skipping weekends/holidays), not a market holiday.
    # Derived from the live state so the expectation tracks the state as it
    # advances instead of a hard-coded date.
    _state = yaml.safe_load((ROOT / "data" / "processed" / "paper_trading_state.yaml").read_text())
    _expected = fwd._next_trading_session(pd.Timestamp(_state["last_run_date"])).date().isoformat()
    assert f"target: {_expected}" in output, output


class TestSha:
    """Unit tests for the ``_sha`` pure helper."""

    def test_sha_deterministic(self, tmp_path: Path) -> None:
        p = tmp_path / "a.txt"
        p.write_text("hello world")
        assert fwd._sha(p) == fwd._sha(p)

    def test_sha_known_content(self, tmp_path: Path) -> None:
        p = tmp_path / "known.txt"
        p.write_text("")
        assert fwd._sha(p) == hashlib.sha256(b"").hexdigest()

    def test_sha_different_content(self, tmp_path: Path) -> None:
        p1 = tmp_path / "a.txt"
        p2 = tmp_path / "b.txt"
        p1.write_text("aaa")
        p2.write_text("bbb")
        assert fwd._sha(p1) != fwd._sha(p2)

    def test_sha_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            fwd._sha(tmp_path / "does_not_exist.txt")

    def test_sha_returns_64_hex_chars(self, tmp_path: Path) -> None:
        p = tmp_path / "x.txt"
        p.write_text("data")
        digest = fwd._sha(p)
        assert len(digest) == 64
        assert all(c in "0123456789abcdef" for c in digest)


class TestRawHashes:
    """Unit tests for the ``_raw_hashes`` pure helper."""

    def test_raw_hashes_returns_dict(self) -> None:
        result = fwd._raw_hashes()
        assert isinstance(result, dict)

    def test_raw_hashes_keys_are_filenames(self) -> None:
        result = fwd._raw_hashes()
        for key in result:
            assert "/" not in key
            assert key.endswith(".parquet")

    def test_raw_hashes_values_are_hex(self) -> None:
        result = fwd._raw_hashes()
        for value in result.values():
            assert len(value) == 64
            assert all(c in "0123456789abcdef" for c in value)

    def test_raw_hashes_all_parquet_included(self) -> None:
        expected = {p.name for p in sorted((ROOT / "data" / "raw").glob("*.parquet"))}
        assert set(fwd._raw_hashes().keys()) == expected

    def test_raw_hashes_matches_individual_sha(self) -> None:
        result = fwd._raw_hashes()
        for name, digest in result.items():
            assert digest == fwd._sha(ROOT / "data" / "raw" / name)

    def test_raw_hashes_empty_dir(self, monkeypatch, tmp_path: Path) -> None:
        empty = tmp_path / "empty_raw"
        empty.mkdir()
        monkeypatch.setattr(fwd, "ROOT", tmp_path)
        assert fwd._raw_hashes() == {}

class TestWithSyntheticBar:
    """Unit tests for the ``_with_synthetic_bar`` pure helper."""

    def test_returns_dataframe(self) -> None:
        import pandas as pd
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
        frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        out = fwd._with_synthetic_bar(frame, "2026-01-06", 0.01)
        assert isinstance(out, pd.DataFrame)

    def test_appends_one_row(self) -> None:
        import pandas as pd
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
        frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        out = fwd._with_synthetic_bar(frame, "2026-01-06", 0.01)
        assert len(out) == len(frame) + 1

    def test_target_date_present_in_index(self) -> None:
        import pandas as pd
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
        frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        out = fwd._with_synthetic_bar(frame, "2026-01-06", 0.01)
        assert pd.Timestamp("2026-01-06", tz="UTC") in out.index

    def test_does_not_mutate_input(self) -> None:
        import pandas as pd
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
        frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        n = len(frame)
        fwd._with_synthetic_bar(frame, "2026-01-06", 0.01)
        assert len(frame) == n

    def test_move_zero_keeps_close(self) -> None:
        import pandas as pd
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"], utc=True)
        frame = pd.DataFrame({"Close": [100.0, 101.0]}, index=idx)
        out = fwd._with_synthetic_bar(frame, "2026-01-06", 1.0)
        last_close = float(out["Close"].iloc[-1])
        assert abs(last_close - 101.0) < 1e-9


class TestNextTradingSession:
    """``_next_trading_session`` must skip weekends and US market holidays.

    The helper returns a tz-aware America/New_York timestamp, so assertions
    compare the calendar date (the contract under test) rather than a naive
    Timestamp that would raise a tz-naive/tz-aware comparison error.
    """

    def test_after_thursday_before_christmas(self) -> None:
        # 2026-12-24 is Thursday; 2026-12-25 is Christmas (NYSE closed),
        # 2026-12-26/27 weekend -> next session is 2026-12-28 Monday.
        target = fwd._next_trading_session(pd.Timestamp("2026-12-24"))
        assert target.date() == pd.Timestamp("2026-12-28").date()

    def test_after_friday_skips_weekend(self) -> None:
        target = fwd._next_trading_session(pd.Timestamp("2026-12-25"))
        assert target.date() == pd.Timestamp("2026-12-28").date()

    def test_never_returns_weekend_or_holiday(self) -> None:
        from pandas.tseries.holiday import USFederalHolidayCalendar
        cal = USFederalHolidayCalendar()
        holidays = set(cal.holidays(start="2026-01-01", end="2026-12-31"))
        # Spot-check Good Friday 2026-04-03 is skipped.
        good_friday = pd.Timestamp("2026-04-02")
        target = fwd._next_trading_session(good_friday)
        assert target.date() != pd.Timestamp("2026-04-03").date()
        assert target.weekday() < 5
        assert target.date() not in {h.date() for h in holidays}
        assert target.date() > good_friday.date()
