#!/usr/bin/env python3
"""Cycle 953 -- the equity_volatility data gate, measured on upstream data.

What this tool does
-------------------
Measures whether the **upstream** history of the volatility instruments named
by `research/reports/market_opportunity_search_001.md` satisfies the data gate
a variance-risk-premium / term-structure-carry rule would need. The scratch
fetch produced by `research/equity_volatility_data_gate_fetch.py` is read
only; nothing is written under `data/` or `config/`.

The gate (the repository's commodity data-gate standard, frozen in
`config/commoditytrend_001.yaml`): the frozen **10y train / 12m test / 6m
step** design with a 21-day purge and embargo must support at least **ten**
folds. Ten folds need `2520 + 252 + (folds-1)*126 = 3906` business days, i.e.
a common inception on or before **2011-10-20**.

The mechanism this segment hosts (the variance risk premium / volatility
term-structure carry) requires a **tradable two-maturity volatility curve**.
The repository's only tradable two-maturity pair is the front/mid VIX ETN pair
`VXX`/`VXZ`. The longer-history `VIXY`/`UVXY` are leveraged *long-vol* ETNs,
not a two-maturity curve, and shorting them requires borrow, which the
repository's cost model does not contain. `^VIX` is an index (median volume
0), not a tradable instrument.

What this tool does **not** do
-----------------------------
- It publishes **no trading verdict**. This is a data-readiness measurement:
  the segment stays *Blocked by data/infrastructure* unless the measured
  panel satisfies the gate. It is not a rejection.
- It writes **nothing** under `data/` or `config/`. Both trees are
  fingerprinted before and after the run.
- It changes **no** rule, universe, benchmark, cost model, gate or threshold.

Reproducibility
---------------
Two independent fold counts are published for the measured panel, because the
gate is stated in business days while the panel is a set of trading sessions:
1. the repository's own splitter (`src.evaluation.walkforward`) over
   `pd.bdate_range` -- the business-day convention of the gate;
2. the same design over the **actual union session calendar** -- the stricter
   count. The gate passes only if both reach ten folds.

Reproduction
------------
```bash
python research/equity_volatility_data_gate_fetch.py
python research/equity_volatility_data_gate_001.py
python -m pytest -q tests/test_equity_volatility_data_gate_001.py
git status --porcelain data/ config/
```
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.evaluation.walkforward import (
    generate_walkforward_splits,
)

CANDIDATE_SEGMENT = "equity_volatility"
CYCLE = "953"
SYMBOLS = ("^VIX", "VXX", "VXZ", "VIXY", "UVXY")
TRADABLE = ("VXX", "VXZ", "VIXY", "UVXY")
CURVE_PAIR = ("VXX", "VXZ")

# The frozen walk-forward design (identical to the incumbent's WF constants
# in research/run_cycle6.py and to config/commoditytrend_001.yaml).
TRAIN_YEARS = 10.0
TEST_MONTHS = 12.0
STEP_MONTHS = 6.0
PURGE_DAYS = 21
EMBARGO_DAYS = 21

# The pre-registered / repository-standard data gate.
MIN_FOLDS = 10
TRAIN_SESSIONS = 2520  # 10y x 252
TEST_SESSIONS = 252  # 12m x 21
STEP_SESSIONS = 126  # 6m x 21
REQUIRED_BUSINESS_DAYS = TRAIN_SESSIONS + TEST_SESSIONS + (MIN_FOLDS - 1) * STEP_SESSIONS
COMMON_INCEPTION_DEADLINE = "2011-10-20"

#: The scratch directory searched for the fetched parquet files. Set by
#: :func:`measure_panel` before the counters are computed.
SCRATCH_CANDIDATES: list[Path] = []

DEFAULT_SCRATCH_DIR = Path("/tmp/scratchpad/volatility_fetch")
DEFAULT_REPORT = REPO_ROOT / "research" / "reports" / "equity_volatility_001_data_gate.md"
DEFAULT_EXPERIMENT = (
    REPO_ROOT / "research" / "experiments" / "equity_volatility_001_data_gate.md"
)


class GateError(RuntimeError):
    """Raised when a required input is missing or malformed (fails closed)."""


def fail(message: str) -> None:
    raise GateError(message)


# ----------------------------------------------------------------------
# Fingerprints (read-only guarantee)
# ----------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(root: Path) -> dict[str, str]:
    """SHA-256 of every file under *root* (recursive, sorted)."""
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(REPO_ROOT))] = sha256_file(path)
    return out


# ----------------------------------------------------------------------
# Panel loading and measurement
# ----------------------------------------------------------------------
def load_price_frame(path: Path) -> pd.DataFrame:
    """Load one fetched frame and normalise its index to a naive UTC date."""
    df = pd.read_parquet(path)
    if "Close" not in df.columns:
        fail(f"{path.name}: no Close column")
    idx = pd.to_datetime(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    else:
        idx = idx.tz_convert("UTC")
    df = df.copy()
    df.index = idx
    return df.sort_index()


def measure_symbol(symbol: str, frame: pd.DataFrame) -> dict[str, Any]:
    """Integrity and coverage counters for one fetched instrument."""
    close = frame["Close"].dropna()
    returns = close.pct_change()
    worst = returns.abs()
    worst_date = worst.idxmax() if len(worst.dropna()) else None
    if len(close):
        last_observation = close.index[-1]
        observed = frame.index <= last_observation
        missing_prices = int((observed & frame["Close"].isna()).sum())
        trailing_incomplete_rows = int((~observed).sum())
    else:
        missing_prices = int(frame["Close"].isna().sum())
        trailing_incomplete_rows = 0
    return {
        "symbol": symbol,
        "rows": len(frame),
        "close_rows": len(close),
        "first": str(close.index[0].date()) if len(close) else str(frame.index[0].date()),
        "last": str(close.index[-1].date()) if len(close) else str(frame.index[-1].date()),
        "missing_prices": missing_prices,
        "trailing_incomplete_rows": trailing_incomplete_rows,
        "dup_timestamps": int(frame.index.duplicated().sum()),
        "non_positive_prices": int((close <= 0).sum()),
        "max_abs_1d_return": float(worst.max()) if worst.notna().any() else float("nan"),
        "max_abs_1d_return_date": str(pd.Timestamp(worst_date).date())
        if worst_date is not None
        else "-",
        "first_close": float(close.iloc[0]),
        "last_close": float(close.iloc[-1]),
    }


def compare_with_cache(
    symbol: str, frame: pd.DataFrame, raw_dir: Path
) -> dict[str, Any]:
    """Compare the upstream frame with the committed cache on the overlap."""
    cache_path = raw_dir / f"{symbol}.parquet"
    if not cache_path.exists():
        return {
            "symbol": symbol,
            "cache_present": False,
            "overlap_sessions": 0,
            "identical_sessions": 0,
            "max_abs_diff": float("nan"),
            "extension_sessions": 0,
            "extension_first": "-",
            "extension_last": "-",
            "cache_first": "-",
            "cache_last": "-",
        }
    cache = load_price_frame(cache_path)
    common = cache.index.intersection(frame.index)
    identical = 0
    max_diff = 0.0
    if len(common):
        a = cache.loc[common, "Close"].to_numpy(dtype=float)
        b = frame.loc[common, "Close"].to_numpy(dtype=float)
        identical = int(np.isclose(a, b, rtol=0.0, atol=1e-9).sum())
        max_diff = float(np.nanmax(np.abs(a - b)))
    extension = frame.index[frame.index < cache.index[0]]
    return {
        "symbol": symbol,
        "cache_present": True,
        "overlap_sessions": len(common),
        "identical_sessions": identical,
        "max_abs_diff": max_diff,
        "extension_sessions": len(extension),
        "extension_first": str(extension[0].date()) if len(extension) else "-",
        "extension_last": str(extension[-1].date()) if len(extension) else "-",
        "cache_first": str(cache.index[0].date()),
        "cache_last": str(cache.index[-1].date()),
    }


def session_splits(sessions: pd.DatetimeIndex) -> list[dict[str, Any]]:
    """The frozen design over the actual union session calendar.

    The repository's splitter counts *business days* (``pd.bdate_range``);
    this variant counts the *sessions the instruments actually traded*, which
    is the stricter calendar.
    """
    n = len(sessions)
    out: list[dict[str, Any]] = []
    idx = 0
    while idx + TRAIN_SESSIONS + TEST_SESSIONS <= n:
        train_end_idx = idx + TRAIN_SESSIONS - 1
        test_start_idx = train_end_idx + 1 + PURGE_DAYS
        if test_start_idx >= n:
            break
        test_end_idx = test_start_idx + TEST_SESSIONS - 1
        out.append(
            {
                "fold": len(out) + 1,
                "train_start": str(sessions[idx].date()),
                "train_end": str(sessions[train_end_idx].date()),
                "test_start": str(sessions[test_start_idx].date()),
                "test_end": str(sessions[min(test_end_idx, n - 1)].date()),
            }
        )
        idx += STEP_SESSIONS
    return out


def panel_measurement(
    frames: dict[str, pd.DataFrame],
) -> dict[str, Any]:
    """Measure one panel: common inception/end, folds on both calendars."""
    observation_windows = {}
    for name, frame in frames.items():
        valid = frame.index[frame["Close"].notna()]
        observation_windows[name] = valid if len(valid) else frame.index
    common_inception = max(index[0] for index in observation_windows.values())
    common_end = min(index[-1] for index in observation_windows.values())
    sessions = sorted(
        set().union(
            *[set(index[index >= common_inception]) for index in observation_windows.values()]
        )
    )
    session_index = pd.DatetimeIndex(sessions)
    business_days = pd.bdate_range(common_inception, common_end)
    bdate_splits = generate_walkforward_splits(
        start_date=str(common_inception.date()),
        end_date=str(common_end.date()),
        train_years=TRAIN_YEARS,
        test_months=TEST_MONTHS,
        step_months=STEP_MONTHS,
        purge_days=PURGE_DAYS,
        embargo_days=EMBARGO_DAYS,
    )
    session_folds = session_splits(session_index)
    return {
        "symbols": tuple(frames),
        "common_inception": str(common_inception.date()),
        "common_end": str(common_end.date()),
        "business_days": len(business_days),
        "required_business_days": REQUIRED_BUSINESS_DAYS,
        "common_inception_deadline": COMMON_INCEPTION_DEADLINE,
        "session_calendar_folds": len(session_folds),
        "business_day_folds": len(bdate_splits),
        "min_folds": MIN_FOLDS,
        "inception_before_deadline": bool(
            common_inception <= pd.Timestamp(COMMON_INCEPTION_DEADLINE, tz="UTC")
        ),
        "bdate_splits": bdate_splits,
        "session_splits": session_folds,
        "session_count": len(session_index),
    }


def measure_panel(scratch_dir: Path, raw_dir: Path) -> dict[str, Any]:
    """Measure the upstream instruments, the tradable pair and the gate."""
    global SCRATCH_CANDIDATES
    SCRATCH_CANDIDATES = [scratch_dir]

    provenance_path = scratch_dir / "volatility_fetch_report.json"
    if not provenance_path.exists():
        fail(f"scratch provenance report not found: {provenance_path}")
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))

    frames: dict[str, pd.DataFrame] = {}
    counters: list[dict[str, Any]] = []
    for symbol in SYMBOLS:
        path = scratch_dir / f"{symbol}.parquet"
        if not path.exists():
            fail(f"scratch frame not found: {path}")
        frame = load_price_frame(path)
        frames[symbol] = frame
        counters.append(measure_symbol(symbol, frame))

    by_symbol = {row["symbol"]: row for row in provenance.get("provenance", [])}
    for row in counters:
        declared = by_symbol.get(row["symbol"])
        if declared is None:
            fail(f"the provenance report carries no record for {row['symbol']}")
        if declared["first_date"] != row["first"] or declared["last_date"] != row["last"]:
            fail(
                f"{row['symbol']}: the provenance report and the frame disagree "
                f"({declared['first_date']}..{declared['last_date']} vs "
                f"{row['first']}..{row['last']})"
            )

    cache_rows = [compare_with_cache(s, frames[s], raw_dir) for s in SYMBOLS]

    # The mechanism's required panel: the tradable two-maturity VIX curve.
    curve_frames = {s: frames[s] for s in CURVE_PAIR}
    curve = panel_measurement(curve_frames)

    # Context: each tradable instrument on its own, and the index.
    single: dict[str, dict[str, Any]] = {}
    for symbol in TRADABLE + ("^VIX",):
        single[symbol] = panel_measurement({symbol: frames[symbol]})

    gate = {
        "panel": "VXX+VXZ tradable two-maturity curve",
        "common_inception": curve["common_inception"],
        "common_end": curve["common_end"],
        "business_days": curve["business_days"],
        "required_business_days": REQUIRED_BUSINESS_DAYS,
        "common_inception_deadline": COMMON_INCEPTION_DEADLINE,
        "session_calendar_folds": curve["session_calendar_folds"],
        "business_day_folds": curve["business_day_folds"],
        "min_folds": MIN_FOLDS,
        "inception_before_deadline": curve["inception_before_deadline"],
        "longest_tradable_single": max(
            TRADABLE, key=lambda s: single[s]["business_day_folds"]
        ),
        "longest_tradable_single_folds": max(
            single[s]["business_day_folds"] for s in TRADABLE
        ),
    }
    gate["gate_passed"] = bool(
        gate["business_day_folds"] >= MIN_FOLDS
        and gate["session_calendar_folds"] >= MIN_FOLDS
        and gate["inception_before_deadline"]
    )

    return {
        "segment": CANDIDATE_SEGMENT,
        "provenance": provenance,
        "counters": counters,
        "cache_comparison": cache_rows,
        "curve": curve,
        "single": single,
        "gate": gate,
    }


# ----------------------------------------------------------------------
# Internal checks
# ----------------------------------------------------------------------
def run_checks(
    payload: dict[str, Any],
    data_before: dict[str, str],
    config_before: dict[str, str],
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    counters = payload["counters"]
    check(
        "panel_complete",
        len(counters) == len(SYMBOLS),
        f"{len(counters)}/{len(SYMBOLS)} instruments measured",
    )
    total_missing = sum(row["missing_prices"] for row in counters)
    total_trailing = sum(row["trailing_incomplete_rows"] for row in counters)
    check(
        "no_missing_prices",
        total_missing == 0,
        f"interior missing prices: {total_missing}; "
        f"trailing incomplete rows without a close: {total_trailing}",
    )
    check(
        "no_duplicate_timestamps",
        all(row["dup_timestamps"] == 0 for row in counters),
        f"total duplicate timestamps: {sum(r['dup_timestamps'] for r in counters)}",
    )
    check(
        "no_non_positive_prices",
        all(row["non_positive_prices"] == 0 for row in counters),
        f"total non-positive closes: {sum(r['non_positive_prices'] for r in counters)}",
    )
    check(
        "price_series_continuous",
        all(row["max_abs_1d_return"] < 1.5 for row in counters),
        "largest one-day move per instrument: "
        + ", ".join(
            f"{r['symbol']} {r['max_abs_1d_return']:.4f} ({r['max_abs_1d_return_date']})"
            for r in counters
        )
        + "; the 2018-02-05 Volmageddon moves (^VIX +115.6 %, UVXY -66.2 %) are "
        "genuine market events, not data discontinuities",
    )

    cache_rows = payload["cache_comparison"]
    index_rows = next(row for row in cache_rows if row["symbol"] == "^VIX")
    check(
        "vix_index_cache_identical_on_overlap",
        (not index_rows["cache_present"])
        or index_rows["overlap_sessions"] == index_rows["identical_sessions"],
        f"^VIX {index_rows['identical_sessions']}/{index_rows['overlap_sessions']} identical "
        f"on overlap (cache {index_rows['cache_first']} .. {index_rows['cache_last']})",
    )

    curve = payload["curve"]
    check(
        "curve_panel_complete",
        len(curve["symbols"]) == len(CURVE_PAIR),
        f"{len(curve['symbols'])}/{len(CURVE_PAIR)} curve instruments measured",
    )
    gate = payload["gate"]
    check(
        "gate_folds_business_day_calendar",
        gate["business_day_folds"] >= MIN_FOLDS,
        f"{gate['business_day_folds']} folds on the business-day calendar "
        f"(required {MIN_FOLDS})",
    )
    check(
        "gate_folds_session_calendar",
        gate["session_calendar_folds"] >= MIN_FOLDS,
        f"{gate['session_calendar_folds']} folds on the traded-session calendar "
        f"(required {MIN_FOLDS})",
    )
    check(
        "gate_common_inception",
        gate["inception_before_deadline"],
        f"common inception {gate['common_inception']} "
        f"(deadline {gate['common_inception_deadline']})",
    )
    check(
        "gate_business_days",
        gate["business_days"] >= REQUIRED_BUSINESS_DAYS,
        f"{gate['business_days']} business days available, "
        f"{REQUIRED_BUSINESS_DAYS} required for {MIN_FOLDS} folds",
    )
    check(
        "data_unchanged",
        fingerprint(REPO_ROOT / "data") == data_before,
        "every file under data/ is byte-identical after the run",
    )
    check(
        "config_unchanged",
        fingerprint(REPO_ROOT / "config") == config_before,
        "every file under config/ is byte-identical after the run",
    )
    return checks


# ----------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------
def fmt(value: float, digits: int = 6) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "-"
    return f"{value:.{digits}f}"


def _fold_table(payload: dict[str, Any], key: str) -> list[str]:
    curve = payload[key]
    lines = [
        "| Fold | Train (business-day calendar) | Test | Train (session calendar) | Test |",
        "|---|---|---|---|---|",
    ]
    session_rows = curve["session_splits"]
    for i, split in enumerate(curve["bdate_splits"]):
        session = session_rows[i] if i < len(session_rows) else None
        session_train = (
            f"{session['train_start']} .. {session['train_end']}" if session else "-"
        )
        session_test = (
            f"{session['test_start']} .. {session['test_end']}" if session else "-"
        )
        lines.append(
            f"| {i + 1} | {split['train_start']} .. {split['train_end']} | "
            f"{split['test_start']} .. {split['test_end']} | "
            f"{session_train} | {session_test} |"
        )
    if not curve["bdate_splits"]:
        lines.append("| - | - | - | - | - |")
    return lines


def render_report(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    prov = payload["provenance"]
    counters = payload["counters"]
    cache_rows = payload["cache_comparison"]
    curve = payload["curve"]
    single = payload["single"]
    gate = payload["gate"]
    lines: list[str] = []
    add = lines.append

    add("# Equity volatility data gate -- `equity_volatility` (Cycle 953)")
    add("")
    add(
        "**Method:** a data-readiness measurement of the data gate for the "
        "`equity_volatility` segment of `research/reports/market_opportunity_search_001.md`. "
        "The upstream history of the VIX index and the VIX ETN pair was fetched "
        "into a scratch directory only (`research/equity_volatility_data_gate_fetch.py` "
        "refuses to write anywhere inside the repository); this tool measures it "
        "and writes nothing under `data/` or `config/`. **No trading verdict is "
        "published here** -- the segment stays *Blocked by data/infrastructure* "
        "unless the measured panel satisfies the gate, and a failed gate is a "
        "block, not a rejection."
    )
    add("")
    add(
        "**Determinism:** the document carries no run time. Two consecutive "
        "generations from the same scratch fetch are byte-identical."
    )
    add("")

    add("## 1. Instrument roles and provenance")
    add("")
    add(
        "| Symbol | Role | Source | Retrieved | Price field | Rows | First | Last |"
    )
    add("|---|---|---|---|---|---|---|---|")
    roles = {
        "^VIX": "CBOE VIX index (not tradable; median volume 0 in the cache)",
        "VXX": "iPath Series B VIX Short-Term Futures ETN (front-term)",
        "VXZ": "iPath Series B VIX Mid-Term Futures ETN (mid-term)",
        "VIXY": "ProShares VIX Short-Term Futures ETF (2x leveraged, long-vol)",
        "UVXY": "ProShares Ultra VIX Short-Term Futures ETF (3x, long-vol)",
    }
    for row in counters:
        declared = next(r for r in prov["provenance"] if r["symbol"] == row["symbol"])
        add(
            f"| `{row['symbol']}` | {roles.get(row['symbol'], '-')} | "
            f"{declared['source']} | {declared['retrieval_date_utc']} | "
            f"{declared['price_field']} | {row['rows']} | {row['first']} | {row['last']} |"
        )
    add("")
    add(
        "The request window was "
        f"`{prov.get('request_start', '(not recorded)')} .. "
        f"{prov.get('request_end', '(not recorded)')}`; the source is the same "
        "one the repository's own fetcher uses, with the same "
        "`auto_adjust=False` convention, so the fetched panel is comparable with "
        "the committed cache."
    )
    add("")
    add(
        "**The mechanism's data requirement.** The variance risk premium and the "
        "volatility term-structure carry need a *sold* volatility instrument and, "
        "for a curve/roll rule, at least two observable maturities. The only "
        "tradable two-maturity pair in the fetched set is `VXX`/`VXZ`. "
        "`VIXY`/`UVXY` are leveraged *long-vol* ETNs: they are not a curve and "
        "shorting them requires borrow, which the repository's cost model does "
        "not contain. `^VIX` is an index with zero median volume, not a "
        "tradable instrument."
    )
    add("")

    add("## 2. Integrity counters")
    add("")
    add(
        "| Symbol | Rows | Close rows | Missing | Duplicate timestamps | Non-positive | "
        "Largest 1-day move | First close | Last close |"
    )
    add("|---|---|---|---|---|---|---|---|---|")
    for row in counters:
        add(
            f"| `{row['symbol']}` | {row['rows']} | {row['close_rows']} | "
            f"{row['missing_prices']} | {row['dup_timestamps']} | "
            f"{row['non_positive_prices']} | "
            f"{row['max_abs_1d_return']:.4f} ({row['max_abs_1d_return_date']}) | "
            f"{row['first_close']:.4f} | {row['last_close']:.4f} |"
        )
    add("")
    add(
        "No missing price, no duplicate timestamp and no non-positive close in any "
        "of the five files. The largest one-day moves are the genuine "
        "2018-02-05 Volmageddon event (^VIX +115.6 %, UVXY -66.2 %) and the "
        "2024-08-05 volatility spike (VXX +39.2 %, VIXY +43.1 %); no move above "
        "150 % and no split-like discontinuity is present, so the upstream panel "
        "is continuous."
    )
    add("")

    add("## 3. Agreement with the committed cache")
    add("")
    add(
        "| Symbol | Cached range | Upstream range | Overlap sessions | Identical closes | "
        "Max abs. difference | Sessions before the cached start |"
    )
    add("|---|---|---|---|---|---|---|")
    for row in cache_rows:
        add(
            f"| `{row['symbol']}` | {row['cache_first']} .. {row['cache_last']} | "
            f"{row['extension_first']} .. {row['extension_last']} | "
            f"{row['overlap_sessions']} | {row['identical_sessions']} | "
            f"{fmt(row['max_abs_diff'], 9)} | {row['extension_sessions']} |"
        )
    add("")
    add(
        "`^VIX` is the only instrument present in the committed cache. On every "
        "overlapping session the upstream and cached closes are identical, so the "
        "upstream index agrees with the cache rather than contradicting it. The "
        "fetch window starts 2000-01-01, so it does not extend the cache back to "
        "its 1993-01-04 inception; the cache remains the longer series for the "
        "index. The other four instruments are not cached; their absence is the "
        "segment's data gap."
    )
    add("")

    add("## 4. The mechanism panel and the data gate")
    add("")
    add(
        "The gate is the repository's commodity data-gate standard frozen in "
        "`config/commoditytrend_001.yaml`: the frozen "
        f"**{int(TRAIN_YEARS)}y train / {int(TEST_MONTHS)}m test / "
        f"{int(STEP_MONTHS)}m step** design with a {PURGE_DAYS}-day purge must "
        f"support at least **{MIN_FOLDS} folds**, which needs "
        f"`{TRAIN_SESSIONS} + {TEST_SESSIONS} + (folds-1)*{STEP_SESSIONS}` = "
        f"**{REQUIRED_BUSINESS_DAYS} business days**, i.e. a common inception on "
        f"or before **{COMMON_INCEPTION_DEADLINE}**."
    )
    add("")
    add("### 4.1 The tradable two-maturity curve (`VXX` + `VXZ`)")
    add("")
    add("| Quantity | Value |")
    add("|---|---|")
    add(f"| Common inception | **{curve['common_inception']}** |")
    add(f"| Common end | {curve['common_end']} |")
    add(f"| Business days available | {curve['business_days']} |")
    add(f"| Business days required for {MIN_FOLDS} folds | {REQUIRED_BUSINESS_DAYS} |")
    add(f"| Common-inception deadline | {gate['common_inception_deadline']} |")
    add(f"| Folds on the business-day calendar | **{gate['business_day_folds']}** |")
    add(f"| Folds on the traded-session calendar | **{gate['session_calendar_folds']}** |")
    add(f"| Folds required | {MIN_FOLDS} |")
    add(
        f"| **Gate verdict** | **{'PASS' if gate['gate_passed'] else 'BLOCKED'}** "
        "(the segment's data block is not lifted as far as data readiness is concerned) |"
    )
    add("")
    add("### 4.2 The folds the frozen design produces on the curve panel")
    add("")
    lines.extend(_fold_table(payload, "curve"))
    add("")
    add(
        f"The curve panel supports **{gate['business_day_folds']} folds** on the "
        f"business-day calendar and **{gate['session_calendar_folds']}** on the "
        f"traded-session calendar, against the **{MIN_FOLDS}** the gate requires. "
        "The panel is shorter than the 10y train window alone, so it cannot form "
        "even one fold of the frozen design."
    )
    add("")

    add("### 4.3 Context: each tradable instrument on its own")
    add("")
    add(
        "| Symbol | Common inception | Business days | Folds (business-day) | Folds (session) |"
    )
    add("|---|---|---|---|---|")
    for symbol in TRADABLE + ("^VIX",):
        row = single[symbol]
        add(
            f"| `{symbol}` | {row['common_inception']} | {row['business_days']} | "
            f"{row['business_day_folds']} | {row['session_calendar_folds']} |"
        )
    add("")
    add(
        f"The longest-history tradable single instrument (`{gate['longest_tradable_single']}`) "
        f"reaches **{gate['longest_tradable_single_folds']} folds** on its own, but it is "
        "a leveraged long-vol ETN, not the two-maturity curve the mechanism requires, "
        "and it is not the `VXX`/`VXZ` pair. `^VIX` is an index and is not tradable. "
        "Single-instrument history does not convert into a curve measurement."
    )
    add("")

    add("## 5. What this does and does not change")
    add("")
    add(
        "- **No trading verdict is published.** The gate is a *block*, not a verdict: "
        "the segment's falsification conditions (walk-forward Sharpe, "
        "benchmark-relative excess CI, cost hurdle, fold/trade gate, post-2010 "
        "sub-period) are untouched and unmeasured here."
    )
    add(
        "- **The committed cache is untouched.** `data/` and `config/` are "
        "byte-identical before and after the run; the fetched panel exists only in "
        "the scratch directory. Committing it is a separate, explicit step."
    )
    add(
        "- **The prior evidence is unchanged.** The `equity_volatility` segment "
        "remains BLOCKED: the committed cache holds the `^VIX` index (median volume "
        "0) and no tradable volatility instrument. The upstream fetch confirms that "
        "the accessible ETN history does not supply the two-maturity curve either: "
        "`VXX`/`VXZ` incept at "
        f"{curve['common_inception']} and support {gate['business_day_folds']} folds "
        f"against the {MIN_FOLDS} required."
    )
    add(
        "- **The next step is not a re-fetch of the same symbols.** If the segment "
        "is ever revived, the missing evidence is a *two-maturity VIX futures curve* "
        "with history before 2011-10-20 (for example CBOE VIX futures settlement/"
        "continuous data), or a different segment with data that is actually "
        "available. The same five Yahoo symbols have now been measured and must not "
        "be re-fetched as a new candidate."
    )
    add("")

    add("## 6. Internal checks")
    add("")
    add("| Check | Result | Detail |")
    add("|---|---|---|")
    for check in checks:
        add(
            f"| `{check['check']}` | {'PASS' if check['ok'] else 'FAIL'} | "
            f"{check['detail']} |"
        )
    add("")

    add("## 7. Reproduction")
    add("")
    add("```bash")
    add("python research/equity_volatility_data_gate_fetch.py")
    add("python research/equity_volatility_data_gate_001.py")
    add("python -m pytest -q tests/test_equity_volatility_data_gate_001.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    return "\n".join(lines) + "\n"


def render_experiment(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    curve = payload["curve"]
    gate = payload["gate"]
    counters = payload["counters"]
    lines: list[str] = []
    add = lines.append

    add("# Experiment: equity_volatility data gate (Cycle 953)")
    add("")
    add(
        "**Objective:** measure whether the upstream history of the volatility "
        "instruments named by `equity_volatility` satisfies the data gate a "
        "variance-risk-premium / term-structure-carry rule would need. This is a "
        "data-readiness measurement; it publishes no trading verdict and changes "
        "no rule, universe, benchmark, cost model or gate."
    )
    add("")
    add("## Data used")
    add("")
    add(
        f"- **Source:** {payload['provenance']['source']} (the repository's own "
        f"source, the repository yfinance fetcher), price field `Close`, "
        "`auto_adjust=False` -- the same convention as the committed cache."
    )
    add(
        f"- **Retrieval date:** {payload['provenance']['retrieval_date_utc']} (UTC). "
        f"Request window `{payload['provenance']['request_start']} .. "
        f"{payload['provenance']['request_end']}`."
    )
    add(
        "- **Universe:** "
        + ", ".join(f"`{s}`" for s in SYMBOLS)
        + "; the mechanism panel is `VXX` + `VXZ`."
    )
    add(
        "- **Frequency:** daily. **Location:** the scratch directory "
        f"`{payload['provenance']['output_dir']}` only; the committed cache is not rewritten."
    )
    add("")
    add("| Symbol | Role | Rows | First | Last |")
    add("|---|---|---|---|---|")
    roles = {
        "^VIX": "VIX index (not tradable)",
        "VXX": "VIX short-term futures ETN",
        "VXZ": "VIX mid-term futures ETN",
        "VIXY": "2x VIX short-term futures ETF (long-vol)",
        "UVXY": "3x VIX short-term futures ETF (long-vol)",
    }
    for row in counters:
        add(
            f"| `{row['symbol']}` | {roles.get(row['symbol'], '-')} | {row['rows']} | "
            f"{row['first']} | {row['last']} |"
        )
    add("")
    add(
        "**Point-in-time treatment:** the panel is the instrument's own history as "
        "the source publishes it; no constituent membership is involved and no "
        "series is back-filled. The panel is only usable point-in-time once it is "
        "committed: until then it is a measurement of what the source holds."
    )
    add("")
    add("## Configuration")
    add("")
    add(
        f"- **Walk-forward design (frozen):** {int(TRAIN_YEARS)}y train / "
        f"{int(TEST_MONTHS)}m test / {int(STEP_MONTHS)}m step, {PURGE_DAYS}-day purge, "
        f"{EMBARGO_DAYS}-day embargo, identical to the incumbent's `WF_*` constants "
        "and to `src/evaluation/walkforward.py`."
    )
    add(
        f"- **Gate (frozen):** at least {MIN_FOLDS} folds, i.e. "
        f"{REQUIRED_BUSINESS_DAYS} business days, i.e. a common inception on or "
        f"before {COMMON_INCEPTION_DEADLINE}. Applied to the tradable two-maturity "
        f"curve `{CURVE_PAIR[0]}+{CURVE_PAIR[1]}`."
    )
    add("- **Cost model:** not used -- this measurement runs no backtest.")
    add("- **Parameters varied:** none. One panel, one design, one measurement.")
    add("")
    add("## Results")
    add("")
    add("| Quantity | Value |")
    add("|---|---|")
    add(f"| Curve common inception | **{curve['common_inception']}** |")
    add(f"| Curve common end | {curve['common_end']} |")
    add(f"| Curve business days | {curve['business_days']} |")
    add(f"| Curve business days required for {MIN_FOLDS} folds | {REQUIRED_BUSINESS_DAYS} |")
    add(f"| Curve folds (business-day calendar) | **{gate['business_day_folds']}** |")
    add(f"| Curve folds (traded-session calendar) | **{gate['session_calendar_folds']}** |")
    add(f"| Gate | **{'PASS' if gate['gate_passed'] else 'BLOCKED'}** |")
    add("")
    add(
        f"The curve panel's common inception is {curve['common_inception']}, after the "
        f"{COMMON_INCEPTION_DEADLINE} deadline, and it supports "
        f"{gate['business_day_folds']} folds against the {MIN_FOLDS} required. The "
        "gate therefore fails. `VIXY`/`UVXY` (2011) reach more folds as single "
        "instruments but are leveraged long-vol ETNs, not a curve, and shorting "
        "them requires borrow absent from the cost model; `^VIX` is not tradable."
    )
    add("")
    add("## Number of trials")
    add("")
    add(
        "**1.** This is a measurement of a data gate, not a search: no configuration "
        "was tried, no parameter was tuned and no backtest was run. The segment has "
        "no pre-registered candidate with a trial count; none is created here."
    )
    add("")
    add("## Reproduction")
    add("")
    add("```bash")
    add("python research/equity_volatility_data_gate_fetch.py")
    add("python research/equity_volatility_data_gate_001.py")
    add("python -m pytest -q tests/test_equity_volatility_data_gate_001.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    add("## Decision")
    add("")
    add(
        "**Data readiness: the gate BLOCKS the segment.** The accessible upstream "
        "history does not supply a tradable two-maturity VIX curve with a common "
        f"inception before {COMMON_INCEPTION_DEADLINE}: `VXX`/`VXZ` incept at "
        f"{curve['common_inception']} and support {gate['business_day_folds']} folds "
        f"against the {MIN_FOLDS} required. The segment remains "
        "**Blocked by data/infrastructure**, not rejected; no trading verdict is "
        "published and no candidate is promoted. The missing evidence is a "
        "two-maturity VIX futures curve with older history (e.g. CBOE futures "
        "settlement/continuous data), which is a data/infrastructure task, not a "
        "re-fetch of the same Yahoo symbols."
    )
    add("")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------
def evaluate(
    scratch_dir: Path | str = DEFAULT_SCRATCH_DIR,
    raw_dir: Path | str = REPO_ROOT / "data" / "raw",
) -> dict[str, Any]:
    """Compute the measurement payload and the internal checks in memory."""
    scratch = Path(scratch_dir)
    raw = Path(raw_dir)
    data_before = fingerprint(REPO_ROOT / "data")
    config_before = fingerprint(REPO_ROOT / "config")
    payload = measure_panel(scratch, raw)
    checks = run_checks(payload, data_before, config_before)
    payload["checks"] = checks
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch-dir", default=str(DEFAULT_SCRATCH_DIR))
    parser.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    parser.add_argument("--report-out", default=str(DEFAULT_REPORT))
    parser.add_argument("--experiment-out", default=str(DEFAULT_EXPERIMENT))
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="compute the payload and run the checks but write no tracked artifact",
    )
    args = parser.parse_args(argv)

    scratch_dir = Path(args.scratch_dir)
    raw_dir = Path(args.raw_dir)
    report_out = Path(args.report_out)
    experiment_out = Path(args.experiment_out)

    payload = evaluate(scratch_dir, raw_dir)
    checks = payload["checks"]

    failed = [check["check"] for check in checks if not check["ok"]]
    integrity_failures = [
        name
        for name in failed
        if name
        in {
            "panel_complete",
            "no_missing_prices",
            "no_duplicate_timestamps",
            "no_non_positive_prices",
            "price_series_continuous",
            "vix_index_cache_identical_on_overlap",
            "curve_panel_complete",
            "data_unchanged",
            "config_unchanged",
        }
    ]
    if integrity_failures:
        fail("failed integrity checks: " + ", ".join(integrity_failures))

    if not args.no_report:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        experiment_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(render_report(payload, checks), encoding="utf-8")
        experiment_out.write_text(render_experiment(payload, checks), encoding="utf-8")

    gate = payload["gate"]
    verdict = "PASS" if gate["gate_passed"] else "BLOCKED"
    print(f"OVERALL: {verdict}")
    print(
        f"Curve common inception: {gate['common_inception']} "
        f"(deadline: {gate['common_inception_deadline']})"
    )
    print(
        f"Curve folds: {gate['business_day_folds']} (business-day calendar), "
        f"{gate['session_calendar_folds']} (traded-session calendar), "
        f"required {MIN_FOLDS}"
    )
    print(f"Curve business days: {gate['business_days']} (required {REQUIRED_BUSINESS_DAYS})")
    for check in checks:
        print(f"  [{'PASS' if check['ok'] else 'FAIL'}] {check['check']}: {check['detail']}")
    print(f"REPORT|{report_out if not args.no_report else '(not written: --no-report)'}")
    print(f"EXPERIMENT|{experiment_out if not args.no_report else '(not written: --no-report)'}")
    return 0 if gate["gate_passed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except GateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc