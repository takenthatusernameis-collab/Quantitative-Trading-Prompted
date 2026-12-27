"""Regression test: ``research/verify_forward_extension_path.py`` exercises the
state-derived forward extension path.

The post-gate cycle for the session after the committed paper-trading state
extends the record by one session using a synthetic forward bar in a sandbox and
must leave the canonical state and ``data/raw`` untouched. This test pins that
behaviour so a regression in the state-derived target, the single-write
mechanics, or the provider-digest attestation fails CI before the real gate
cycle runs.

Unlike a hard-coded date, the expected target is derived from the committed
state's ``last_run_date`` at run time, so the test keeps exercising the active
path after the state advances. The script never writes tracked files; this test
hashes the canonical state and ``data/raw`` before and after and fails if either
changes.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import research.verify_forward_extension_path as mod

SCRIPT = ROOT / "research" / "verify_forward_extension_path.py"
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"
RAW_DIR = ROOT / "data" / "raw"
TZ = ZoneInfo("America/New_York")


def _hashes() -> tuple[str, dict[str, str]]:
    state = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    raw = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(RAW_DIR.glob("*.parquet"))
    }
    return state, raw


def _state_last_run_date() -> str:
    from src.simulation.paper_trading import PaperTradingState

    return str(PaperTradingState.from_yaml(STATE_PATH).last_run_date)


def test_verify_forward_extension_path_passes_and_is_side_effect_free() -> None:
    last_run = _state_last_run_date()
    # The script targets the exact NYSE session (holiday-aware), so derive the
    # expected target with the module's holiday-aware helper. The extend helper
    # is an intentionally holiday-blind wall-clock upper bound and would yield
    # 2026-12-25 (Christmas) for last_run 2026-12-24, the wrong target.
    target = mod._next_trading_session(
        pd.Timestamp(last_run), tz=TZ
    ).strftime("%Y-%m-%d")

    state_before, raw_before = _hashes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: PASS" in result.stdout
    # The target must be the session after the committed state, not the max date
    # of the stale committed raw cache (the gap the forward script closes).
    assert f"target session: {target}" in result.stdout
    assert "sessions_extended: 1" in result.stdout
    assert "state_writes: 1" in result.stdout
    assert "canonical state hash unchanged: True" in result.stdout
    assert "canonical data/raw unchanged: True" in result.stdout

    state_after, raw_after = _hashes()
    assert state_after == state_before, "canonical paper_trading_state.yaml changed"
    assert raw_after == raw_before, "canonical data/raw cache changed"


# --- Synthetic unit tests for _with_synthetic_bar (no canonical cache/state read or write) ---


def _synthetic_frame() -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        ["2026-12-08 00:00:00+00:00", "2026-12-09 00:00:00+00:00"]
    )
    return pd.DataFrame(
        {
            "Open": [100.0, 101.0],
            "High": [102.0, 103.0],
            "Low": [99.0, 100.0],
            "Close": [100.5, 101.5],
            "Volume": [1000.0, 2000.0],
        },
        index=idx,
    )


def test_with_synthetic_bar_appends_exactly_one_row():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    assert len(out) == len(frame) + 1


def test_with_synthetic_bar_appended_row_has_target_date():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    assert out.index[-1] == pd.Timestamp("2026-12-10 00:00:00+00:00")


def test_with_synthetic_bar_scales_ohlc_by_move():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    last = frame.iloc[-1]
    fwd = out.iloc[-1]
    assert fwd["Open"] == pytest.approx(last["Open"] * 1.005)
    assert fwd["High"] == pytest.approx(last["High"] * 1.005)
    assert fwd["Low"] == pytest.approx(last["Low"] * 1.005)
    assert fwd["Close"] == pytest.approx(last["Close"] * 1.005)


def test_with_synthetic_bar_leaves_volume_unchanged():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    last = frame.iloc[-1]
    fwd = out.iloc[-1]
    assert fwd["Volume"] == last["Volume"]


def test_with_synthetic_bar_move_one_leaves_values_unchanged():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.0)
    last = frame.iloc[-1]
    fwd = out.iloc[-1]
    assert fwd["Open"] == last["Open"]
    assert fwd["High"] == last["High"]
    assert fwd["Low"] == last["Low"]
    assert fwd["Close"] == last["Close"]
    assert fwd["Volume"] == last["Volume"]


def test_with_synthetic_bar_missing_volume_does_not_raise():
    frame = _synthetic_frame().drop(columns=["Volume"])
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    assert len(out) == len(frame) + 1
    assert "Volume" not in out.columns


def test_with_synthetic_bar_missing_ohlc_columns_scales_present_only():
    frame = pd.DataFrame(
        {"Open": [100.0, 101.0], "Close": [100.5, 101.5]},
        index=pd.DatetimeIndex(
            ["2026-12-08 00:00:00+00:00", "2026-12-09 00:00:00+00:00"]
        ),
    )
    out = mod._with_synthetic_bar(frame, "2026-12-10", 2.0)
    last = frame.iloc[-1]
    fwd = out.iloc[-1]
    assert fwd["Open"] == pytest.approx(last["Open"] * 2.0)
    assert fwd["Close"] == pytest.approx(last["Close"] * 2.0)


def test_with_synthetic_bar_does_not_mutate_input():
    frame = _synthetic_frame()
    before = frame.copy()
    mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    pd.testing.assert_frame_equal(frame, before)


def test_with_synthetic_bar_output_index_is_sorted():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    assert out.index.is_monotonic_increasing


def test_with_synthetic_bar_single_row_frame():
    frame = _synthetic_frame().iloc[[-1]]
    out = mod._with_synthetic_bar(frame, "2026-12-10", 1.005)
    assert len(out) == 2
    assert out.index[-1] == pd.Timestamp("2026-12-10 00:00:00+00:00")


def test_with_synthetic_bar_empty_frame_raises_index_error():
    empty = _synthetic_frame().iloc[:0]
    with pytest.raises(IndexError):
        mod._with_synthetic_bar(empty, "2026-12-10", 1.005)


def test_with_synthetic_bar_move_zero_zeroes_ohlc():
    frame = _synthetic_frame()
    out = mod._with_synthetic_bar(frame, "2026-12-10", 0.0)
    fwd = out.iloc[-1]
    assert fwd["Open"] == 0.0
    assert fwd["High"] == 0.0
    assert fwd["Low"] == 0.0
    assert fwd["Close"] == 0.0
    assert fwd["Volume"] == frame.iloc[-1]["Volume"]


# --- Synthetic unit tests for _sha (tmp-path only) ---


def test_sha_empty_file(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    assert mod._sha(p) == hashlib.sha256(b"").hexdigest()


def test_sha_known_content(tmp_path):
    p = tmp_path / "known.bin"
    p.write_bytes(b"hello world\n")
    assert mod._sha(p) == hashlib.sha256(b"hello world\n").hexdigest()


def test_sha_multichunk_file(tmp_path):
    data = bytes(range(256)) * 200
    p = tmp_path / "multi.bin"
    p.write_bytes(data)
    assert mod._sha(p) == hashlib.sha256(data).hexdigest()


def test_sha_directory_fail_closed(tmp_path):
    d = tmp_path / "adir"
    d.mkdir()
    with pytest.raises(IsADirectoryError):
        mod._sha(d)


def test_sha_missing_file_fail_closed(tmp_path):
    p = tmp_path / "does_not_exist.bin"
    with pytest.raises(FileNotFoundError):
        mod._sha(p)