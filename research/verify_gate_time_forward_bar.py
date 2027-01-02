"""Gate-time extension path test with a synthetic forward bar.

Materially different from inv339's verify_monday_extension_path.py: that
script exercises the extension against the COMMITTED cache's own max date,
which is a backward replay. This script instead simulates a gate-release
scenario for the next NYSE session after the committed state's last_run_date:

  * clock pinned at 22:00 UTC on the target session's own date (gate-release
    boundary for that session, resolved from the committed state)
  * canonical state last_run_date read from the committed state
  * a synthetic forward bar appended to scratch copies of the committed
    raw cache, so the active write path is exercised against a FORWARD bar
    that the live fetch would return once the target session closes

The target skips market holidays: the weekend-only next_trading_session upper
bound can land on a non-session (the 2027-01-01 gate is a NYSE holiday), which
would make the extension legitimately holiday-hold instead of exercising the
write path. The actual holiday gate is covered by the orchestrator's hold path.

The canonical state and data/raw are never modified: the synthetic frame is
built in-memory from scratch copies and the canonical state is backed up and
restored around the single write. The report and per-day artifact outputs are
also sandboxed (Cycle 1170): generate_paper_report writes config.output_dir and
config.report_path, and those default to the tracked data/ tree and
research/reports/, so a config copy with both fields redirected to a temp dir
is loaded for this run. Verified by comparing the tracked report's SHA256
before and after.

Exit 0 on PASS, 1 on FAIL.
"""
import hashlib
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

# Derive the repository root from this file's location rather than a
# hard-coded absolute path. verify_live_extension_path.py already does this;
# a hard-coded worktree path here would break if the repository is ever
# checked out at a different path (Cycle 1256).
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.extend_paper_trading_state as ext
from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"
REPORT_PATH = ROOT / "research" / "reports" / "paper_trading_rolling.md"
TZ = ZoneInfo("America/New_York")
# Target date is derived from the committed state's next trading session, not
# hard-coded. The state advanced 2026-11-06 -> 2026-11-09 in the post-gate
# run, so a fixed 2026-11-09 target made this script FAIL even though the
# forward extension path itself was correct (Cycle 1186).
TARGET_DATE = None  # resolved from state.last_run_date at runtime
FIXED_NOW = datetime(2026, 11, 9, 22, 0, 0, tzinfo=UTC)


def build_synthetic_frame(last: pd.Timestamp, target: pd.Timestamp) -> pd.DataFrame:
    """Build a MultiIndex (field x symbol) frame from committed raw cache,
    with synthetic bars for every actual NYSE session from ``last`` through
    ``target`` appended, so the extension sees a contiguous slice from the
    prior processed session (feed-hole guard)."""
    frames = {}
    for p in sorted((ROOT / "data" / "raw").glob("*.parquet")):
        sym = Path(p).stem
        if sym == "^VIX":
            continue
        df = pd.read_parquet(p)
        # The committed cache mixes tz-aware UTC indexes (futures/ETF) with
        # tz-naive daily indexes (some rate/futures feeds). Normalize before
        # concatenating so the synthetic forward-bar frame does not fail with
        # "Cannot join tz-naive with tz-aware DatetimeIndex".
        if df.index.tz is None:
            df.index = df.index.tz_localize("UTC")
        else:
            df.index = df.index.tz_convert("UTC")
        frames[sym] = df
    parts = []
    for field in ("Open", "High", "Low", "Close", "Volume"):
        parts.append(
            pd.concat(
                {s: df[field] for s, df in frames.items()},
                axis=1,
                sort=False,
            )
        )
    synth = pd.concat(parts, axis=1, keys=("Open", "High", "Low", "Close", "Volume"))
    synth = synth.sort_index()
    # The committed cache can end well before the state's last_run_date (the
    # raw cache was last refreshed 2026-11-10 while the state advanced to
    # 2026-12-31). Materialize the prior and every intermediate actual session
    # through the target as forward-filled placeholders, with the target moved
    # up 0.5%, so the extension receives the contiguous slice the guard
    # requires; the live fetch supplies the real bars for those sessions.
    existing = set(synth.index)
    extra_dates = [
        d
        for d in pd.bdate_range(last, target)
        if not ext._is_non_trading_day(d.date())
        and pd.Timestamp(d, tz="UTC") not in existing
    ]
    base = synth.iloc[-1]
    rows = []
    for d in extra_dates:
        row = base.copy()
        if d == target:
            row = row * 1.005
        rows.append(row)
    extra_index = pd.DatetimeIndex([pd.Timestamp(d, tz="UTC") for d in extra_dates])
    extra = pd.DataFrame(rows, index=extra_index, columns=synth.columns)
    return pd.concat([synth, extra]).sort_index()


