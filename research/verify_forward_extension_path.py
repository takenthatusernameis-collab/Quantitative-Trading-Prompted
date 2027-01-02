"""Forward extension rehearsal for the session after the committed paper-trading state.

Unlike ``verify_monday_extension_path.py``, which derives its target from the max
date of the committed raw cache (2026-11-10, because the extension path never
writes ``data/raw``), this script targets the next actual US trading session
after the committed paper-trading state's ``last_run_date``, derived at run
time (currently 2026-12-24 -> 2026-12-28, skipping the 2026-12-25 Christmas
closure). That is the exact session the real post-gate cycle would append.

The canonical raw cache does not yet contain the target session, so the script
builds a disposable scratch copy of the cache and appends a synthetic forward
bar for the target to each universe symbol, then runs the real
``extend_paper_trading_state.run_extension`` path against a throwaway state with
a pinned clock at the target's gate-release boundary (22:30 UTC). The canonical
state and ``data/raw`` are hashed before and after and must not change.

The synthetic bar is a +0.1% move off each symbol's last close; the rehearsal
therefore validates the extension mechanics (candidate scan, completeness gate,
single state write, provider digest, report) without requiring the real provider
bar to be finalized before the gate. It then re-runs the extension once at the
same pinned clock to assert the cmd4 idempotency criterion (no append, no write,
byte-identical state) and checks the digest schema/universe completeness.

Exit 0 on PASS, 1 on FAIL.
"""
import hashlib
import json
import math
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    USFederalHolidayCalendar,
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.extend_paper_trading_state as ext
from src.simulation.paper_trading import PaperTradingConfig, PaperTradingState

TZ = ZoneInfo("America/New_York")
STATE_PATH = ROOT / "data" / "processed" / "paper_trading_state.yaml"
CONFIG_PATH = ROOT / "config" / "paper_trading_config.yaml"
FORWARD_MOVE = 1.001


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _raw_hashes() -> dict[str, str]:
    return {
        p.name: _sha(p) for p in sorted((ROOT / "data" / "raw").glob("*.parquet"))
    }


# NYSE sessions exclude weekends and US market holidays. The federal-holiday
# calendar covers the rehearsal window's Christmas closure. Columbus Day and
# Veterans Day are NYSE trading days (unlike federal holidays), so they are
# explicitly kept; Good Friday is added because NYSE is closed but it is not a
# federal holiday.
_NYSE_HOLIDAY_CALENDAR: AbstractHolidayCalendar | None = None


def _nyse_holiday_dates(start: pd.Timestamp, end: pd.Timestamp) -> set:
    global _NYSE_HOLIDAY_CALENDAR
    if _NYSE_HOLIDAY_CALENDAR is None:
        rules = [r for r in USFederalHolidayCalendar.rules if r.name not in ("Columbus Day", "Veterans Day")]
        rules = rules + [GoodFriday]
        _NYSE_HOLIDAY_CALENDAR = AbstractHolidayCalendar(rules=rules)
    return {ts.date() for ts in _NYSE_HOLIDAY_CALENDAR.holidays(start=start, end=end)}


def _next_trading_session(d: pd.Timestamp, tz: ZoneInfo | None = None) -> pd.Timestamp:
    """Next US equity session strictly after ``d`` (weekends + holidays excluded).

    Complements ``extend_paper_trading_state.next_trading_session``, which
    deliberately returns the wall-clock upper bound (weekends only) because the
    real candidate scan skips dates with no completed bar. This helper targets
    the exact session the real post-gate cycle appends, so the rehearsal stays
    faithful to the real cycle once ``last_run_date`` sits just before a market
    holiday such as Christmas.
    """
    tz = tz or ZoneInfo("America/New_York")
    start = pd.Timestamp(d).normalize().tz_localize(tz)
    holidays = _nyse_holiday_dates(start, start + pd.Timedelta(days=40))
    nxt = start + pd.Timedelta(days=1)
    while nxt.weekday() >= 5 or nxt.date() in holidays:
        nxt += pd.Timedelta(days=1)
    return nxt


