"""Incremental, session-safe extension of paper-trading state.

Contract: incremental, single state write, idempotent, no strategy change.
Appends at most one completed US trading session per invocation to the
existing paper-trading state, using run_daily_paper_update with market data
sliced to the target session date. Frozen strategy/config/cost model untouched.

Data-integrity contract (Cycle 854):
  * The canonical raw cache (``data/raw``) is READ-ONLY for this tool. Market
    data is downloaded into a scratch directory that is discarded on exit, so
    a monitoring/no-op run can never rewrite the committed dataset.
  * Because that scratch data is discarded, every state extension also writes
    a small provider-price attestation (``provider_digest_YYYYMMDD.json``) into
    the paper-trading output directory: the sha256 of the canonical market
    slice handed to the update plus the last two sessions' closes per universe
    symbol. Sessions that advanced beyond the committed raw cache therefore
    carry an independent, comparable record of the provider inputs instead of
    resting on the state file alone. The write is non-fatal and happens after
    the single state write.
  * Only sessions that have already closed are used. Any in-session
    (partial) daily bar returned by the provider is dropped before slicing.
* The state is written at most once, and only after the update is confirmed
     to have advanced the state to the intended target session.
* A transient provider outage during the post-gate download is converted
      into a clean ``sessions_extended==0`` result with an explicit
      ``fetch_error`` field and zero writes, instead of aborting the
      monitoring run (Cycle 1190).
    * A provider that returns no rows at all for the requested window is
      likewise converted into an explicit ``fetch_error`` (``"empty fetch"``)
      with zero writes, instead of being reported as a clean no-op that is
      indistinguishable from "no completed candidate bar yet" (Cycle 1191).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import tempfile
from collections.abc import Callable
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.yfinance_fetcher import fetch_universe
from src.simulation.paper_trading import (
    PaperTradingConfig,
    PaperTradingState,
    generate_paper_report,
    run_daily_paper_update,
)

FetchFn = Callable[[str], pd.DataFrame]

DIGEST_SCHEMA_VERSION = 1
DIGEST_PREFIX = "provider_digest_"


def _output_dir(config: PaperTradingConfig) -> Path:
    """Resolve ``config.output_dir`` to an absolute path (repo root relative)."""
    out = Path(config.output_dir)
    if not out.is_absolute():
        out = Path(__file__).resolve().parent.parent / out
    return out


def digest_path(paper_dir: Path, session: str) -> Path:
    stamp = pd.Timestamp(session).strftime("%Y%m%d")
    return Path(paper_dir) / f"{DIGEST_PREFIX}{stamp}.json"


def canonical_slice_bytes(frame: pd.DataFrame) -> bytes:
    """Deterministic byte serialization of the market slice handed to the update.

    The slice is the only market input of a record extension. Hashing a
    canonical text rendering (sorted index, sorted ``(field, symbol)`` columns,
    full float precision) gives an input fingerprint that a later governed
    ``data/raw`` refresh or provider re-fetch can be compared against.
    """
    ordered = frame.sort_index()
    columns = sorted(ordered.columns, key=lambda c: (str(c[0]), str(c[1])))
    header = ["date"] + [f"{field}:{sym}" for field, sym in columns]
    lines = [",".join(header)]
    for ts, row in ordered.iterrows():
        stamp = pd.Timestamp(ts)
        if stamp.tz is None:
            stamp = stamp.tz_localize("UTC")
        else:
            stamp = stamp.tz_convert("UTC")
        values = []
        for col in columns:
            value = row[col]
            values.append("" if pd.isna(value) else f"{float(value):.17g}")
        lines.append(",".join([stamp.strftime("%Y-%m-%dT%H:%M:%SZ")] + values))
    return "\n".join(lines).encode("utf-8")


def build_provider_digest(
    frame: pd.DataFrame, target: str, symbols: list[str]
) -> dict:
    """Provider-price attestation for a single extended session.

    Contains (a) the canonical sha256 of the full market slice used by the
    update, and (b) the last two sessions' closes per universe symbol so the
    target session's per-symbol price change is independently checkable.
    """
    slice_ = frame.loc[:target].sort_index()
    if slice_.empty:
        raise ValueError(f"market slice for {target} is empty")
    last = pd.Timestamp(slice_.index[-1]).strftime("%Y-%m-%d")
    if last != target:
        raise ValueError(
            f"market slice ends {last}, expected target session {target}"
        )
    previous_session = None
    if len(slice_) >= 2:
        previous_session = pd.Timestamp(slice_.index[-2]).strftime("%Y-%m-%d")

    prices: dict[str, dict[str, float | None]] = {}
    for sym in symbols:
        column = ("Close", sym)
        if column not in slice_.columns:
            raise ValueError(f"market slice has no Close column for {sym}")
        close = float(slice_[column].iloc[-1])
        previous = (
            float(slice_[column].iloc[-2]) if len(slice_) >= 2 else float("nan")
        )
        prices[sym] = {
            "previous_close": previous if math.isfinite(previous) else None,
            "close": close if math.isfinite(close) else None,
        }

    return {
        "schema_version": DIGEST_SCHEMA_VERSION,
        "session": target,
        "previous_session": previous_session,
        "universe": list(symbols),
        "prices": prices,
        "slice": {
            "rows": len(slice_),
            "columns": len(slice_.columns),
            "first_session": pd.Timestamp(slice_.index[0]).strftime("%Y-%m-%d"),
            "sha256": hashlib.sha256(canonical_slice_bytes(slice_)).hexdigest(),
        },
    }


def write_provider_digest(payload: dict, paper_dir: Path) -> Path:
    """Persist the attestation as deterministic JSON. Returns the written path."""
    path = digest_path(paper_dir, payload["session"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return path



def session_is_complete(
    bar_date: str,
    now_et: datetime,
    close_hour: int = 16,
    tz: ZoneInfo | None = None,
) -> bool:
    """Pure function: True iff the US session for bar_date is complete.

    ``bar_date`` is the *session date* (the UTC date of the daily bar index).
    A session is complete once the following local day has started, or once
    the local clock has passed ``close_hour`` (plus one hour of settlement /
    provider finalisation slack) on the session date itself.
    """
    tz = tz or ZoneInfo("America/New_York")
    d = pd.Timestamp(bar_date).date()
    local_now = now_et.astimezone(tz)
    if local_now.date() > d:
        return True
    return bool(local_now.date() == d and local_now.hour >= close_hour + 1)


def next_trading_session(
    d: pd.Timestamp, tz: ZoneInfo | None = None
) -> pd.Timestamp:
    """Next Mon-Fri session strictly after ``d`` (weekends excluded).

    Market holidays are NOT modelled: the returned date is the next business
    day on the wall-clock calendar, which is the conservative upper bound on
    when a new US equity session can exist.
    """
    tz = tz or ZoneInfo("America/New_York")
    nxt = pd.Timestamp(d).normalize() + pd.Timedelta(days=1)
    while nxt.weekday() >= 5:  # Saturday=5, Sunday=6
        nxt += pd.Timedelta(days=1)
    return nxt


_NYSE_HOLIDAY_CALENDAR: AbstractHolidayCalendar | None = None


def _nyse_holiday_dates(start, end) -> set:
    """US market holidays (NYSE calendar) in ``[start, end]``.

    Federal holidays minus Columbus Day / Veterans Day (both NYSE sessions) plus
    Good Friday (NYSE closed, not federal). Mirrors
    research/verify_forward_extension_path.py so the extension and the
    verification path agree on the session calendar.
    """
    global _NYSE_HOLIDAY_CALENDAR
    if _NYSE_HOLIDAY_CALENDAR is None:
        rules = [
            r for r in USFederalHolidayCalendar.rules
            if r.name not in ("Columbus Day", "Veterans Day")
        ]
        rules = rules + [GoodFriday]
        _NYSE_HOLIDAY_CALENDAR = AbstractHolidayCalendar(rules=rules)
    return {ts.date() for ts in _NYSE_HOLIDAY_CALENDAR.holidays(start=start, end=end)}


def _is_non_trading_day(day) -> bool:
    """True for weekends and US market holidays.

    The provider normally omits non-trading-day rows, but a feed that returns a
    holiday row (or a merged/stale feed) must not be extended: appending a
    non-session would corrupt run_history. The extension therefore filters
    candidate dates through this calendar instead of trusting row presence.
    """
    ts = pd.Timestamp(day)
    if ts.weekday() >= 5:
        return True
    day_start = ts.normalize()
    return day_start.date() in _nyse_holiday_dates(
        day_start - pd.Timedelta(days=1), day_start + pd.Timedelta(days=1)
    )


def next_actual_trading_session(
    d: pd.Timestamp, tz: ZoneInfo | None = None
) -> pd.Timestamp:
    """Next actual US trading session strictly after ``d``.

    Skips weekends and NYSE holidays (the same calendar used by
    :func:`_is_non_trading_day`), unlike :func:`next_trading_session`, which is
    the documented weekend-only conservative upper bound.
    """
    tz = tz or ZoneInfo("America/New_York")
    nxt = pd.Timestamp(d).normalize() + pd.Timedelta(days=1)
    while _is_non_trading_day(nxt):
        nxt += pd.Timedelta(days=1)
    return nxt


def build_readiness(
    state: PaperTradingState,
    now_et: datetime,
    close_hour: int = 16,
    tz: ZoneInfo | None = None,
) -> dict:
    """Explicit, testable readiness diagnostic for the extension path.

    Reports the last processed session, the clock-gate state, and the next
    expected US trading session -- the actual NYSE session, skipping weekends
    and market holidays -- together with the local time at which that session
    becomes usable. The conservative weekend-only upper bound is reported
    separately as ``next_upper_bound_session``. Pure function: it touches no
    files, no network state, and no configuration.
    """
    tz = tz or ZoneInfo("America/New_York")
    local_now = now_et.astimezone(tz)
    last_run = state.last_run_date

    if last_run is None:
        next_calendar = None
        gate_released = True  # fresh state: fall through to the candidate scan
    else:
        next_calendar = (pd.Timestamp(last_run) + pd.Timedelta(days=1)).strftime(
            "%Y-%m-%d"
        )
        gate_released = session_is_complete(
            next_calendar, now_et, close_hour=close_hour, tz=tz
        )

    if last_run is None:
        next_session = pd.Timestamp(local_now.date())
        next_upper_bound_session = next_session
    else:
        next_upper_bound_session = next_trading_session(
            pd.Timestamp(last_run), tz=tz
        )
        next_session = next_actual_trading_session(
            pd.Timestamp(last_run), tz=tz
        )

    next_session_str = next_session.strftime("%Y-%m-%d")
    next_upper_bound_str = next_upper_bound_session.strftime("%Y-%m-%d")
    complete_time = (
        f"{close_hour + 1:02d}:00 ET on {next_session_str} "
        "(or the start of the following local day)"
    )
    next_session_complete = session_is_complete(
        next_session_str, now_et, close_hour=close_hour, tz=tz
    )

    # Candidate availability (Cycle 1032). The readiness diagnostic previously
    # reported the clock gate and the next expected session but never stated
    # whether a completed candidate session actually exists to extend into.
    # "gate released" is NOT "ready to extend": the gate only guarantees that
    # the calendar day after the last processed session has started; the
    # candidate session itself must also have occurred and closed before its
    # bar can enter a state extension. Making this explicit prevents a
    # monitoring run whose gate has released from being misread as actionable
    # when the next session is still in the future (the live production
    # blocker: Sunday, last run Friday, next session Monday).
    if last_run is None:
        candidate_available = True
        candidate_reason = "fresh state: no prior session to extend from"
    elif next_session_complete:
        candidate_available = True
        candidate_reason = (
            f"next session {next_session_str} has occurred and closed"
        )
    else:
        candidate_available = False
        next_date = pd.Timestamp(next_session_str).date()
        if next_date > local_now.date():
            detail = (
                f"in the future (today is {local_now.strftime('%Y-%m-%d')})"
            )
        elif next_date == local_now.date():
            detail = "today and still in progress"
        else:
            detail = "occurred but not yet closed"
        candidate_reason = (
            f"next session {next_session_str} has not closed yet ({detail}); "
            "no completed candidate bar exists to extend into"
        )

    return {
        "last_run_date": last_run,
        "now_et_iso": now_et.isoformat(),
        "now_et_str": local_now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "next_calendar_day": next_calendar,
        "clock_gate_released": gate_released,
        "next_expected_session": next_session_str,
        "next_session_weekday": next_session.strftime("%A"),
        "next_upper_bound_session": next_upper_bound_str,
        "next_upper_bound_session_weekday": next_upper_bound_session.strftime("%A"),
        "next_session_complete_time": complete_time,
        "next_session_already_complete": next_session_complete,
        "candidate_available": candidate_available,
        "candidate_reason": candidate_reason,
        "required_completeness": (
            "the clock gate releases once the calendar day after last_run_date "
            "has started, or the local clock passes "
            f"{close_hour + 1:02d}:00 ET on a session date; a candidate session "
            "is then usable only once it is itself complete"
        ),
        "holidays_note": (
            "next_expected_session is the actual NYSE session (weekends and "
            "market holidays skipped); next_upper_bound_session is the "
            "weekend-only upper bound, where market holidays are not modelled"
        ),
    }


def print_readiness(report: dict) -> None:
    print("=== paper-trading extension readiness ===")
    print(f"last processed session:   {report['last_run_date']}")
    print(f"current time (ET):       {report['now_et_str']}")
    print(f"clock gate:              "
          f"{'released' if report['clock_gate_released'] else 'NOT released'}")
    if report["next_calendar_day"] is not None:
        print(f"gate checks day after:   {report['next_calendar_day']}")
    print(f"next expected session:    "
          f"{report['next_expected_session']} ({report['next_session_weekday']})")
    print(f"session usable after:     {report['next_session_complete_time']}")
    print(f"session already complete: {report['next_session_already_complete']}")
    print(f"candidate available:     "
          f"{'yes' if report['candidate_available'] else 'no'}")
    print(f"candidate reason:        {report['candidate_reason']}")
    print(f"completeness rule:       {report['required_completeness']}")
    print(f"note:                    {report['holidays_note']}")


def complete_session_view(
    data: pd.DataFrame,
    now_et: datetime,
    close_hour: int = 16,
    tz: ZoneInfo | None = None,
) -> pd.DataFrame:
    """Return only the rows of ``data`` that belong to completed sessions.

    Provider daily bars for the in-progress session are partial (volume and
    high/low are still moving); they must never enter a state extension.
    """
    if data is None or len(data) == 0:
        return data
    keep = [
        session_is_complete(
            pd.Timestamp(ts).strftime("%Y-%m-%d"), now_et, close_hour=close_hour, tz=tz
        )
        for ts in data.index
    ]
    return data.loc[keep]


def _noop_result(nav_before: float, reason: str, **extra) -> dict:
    """Explicit zero-write no-op record with a machine-readable reason.

    The orchestrator distinguishes a legitimate hold (the gate date is a
    non-trading day and the state is already at the latest completed session)
    from a genuine incomplete cycle (provider gap / in-progress / fetch
    failure), which must still fail closed.
    """
    result = {
        "target": None,
        "sessions_extended": 0,
        "nav_before": nav_before,
        "nav_after": nav_before,
        "state_writes": 0,
        "fetch_error": None,
        "no_op_reason": reason,
    }
    result.update(extra)
    return result


def run_extension(
    config: PaperTradingConfig,
    state_path: Path,
    now_et: datetime,
    fetch: FetchFn,
    dry_run: bool = False,
    through: str | None = None,
    close_hour: int = 16,
    tz: ZoneInfo | None = None,
) -> dict:
    """Extend the paper-trading state by at most one completed session.

    ``fetch(end_date)`` must return the universe market data up to (and
    including) ``end_date``; the caller owns the download location so the
    canonical raw cache can be kept read-only.
    """
    state = PaperTradingState.from_yaml(state_path)
    nav_before = state.current_nav

    # Clock gate before any download. If the local clock has not yet passed
    # close_hour+1 on the calendar day after the last processed session, no
    # candidate session can be complete, so the fetch is skipped entirely.
    # This keeps monitoring/no-op runs off the network (Cycle 854: the
    # canonical raw cache is read-only and a no-op run must not re-download
    # the universe to discover that the clock has not advanced).
    tz = tz or ZoneInfo("America/New_York")
    if state.last_run_date is None:
        # Fresh state: no prior session to extend from; fall through to the
        # normal candidate scan below.
        last_run = None
    else:
        last_run = pd.Timestamp(state.last_run_date).date()
        next_calendar = (pd.Timestamp(state.last_run_date) + pd.Timedelta(days=1)).strftime(
            "%Y-%m-%d"
        )
        if not session_is_complete(next_calendar, now_et, close_hour=close_hour, tz=tz):
            return _noop_result(nav_before, "clock_gate_not_released")

    # Candidate new sessions strictly after the last processed session.
    end_fetch = (
        (pd.Timestamp(state.last_run_date) + pd.Timedelta(days=7)).strftime("%Y-%m-%d")
        if state.last_run_date is not None
        else now_et.strftime("%Y-%m-%d")
    )
    try:
        data = fetch(end_fetch)
    except Exception as exc:  # noqa: BLE001 - transient provider outage
        # A transient provider outage (HTTP 429, dropped connection, rate
        # limit) at the gate-release moment must not abort the monitoring run.
        # The acceptance contract requires an explicit sessions_extended==0
        # record with a reason and zero writes; crashing instead leaves no
        # durable evidence and no way to distinguish "no candidate bar" from
        # "the fetch died". Fail closed to the no-op result.
        return _noop_result(
            nav_before,
            "fetch_error",
            fetch_error=f"{type(exc).__name__}: {exc}",
        )
    # An empty frame is a fetch failure, not a clean no-op. The exception
    # path above already covers a provider that dies mid-download; a provider
    # that returns zero rows (silent, no exception) would otherwise surface as
    # ``fetch_error: None`` with ``sessions_extended: 0`` -- indistinguishable
    # from a legitimate "no completed candidate bar yet" and therefore invisible
    # to the monitoring loop. Fail closed to the same explicit no-op record
    # (Cycle 1191).
    if data is None or len(data) == 0:
        return _noop_result(
        nav_before,
        "fetch_error",
        fetch_error=(
            "empty fetch: provider returned no completed candidate bar "
            f"for window ending {end_fetch}"
        ),
    )
    candidate_dates = sorted(
        d for d in data.index.unique()
        if last_run is None or pd.Timestamp(d).date() > last_run
    )
    # Skip weekends/market holidays even if a feed returned a row for them: a
    # non-session must never become a run_history entry.
    candidate_dates = [
        d for d in candidate_dates
        if not _is_non_trading_day(pd.Timestamp(d).date())
    ]

    if through:
        thr = pd.Timestamp(through).date()
        candidate_dates = [d for d in candidate_dates if pd.Timestamp(d).date() <= thr]

    target = None
    for d in candidate_dates:
        ds = pd.Timestamp(d).strftime("%Y-%m-%d")
        if session_is_complete(ds, now_et, close_hour=close_hour, tz=tz):
            target = ds
            break

    result = {
        "target": target,
        "sessions_extended": 0,
        "nav_before": nav_before,
        "nav_after": nav_before,
        "state_writes": 0,
        "fetch_error": None,
        "no_op_reason": None,
    }

    if target is None:
        if last_run is None:
            result["no_op_reason"] = "no_candidate_bar"
        elif _is_non_trading_day(
            (pd.Timestamp(last_run) + pd.Timedelta(days=1)).date()
        ):
            # The calendar day after the last processed session is itself a
            # non-trading day and no newer session has closed: the state is
            # already at the latest completed session. A legitimate hold, not
            # an incomplete cycle.
            result["no_op_reason"] = "holiday_hold"
        elif candidate_dates:
            result["no_op_reason"] = "no_complete_candidate"
        else:
            result["no_op_reason"] = "no_candidate_bar"
        return result

    if dry_run:
        result["sessions_extended"] = 1
        result["dry_run"] = True
        return result

    # Backup the state before the single write. The backup is removed on both
    # the success and the failure paths: a leftover ``.backup`` file under
    # ``data/`` would show up in ``git status --porcelain data/`` and break the
    # acceptance criterion that the data tree stays clean after an extension
    # (Cycle 868).
    backup_path = Path(str(state_path) + ".backup")
    shutil.copy2(state_path, backup_path)

    try:
        target_ts = pd.Timestamp(target)
        fetch_end = (target_ts + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        all_data = fetch(fetch_end)
        max_date = pd.Timestamp(all_data.index.max()).strftime("%Y-%m-%d")
        if pd.Timestamp(max_date) < pd.Timestamp(target):
            raise RuntimeError(
                f"captured index max {max_date} < target session {target}"
            )

        market_slice = all_data.loc[:target]
        # The candidate scan above drops non-sessions, but the slice handed to
        # the simulation and used for the provider digest must too. A feed that
        # returns a holiday row (or a merged/stale feed) must not be simulated
        # as a session, and the digest's previous_session must be the prior
        # actual trading session rather than a weekend/holiday row.
        market_slice = market_slice[
            [
                not _is_non_trading_day(pd.Timestamp(day).date())
                for day in market_slice.index
            ]
        ]
        if (
            market_slice.empty
            or pd.Timestamp(market_slice.index.max()).date()
            < pd.Timestamp(target).date()
        ):
            raise RuntimeError(
                f"market slice for {target} contains no row for the target "
                "session after removing non-sessions; no write performed"
            )

        # The simulation forward-fills any session missing from the supplied
        # slice, so a feed hole between the prior processed session and the
        # target would be recorded as a fabricated zero-return session. The
        # slice must therefore contain every actual NYSE session from the
        # prior session through the target; fail closed otherwise (no write).
        if state.last_run_date is not None:
            prior = pd.Timestamp(state.last_run_date).date()
            expected_sessions = {
                d.date()
                for d in pd.bdate_range(prior, pd.Timestamp(target).date())
                if not _is_non_trading_day(d)
            }
            present_sessions = {
                pd.Timestamp(d).date()
                for d in market_slice.index
                if pd.Timestamp(d).date() >= prior
            }
            missing = sorted(expected_sessions - present_sessions)
            if missing:
                raise RuntimeError(
                    "market slice for "
                    f"{target} is missing actual NYSE session(s) "
                    f"{', '.join(str(d) for d in missing)} between "
                    f"{state.last_run_date} and the target after removing "
                    "non-sessions; no write performed"
                )

        new_state, _artifacts = run_daily_paper_update(
            config, state, market_data=market_slice
        )

        if new_state.last_run_date != target:
            raise RuntimeError(
                f"state advanced to {new_state.last_run_date} instead of {target}; "
                "no write performed"
            )

        # Single write.
        new_state.to_yaml(state_path)
        generate_paper_report(new_state, config)

        # Provider-price attestation for this session. The market data lives
        # only in the discarded scratch directory, so without this the session
        # can never be re-derived or cross-checked (the raw cache is read-only
        # for this tool). The write is non-fatal and happens strictly after the
        # state write: a digest defect must never block or roll back a valid
        # state extension.
        digest_file: Path | None = None
        digest_error: str | None = None
        try:
            digest_payload = build_provider_digest(
                market_slice, target, list(config.universe)
            )
            digest_file = write_provider_digest(digest_payload, _output_dir(config))
        except Exception as exc:  # noqa: BLE001 - attestation must not block
            digest_error = f"{type(exc).__name__}: {exc}"
    finally:
        if backup_path.exists():
            backup_path.unlink()

    result["sessions_extended"] = 1
    result["nav_after"] = new_state.current_nav
    result["state_writes"] = 1
    result["provider_digest"] = str(digest_file) if digest_file else None
    result["digest_error"] = digest_error
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--through", default=None)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    config_path = repo_root / "config" / "paper_trading_config.yaml"
    config = PaperTradingConfig.from_paper_config_yaml(config_path)
    with open(config_path) as f:
        raw_cfg = yaml.safe_load(f)
    state_path = repo_root / raw_cfg["state_path"]

    tz = ZoneInfo(raw_cfg["data_refresh"]["timezone"])
    close_hour = raw_cfg["data_refresh"]["market_close_hour"]
    now_et = datetime.now(UTC)

    # Scratch download dir: the canonical data/raw cache is never written by
    # this tool, so monitoring runs cannot mutate the committed dataset.
    with tempfile.TemporaryDirectory(prefix="paper-extend-raw-") as scratch:

        def fetch(end_date: str) -> pd.DataFrame:
            raw = fetch_universe(
                config.universe,
                config.history_start,
                end_date,
                raw_dir=scratch,
                force=True,
                append_only=False,
            )
            return complete_session_view(raw, now_et, close_hour=close_hour, tz=tz)

        result = run_extension(
            config,
            state_path,
            now_et,
            fetch,
            dry_run=args.dry_run,
            through=args.through,
            close_hour=close_hour,
            tz=tz,
        )

    # Explicit readiness diagnostic (acceptance criterion 2): the same clock
    # gate the extension logic uses, surfaced as a stable report. It is
    # computed from the committed state and the live clock only; nothing under
    # data/ or config/ is read or written by it.
    readiness = build_readiness(
        PaperTradingState.from_yaml(state_path),
        now_et,
        close_hour=close_hour,
        tz=tz,
    )
    print_readiness(readiness)

    target = result["target"]
    if target is None:
        print("no new completed session")
        print(f"no_op_reason: {result.get('no_op_reason') or 'unknown'}")
        print("sessions extended: 0")
        print(f"NAV before: {result['nav_before']}")
        print(f"NAV after: {result['nav_after']}")
        print("state write count: 0")
        if result.get("fetch_error"):
            print(f"fetch error: {result['fetch_error']}")
        print("raw cache: scratch (canonical data/raw untouched)")
        return 0

    print(f"target session: {target}")
    if args.dry_run:
        print("DRY RUN: would extend to", target)
        print("sessions extended: 1 (dry-run, no write)")
        print("raw cache: scratch (canonical data/raw untouched)")
        return 0

    print("sessions extended: 1")
    print(f"NAV before: {result['nav_before']}")
    print(f"NAV after: {result['nav_after']}")
    print("state write count: 1")
    if result.get("provider_digest"):
        print(f"provider digest: {result['provider_digest']}")
    if result.get("digest_error"):
        print(f"provider digest error: {result['digest_error']}")
    print("raw cache: scratch (canonical data/raw untouched)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