def sandboxed_config() -> PaperTradingConfig:
    """Load the paper config with output_dir/report_path redirected to a
    temp dir, so the write path under test never touches the tracked data/
    or research/reports/ trees."""
    cfg_path = ROOT / "config" / "paper_trading_config.yaml"
    with open(cfg_path) as f:
        cfg = yaml.safe_load(f) or {}
    tmp = Path(tempfile.mkdtemp(prefix="paper-gate-sandbox-"))
    cfg["output_dir"] = str(tmp / "paper_trading")
    cfg["report_path"] = str(tmp / "report.md")
    cfg_path_local = tmp / "paper_trading_config.yaml"
    with open(cfg_path_local, "w") as f:
        yaml.safe_dump(cfg, f)
    return PaperTradingConfig.from_paper_config_yaml(cfg_path_local), tmp


def resolve_target_date(last: pd.Timestamp) -> pd.Timestamp:
    """Next NYSE session strictly after ``last`` (market holidays skipped)."""
    nxt = ext.next_trading_session(last, tz=TZ)
    while ext._is_non_trading_day(nxt.date()):
        nxt = ext.next_trading_session(nxt, tz=TZ)
    return nxt


def main() -> int:
    before_canonical = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    before_report = hashlib.sha256(REPORT_PATH.read_bytes()).hexdigest()
    state = PaperTradingState.from_yaml(STATE_PATH)
    print("state last_run_date:", state.last_run_date, "NAV:", state.current_nav)

    # Resolve the target forward session from the committed state so the
    # synthetic bar always targets the session the live run would extend
    # into next. The pinned clock is set to 22:00 UTC on the target session's
    # own date (gate-release boundary for that session).
    global TARGET_DATE, FIXED_NOW
    last = pd.Timestamp(state.last_run_date)
    target = resolve_target_date(last)
    TARGET_DATE = target.strftime("%Y-%m-%d")
    FIXED_NOW = datetime(target.year, target.month, target.day, 22, 0, 0, tzinfo=UTC)
    print("target session:", TARGET_DATE)
    print("pinned clock:", FIXED_NOW.isoformat(), "ET:", FIXED_NOW.astimezone(TZ))

    synth = build_synthetic_frame(last, target)
    print("synthetic shape:", synth.shape, "max date:", synth.index.max())

    config, tmp = sandboxed_config()
    print("sandbox output_dir:", config.output_dir)
    print("sandbox report_path:", config.report_path)

    def synth_fetch(end_date: str) -> pd.DataFrame:
        return ext.complete_session_view(synth, FIXED_NOW, close_hour=16, tz=TZ)

    # Run the extension against a scratch copy of the canonical state so the
    # canonical paper_trading_state.yaml is never modified. The config is
    # already sandboxed (output_dir/report_path redirected to tmp), so the
    # report and provider digest also land in the temp tree.
    tmp_state = Path(tmp) / "state.yaml"
    shutil.copy2(STATE_PATH, tmp_state)
    ok = True
    try:
        result = ext.run_extension(
            config, tmp_state, FIXED_NOW, synth_fetch, close_hour=16, tz=TZ
        )
        print("RESULT:", result)
        print("target:", result["target"])
        print("sessions_extended:", result["sessions_extended"])
        print("state_writes:", result["state_writes"])
        print("nav_before:", result["nav_before"])
        print("nav_after:", result["nav_after"])
        new_state = PaperTradingState.from_yaml(tmp_state)
        print("new last_run_date:", new_state.last_run_date, "NAV:", new_state.current_nav)

        if result["target"] != TARGET_DATE:
            print(f"FAIL: target != {TARGET_DATE}"); ok = False
        if result["sessions_extended"] != 1:
            print("FAIL: sessions_extended != 1"); ok = False
        if result["state_writes"] != 1:
            print("FAIL: state_writes != 1"); ok = False
        if result["nav_after"] == result["nav_before"]:
            print("FAIL: NAV unchanged"); ok = False
        if new_state.last_run_date != TARGET_DATE:
            print(f"FAIL: written last_run_date != {TARGET_DATE}"); ok = False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    after_canonical = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()
    after_report = hashlib.sha256(REPORT_PATH.read_bytes()).hexdigest()
    if after_canonical != before_canonical:
        print("FAIL: canonical state hash changed"); ok = False
    else:
        print("canonical state hash unchanged:", True)
    if after_report != before_report:
        print("FAIL: tracked report hash changed"); ok = False
    else:
        print("tracked report hash unchanged:", True)

    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())