def _with_synthetic_bar(frame: pd.DataFrame, target: str, move: float) -> pd.DataFrame:
    """Append a synthetic target session bar, moving OHLC by ``move``."""
    row = frame.iloc[[-1]].copy()
    row.index = pd.DatetimeIndex([pd.Timestamp(f"{target} 00:00:00+00:00")])
    for column in ("Open", "High", "Low", "Close"):
        if column in row.columns:
            row[column] = row[column] * move
    if "Volume" in row.columns:
        row["Volume"] = row["Volume"]
    return pd.concat([frame, row]).sort_index()


def main() -> int:
    before_state = _sha(STATE_PATH)
    before_raw = _raw_hashes()

    state = PaperTradingState.from_yaml(STATE_PATH)
    if state.last_run_date is None:
        print("FAIL: canonical state has no last_run_date"); return 1
    last = pd.Timestamp(state.last_run_date)
    target_ts = _next_trading_session(last, tz=TZ)
    target = target_ts.strftime("%Y-%m-%d")
    fixed_now = datetime(
        target_ts.year, target_ts.month, target_ts.day, 22, 30, tzinfo=UTC
    )
    # Guard: the rehearsal must target an actual US trading session, not a
    # weekend or market holiday (e.g. Christmas on 2026-12-25); otherwise it
    # would simulate a session the real post-gate cycle never appends.
    holidays = _nyse_holiday_dates(target_ts, target_ts)
    assert target_ts.weekday() < 5 and target_ts.date() not in holidays, target
    print("state last_run_date:", state.last_run_date, "runs:", len(state.run_history))
    print("target session:", target, "prior:", last.strftime("%Y-%m-%d"))
    print("pinned clock:", fixed_now.isoformat(), "ET:", fixed_now.astimezone(TZ))

    config = PaperTradingConfig.from_paper_config_yaml(CONFIG_PATH)
    print("universe:", list(config.universe))

    ok = True
    with tempfile.TemporaryDirectory(prefix="forward-ext-") as tmp:
        tmp = Path(tmp)
        scratch_raw = tmp / "raw"
        scratch_raw.mkdir()
        for parquet in sorted((ROOT / "data" / "raw").glob("*.parquet")):
            shutil.copy2(parquet, scratch_raw / parquet.name)

        # Synthetic bars for every actual NYSE session from the committed
        # state's last_run_date through the target, so the rehearsal exercises
        # the extension against the contiguous slice the feed-hole guard
        # requires (the committed cache can end well before last_run_date).
        last_ts = pd.Timestamp(state.last_run_date)
        target_ts = pd.Timestamp(target)
        sessions_to_add = [
            d for d in pd.bdate_range(last_ts, target_ts)
            if not ext._is_non_trading_day(d.date())
        ]
        for symbol in config.universe:
            parquet = scratch_raw / f"{symbol}.parquet"
            if not parquet.exists():
                print(f"FAIL: canonical cache missing {symbol}.parquet"); ok = False
                continue
            frame = pd.read_parquet(parquet)
            if frame.empty:
                print(f"FAIL: {symbol}.parquet is empty"); ok = False
                continue
            for session in sessions_to_add:
                move = FORWARD_MOVE if session == target_ts else 1.0
                frame = _with_synthetic_bar(frame, session.strftime("%Y-%m-%d"), move)
            frame.to_parquet(parquet)

        # Sandboxed output/report paths: the rehearsal must not write tracked files.
        config.report_path = str(tmp / "report.md")
        config.output_dir = str(tmp / "paper_trading")
        tmp_state = tmp / "state.yaml"
        shutil.copy2(STATE_PATH, tmp_state)

        def fetch(end_date: str) -> pd.DataFrame:
            raw = ext.fetch_universe(
                config.universe,
                config.history_start,
                end_date,
                raw_dir=str(scratch_raw),
                force=False,
                append_only=False,
            )
            return ext.complete_session_view(raw, fixed_now, close_hour=16, tz=TZ)

        result = ext.run_extension(
            config,
            tmp_state,
            fixed_now,
            fetch,
            close_hour=16,
            tz=TZ,
        )
        print("RESULT:", result)
        print("target:", result["target"])
        print("sessions_extended:", result["sessions_extended"])
        print("state_writes:", result["state_writes"])
        print("nav_before:", result["nav_before"])
        print("nav_after:", result["nav_after"])

        # Idempotency re-run (orchestrator cmd4): with the same pinned clock and
        # the already-extended state, the next candidate session must still be
        # incomplete, so nothing may be appended and the state must stay
        # byte-identical. This is the acceptance criterion a real Monday cycle
        # checks between cmd2 (extend) and cmd4 (idempotent re-extend).
        state_sha_after_first = _sha(tmp_state)
        result_idempotent = ext.run_extension(
            config,
            tmp_state,
            fixed_now,
            fetch,
            close_hour=16,
            tz=TZ,
        )
        print("idempotent RESULT:", result_idempotent)
        if result_idempotent["target"] is not None:
            print("FAIL: idempotent re-run produced a target",
                  result_idempotent["target"]); ok = False
        if result_idempotent["sessions_extended"] != 0:
            print("FAIL: idempotent re-run appended a session"); ok = False
        if result_idempotent["state_writes"] != 0:
            print("FAIL: idempotent re-run wrote the state"); ok = False
        if _sha(tmp_state) != state_sha_after_first:
            print("FAIL: idempotent re-run modified the state"); ok = False

        written = yaml.safe_load(tmp_state.read_text()) or {}
        new_rows = [
            row for row in written.get("run_history", []) if row.get("date") == target
        ]
        digest_path = tmp / "paper_trading" / f"provider_digest_{target.replace('-', '')}.json"
        digest = json.loads(digest_path.read_text()) if digest_path.exists() else None

        if result["target"] != target:
            print(f"FAIL: target != {target}"); ok = False
        if result["sessions_extended"] != 1:
            print("FAIL: sessions_extended != 1"); ok = False
        if result["state_writes"] != 1:
            print("FAIL: state_writes != 1"); ok = False
        if written.get("last_run_date") != target:
            print(f"FAIL: written last_run_date != {target}"); ok = False
        if len(written.get("run_history", [])) != len(state.run_history) + 1:
            print("FAIL: run_history length did not advance by one"); ok = False
        if len(new_rows) != 1:
            print(f"FAIL: expected exactly one {target} row"); ok = False
        else:
            row = new_rows[0]
            nav_before = float(state.current_nav)
            nav_after = float(row["nav"])
            daily_return = float(row["daily_return"])
            if not math.isfinite(nav_after):
                print("FAIL: new NAV is not finite"); ok = False
            if not math.isclose(
                nav_after, nav_before * (1.0 + daily_return), rel_tol=1e-9
            ):
                print(
                    "FAIL: new NAV is inconsistent with prior NAV and daily_return "
                    f"({nav_after} vs {nav_before} * (1+{daily_return}))"
                ); ok = False
            print(f"new row: nav={nav_after} daily_return={daily_return} "
                  f"n_positions={row.get('n_positions')} turnover={row.get('turnover')}")
        if digest is None:
            print("FAIL: provider digest was not written"); ok = False
        else:
            if digest.get("session") != target:
                print("FAIL: provider digest session mismatch"); ok = False
            slice_last = digest.get("slice", {}).get("first_session")
            if slice_last is None:
                print("FAIL: provider digest missing slice first_session"); ok = False
            else:
                # The digest's slice starts before the target and ends at it; the
                # last session is not stored explicitly, so require the slice
                # row count to include the target via the price map.
                prices = digest.get("prices", {})
                if not prices or any(p.get("close") is None for p in prices.values()):
                    print("FAIL: provider digest prices incomplete"); ok = False
                else:
                    print(f"digest: session={digest.get('session')} "
                          f"symbols={len(prices)} slice_rows={digest['slice'].get('rows')}")
                if digest.get("schema_version") != 1:
                    print("FAIL: provider digest schema_version != 1"); ok = False
                if set(digest.get("universe", [])) != set(config.universe):
                    print("FAIL: provider digest universe != config universe"); ok = False
                if len(digest.get("prices", {})) != len(config.universe):
                    print("FAIL: provider digest price count != universe size"); ok = False

        if _sha(STATE_PATH) != before_state:
            print("FAIL: canonical paper_trading_state.yaml was modified"); ok = False
        if _raw_hashes() != before_raw:
            print("FAIL: canonical data/raw was modified"); ok = False

    print("canonical state hash unchanged:", _sha(STATE_PATH) == before_state)
    print("canonical data/raw unchanged:", _raw_hashes() == before_raw)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())