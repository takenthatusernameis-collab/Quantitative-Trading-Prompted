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

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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
    from research.extend_paper_trading_state import next_trading_session

    last_run = _state_last_run_date()
    target = next_trading_session(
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