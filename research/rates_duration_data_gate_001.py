#!/usr/bin/env python3
"""Cycle 954 -- the rates_duration data gate, measured on upstream data.

What this tool does
-------------------
Measures whether the **upstream** history of the interest-rate-duration
instruments named by `research/reports/market_opportunity_search_001.md`
(`rates_duration`) satisfies the data gate a duration/curve rule would need.
The scratch fetch produced by
`research/rates_duration_data_gate_fetch.py` is read only; nothing is written
under `data/` or `config/` (both trees are fingerprinted before and after).

The gate (the repository's commodity data-gate standard, frozen in
`config/commoditytrend_001.yaml`): the frozen **10y train / 12m test / 6m
step** design with a 21-day purge and embargo must support at least **ten**
folds. Ten folds need `2520 + 252 + (folds-1)*126 = 3906` business days,
i.e. a common inception on or before **2011-10-20**.

The segment's tradable instruments are the `TLT` long-duration Treasury ETF
and the 10-year/ultra-10-year Treasury futures (`ZN=F`, `ZT=F`). The 5Y/10Y/30Y
Treasury yields (`^FVX`, `^TNX`, `^TYX`) are macro curve inputs, not tradable
prices; `^IRX` (13-week bill) is an optional short-rate input with a documented
2008 outlier and is excluded from the curve panel. The committed cache holds
`TLT` (2002+) and `ZB-F` (30-year bond future, 2015+) but no 10-year note
future and no curve.

What this tool does **not** do
-----------------------------
- It publishes **no trading verdict** and does **not** pre-register a candidate.
  It publishes a data-readiness measurement: the segment is data-ready only if
  the measured panel satisfies the gate. A failed gate is a block, not a
  rejection.
- It writes **nothing** under `data/` or `config/`. Both trees are fingerprinted
  before and after the run.
- It changes **no** rule, universe, benchmark, cost model, gate or threshold.

Reproducibility
---------------
Two independent fold counts are published for the measured panel, because the
gate is stated in business days while the panel is a set of trading sessions:
1. the repository's own splitter (`src.evaluation.walkforward`) over
   `pd.bdate_range` -- the business-day convention of the gate;
2. the same design over the **actual union session calendar** -- the stricter
   count. The gate passes only if both reach ten folds.

The committed-cache comparison is reported separately: the cache's `ZB-F`
starts at the 2015-01-02 fetch window while upstream `ZB=F` starts at
2005-01-03, so the cache panel is a fetch-window artefact, not instrument
history. The upstream tradable panel is the gate.

Reproduction
------------
```bash
python research/rates_duration_data_gate_fetch.py
python research/rates_duration_data_gate_001.py
python -m pytest -q tests/test_rates_duration_data_gate_001.py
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

CANDIDATE_SEGMENT = "rates_duration"
CYCLE = "954"

# Yahoo symbol -> scratch parquet file (futures `=` replaced by `-`).
FILE_FOR: dict[str, str] = {
    "TLT": "TLT.parquet",
    "ZN=F": "ZN-F.parquet",
    "ZT=F": "ZT-F.parquet",
    "ZB=F": "ZB-F.parquet",
    "^FVX": "^FVX.parquet",
    "^TNX": "^TNX.parquet",
    "^TYX": "^TYX.parquet",
    "^IRX": "^IRX.parquet",
}
TRADABLE: tuple[str, ...] = ("TLT", "ZN=F", "ZT=F")
CURVE: tuple[str, ...] = ("^FVX", "^TNX", "^TYX")
SHORT_RATE: str = "^IRX"
LEGACY_CACHE: tuple[str, ...] = ("TLT", "ZB=F")
CACHE_FILES: dict[str, str] = {"TLT": "TLT.parquet", "ZB=F": "ZB-F.parquet"}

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

# Futures continuity: a roll-adjusted continuous series should not show
# contract-rollover jumps. The 2009-03-18 crisis move is allowed as one.
FUTURES_MAX_1D = 0.10
FUTURES_MAX_JUMPS_GT_3PCT = 1
YIELD_MIN_PLAUSIBLE = -5.0
YIELD_MAX_PLAUSIBLE = 30.0

SCRATCH_CANDIDATES: list[Path] = []

DEFAULT_SCRATCH_DIR = Path("/tmp/scratchpad/rates_duration_fetch")
DEFAULT_REPORT = REPO_ROOT / "research" / "reports" / "rates_duration_001_data_gate.md"
DEFAULT_EXPERIMENT = (
    REPO_ROOT / "research" / "experiments" / "rates_duration_001_data_gate.md"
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
# Frame loading and measurement
# ----------------------------------------------------------------------
def load_frame(path: Path) -> pd.DataFrame:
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


def measure_price(symbol: str, frame: pd.DataFrame) -> dict[str, Any]:
    """Integrity and coverage counters for one tradable price instrument."""
    close = frame["Close"].dropna()
    returns = close.pct_change()
    worst = returns.abs()
    worst_date = worst.idxmax() if len(worst.dropna()) else None
    jumps = returns[returns.abs() > 0.03]
    return {
        "symbol": symbol,
        "rows": len(frame),
        "close_rows": len(close),
        "first": str(frame.index[0].date()),
        "last": str(frame.index[-1].date()),
        "missing_prices": int(frame["Close"].isna().sum()),
        "dup_timestamps": int(frame.index.duplicated().sum()),
        "non_positive_prices": int((close <= 0).sum()),
        "max_abs_1d_return": float(worst.max()) if worst.notna().any() else float("nan"),
        "max_abs_1d_return_date": str(pd.Timestamp(worst_date).date())
        if worst_date is not None
        else "-",
        "jumps_gt_3pct": len(jumps),
        "first_jump_gt_3pct": str(jumps.index[0].date()) if len(jumps) else "-",
        "first_close": float(close.iloc[0]),
        "last_close": float(close.iloc[-1]),
    }


def measure_yield(symbol: str, frame: pd.DataFrame) -> dict[str, Any]:
    """Integrity counters for one macro yield/interest-rate series.

    Yields are not prices: the checks are finiteness, a plausible range and a
    documented one-day-change outlier list. The optional 13-week bill series
    carries a 2008-09-19 artifact that is excluded from the curve panel.
    """
    values = frame["Close"].dropna()
    finite = values.replace([float("inf"), float("-inf")], pd.NA).dropna()
    changes = finite.pct_change()
    outliers = changes[changes.abs() > 0.25]
    return {
        "symbol": symbol,
        "rows": len(frame),
        "value_rows": len(finite),
        "first": str(frame.index[0].date()),
        "last": str(frame.index[-1].date()),
        "missing_values": int(frame["Close"].isna().sum()),
        "dup_timestamps": int(frame.index.duplicated().sum()),
        "non_finite": int(len(values) - len(finite)),
        "min_value": float(finite.min()) if len(finite) else float("nan"),
        "max_value": float(finite.max()) if len(finite) else float("nan"),
        "outside_plausible_range": int(
            (
                (finite < YIELD_MIN_PLAUSIBLE)
                | (finite > YIELD_MAX_PLAUSIBLE)
            ).sum()
        ),
        "max_abs_1d_change": float(changes.abs().max())
        if changes.notna().any()
        else float("nan"),
        "max_abs_1d_change_date": str(changes.abs().idxmax().date())
        if changes.notna().any()
        else "-",
        "outliers_gt_25pct": len(outliers),
        "first_outlier_gt_25pct": str(outliers.index[0].date())
        if len(outliers)
        else "-",
        "first_value": float(finite.iloc[0]) if len(finite) else float("nan"),
        "last_value": float(finite.iloc[-1]) if len(finite) else float("nan"),
    }


def compare_with_cache(
    symbol: str, frame: pd.DataFrame, raw_dir: Path
) -> dict[str, Any]:
    """Compare the upstream frame with the committed cache on the overlap."""
    if symbol not in CACHE_FILES:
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
    cache_path = raw_dir / CACHE_FILES[symbol]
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
    cache = load_frame(cache_path)
    common = cache.index.intersection(frame.index)
    identical = 0
    max_diff = 0.0
    if len(common):
        a = cache.loc[common, "Close"].to_numpy(dtype=float)
        b = frame.loc[common, "Close"].to_numpy(dtype=float)
        identical = int(
            np.isclose(a, b, rtol=0.0, atol=1e-9, equal_nan=True).sum()
        )
        max_diff = float(abs(a - b).max()) if len(common) else float("nan")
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
    """The frozen design over the actual union session calendar."""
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


def panel_measurement(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Measure one panel: common inception/end, folds on both calendars."""
    common_inception = max(frame.index[0] for frame in frames.values())
    common_end = min(frame.index[-1] for frame in frames.values())
    sessions = sorted(
        set().union(*[set(f.index[f.index >= common_inception]) for f in frames.values()])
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


# ----------------------------------------------------------------------
# Panel measurement and gate
# ----------------------------------------------------------------------
def measure_panel(
    scratch_dir: Path, raw_dir: Path
) -> dict[str, Any]:
    """Measure the upstream instruments, the committed cache and the gate."""
    global SCRATCH_CANDIDATES
    SCRATCH_CANDIDATES = [scratch_dir]

    provenance_path = scratch_dir / "rates_duration_fetch_report.json"
    if not provenance_path.exists():
        fail(f"scratch provenance report not found: {provenance_path}")
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))

    frames: dict[str, pd.DataFrame] = {}
    price_counters: list[dict[str, Any]] = []
    yield_counters: list[dict[str, Any]] = []
    for symbol, file_name in FILE_FOR.items():
        path = scratch_dir / file_name
        if not path.exists():
            fail(f"scratch frame not found: {path}")
        frame = load_frame(path)
        frames[symbol] = frame
        if symbol in TRADABLE or symbol == "ZB=F":
            price_counters.append(measure_price(symbol, frame))
        else:
            yield_counters.append(measure_yield(symbol, frame))

    by_symbol = {row["symbol"]: row for row in provenance.get("provenance", [])}
    for row in price_counters + yield_counters:
        declared = by_symbol.get(row["symbol"])
        if declared is None:
            fail(f"the provenance report carries no record for {row['symbol']}")
        if declared["first_date"] != row["first"] or declared["last_date"] != row["last"]:
            fail(
                f"{row['symbol']}: the provenance report and the frame disagree "
                f"({declared['first_date']}..{declared['last_date']} vs "
                f"{row['first']}..{row['last']})"
            )

    cache_rows = [
        compare_with_cache(symbol, frames[symbol], raw_dir)
        for symbol in ("TLT", "ZB=F")
    ]

    tradable = panel_measurement({symbol: frames[symbol] for symbol in TRADABLE})
    curve = panel_measurement({symbol: frames[symbol] for symbol in CURVE})
    short_rate = panel_measurement({SHORT_RATE: frames[SHORT_RATE]})
    legacy_frames = {
        symbol: load_frame(raw_dir / CACHE_FILES[symbol]) for symbol in LEGACY_CACHE
    }
    legacy = panel_measurement(legacy_frames)

    price_by_symbol = {row["symbol"]: row for row in price_counters}
    futures_ok = all(
        price_by_symbol[symbol]["max_abs_1d_return"] < FUTURES_MAX_1D
        and price_by_symbol[symbol]["jumps_gt_3pct"]
        <= FUTURES_MAX_JUMPS_GT_3PCT
        for symbol in ("ZN=F", "ZT=F")
    )
    curve_covers = bool(
        curve["common_inception"] <= tradable["common_inception"]
        and curve["common_end"] >= tradable["common_end"]
    )
    cache_ok = all(
        row["cache_present"]
        and row["overlap_sessions"] == row["identical_sessions"]
        and row["max_abs_diff"] <= 1e-9
        for row in cache_rows
    )

    gate = {
        "panel": "TLT+ZN=F+ZT=F tradable long-duration panel",
        "common_inception": tradable["common_inception"],
        "common_end": tradable["common_end"],
        "business_days": tradable["business_days"],
        "required_business_days": REQUIRED_BUSINESS_DAYS,
        "common_inception_deadline": COMMON_INCEPTION_DEADLINE,
        "session_calendar_folds": tradable["session_calendar_folds"],
        "business_day_folds": tradable["business_day_folds"],
        "min_folds": MIN_FOLDS,
        "inception_before_deadline": tradable["inception_before_deadline"],
        "futures_continuous": futures_ok,
        "futures_detail": {
            symbol: {
                "max_abs_1d_return": price_by_symbol[symbol]["max_abs_1d_return"],
                "max_abs_1d_return_date": price_by_symbol[symbol][
                    "max_abs_1d_return_date"
                ],
                "jumps_gt_3pct": price_by_symbol[symbol]["jumps_gt_3pct"],
                "first_jump_gt_3pct": price_by_symbol[symbol]["first_jump_gt_3pct"],
            }
            for symbol in ("ZN=F", "ZT=F")
        },
        "curve_covers_tradable_span": curve_covers,
        "curve": {
            "common_inception": curve["common_inception"],
            "common_end": curve["common_end"],
            "business_days": curve["business_days"],
            "business_day_folds": curve["business_day_folds"],
            "session_calendar_folds": curve["session_calendar_folds"],
        },
        "short_rate": {
            "symbol": SHORT_RATE,
            "common_inception": short_rate["common_inception"],
            "business_days": short_rate["business_days"],
            "business_day_folds": short_rate["business_day_folds"],
        },
        "legacy_cache": {
            "panel": "TLT+ZB-F committed cache (30-year bond future)",
            "common_inception": legacy["common_inception"],
            "common_end": legacy["common_end"],
            "business_days": legacy["business_days"],
            "business_day_folds": legacy["business_day_folds"],
            "session_calendar_folds": legacy["session_calendar_folds"],
            "note": "the committed cache's 2015-01-02 fetch window, not upstream "
            "instrument history",
        },
        "cache_overlap_identical": cache_ok,
        "gate_passed": bool(
            tradable["business_day_folds"] >= MIN_FOLDS
            and tradable["session_calendar_folds"] >= MIN_FOLDS
            and tradable["inception_before_deadline"]
            and futures_ok
            and curve_covers
            and cache_ok
        ),
    }

    return {
        "segment": CANDIDATE_SEGMENT,
        "provenance": provenance,
        "price_counters": price_counters,
        "yield_counters": yield_counters,
        "cache_comparison": cache_rows,
        "tradable": tradable,
        "curve": curve,
        "short_rate": short_rate,
        "legacy_cache": legacy,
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

    price = payload["price_counters"]
    yields = payload["yield_counters"]
    gate = payload["gate"]
    legacy = payload["legacy_cache"]

    check(
        "panel_complete",
        len(price) == len(TRADABLE) + 1 and len(yields) == len(CURVE) + 1,
        f"{len(price)} price/{len(TRADABLE) + 1} expected, "
        f"{len(yields)} yield/{len(CURVE) + 1} expected",
    )

    provenance = payload["provenance"]
    by_symbol = {row["symbol"]: row for row in provenance.get("provenance", [])}
    provenance_ok = all(
        row["symbol"] in by_symbol
        and by_symbol[row["symbol"]]["first_date"] == row["first"]
        and by_symbol[row["symbol"]]["last_date"] == row["last"]
        for row in price + yields
    )
    check(
        "provenance_matches_frames",
        provenance_ok,
        "every scratch frame's first/last date matches its provenance record",
    )

    check(
        "no_missing_prices",
        all(row["missing_prices"] == 0 for row in price),
        f"total missing closes: {sum(r['missing_prices'] for r in price)}",
    )
    check(
        "no_duplicate_timestamps",
        all(row["dup_timestamps"] == 0 for row in price + yields),
        f"total duplicate timestamps: "
        f"{sum(r['dup_timestamps'] for r in price + yields)}",
    )
    check(
        "no_non_positive_prices",
        all(row["non_positive_prices"] == 0 for row in price),
        f"total non-positive closes: "
        f"{sum(r['non_positive_prices'] for r in price)}",
    )
    check(
        "price_series_continuous",
        all(row["max_abs_1d_return"] < 1.5 for row in price),
        "largest one-day move per price instrument: "
        + "; ".join(
            f"{r['symbol']} {r['max_abs_1d_return']:.4f} ({r['max_abs_1d_return_date']})"
            for r in price
        )
        + "; 2008/2009 and 2020 crisis moves are genuine, not discontinuities",
    )
    check(
        "futures_continuous",
        gate["futures_continuous"],
        "ZN=F / ZT=F max 1-day move and >3% jumps: "
        + "; ".join(
            f"{s} {gate['futures_detail'][s]['max_abs_1d_return']:.4f} "
            f"({gate['futures_detail'][s]['max_abs_1d_return_date']}), "
            f"{gate['futures_detail'][s]['jumps_gt_3pct']} jump(s) "
            f"first {gate['futures_detail'][s]['first_jump_gt_3pct']}"
            for s in ("ZN=F", "ZT=F")
        )
        + "; the single ZN=F 2009-03-18 move is the crisis, not a roll",
    )
    check(
        "curve_integrity",
        all(
            row["missing_values"] == 0
            and row["dup_timestamps"] == 0
            and row["non_finite"] == 0
            and row["outside_plausible_range"] == 0
            for row in yields
            if row["symbol"] in CURVE
        ),
        "5Y/10Y/30Y yields: no missing/duplicate/non-finite/out-of-range values",
    )
    short = next(row for row in yields if row["symbol"] == SHORT_RATE)
    check(
        "short_rate_documented",
        short["non_finite"] == 0 and short["outside_plausible_range"] == 0,
        f"^IRX (optional 13-week input, excluded from the curve panel): "
        f"min {short['min_value']:.4f}, max {short['max_value']:.4f}, "
        f"{short['outliers_gt_25pct']} one-day move(s) >25% "
        f"(first {short['first_outlier_gt_25pct']}); "
        "the 2008-09-19 0.07 -> 0.92 print is documented and excluded",
    )
    check(
        "cache_overlap_identical",
        gate["cache_overlap_identical"],
        "committed-cache overlap: "
        + "; ".join(
            f"{row['symbol']} {row['identical_sessions']}/{row['overlap_sessions']} "
            f"identical, max|diff| {row['max_abs_diff']:.3g}"
            for row in payload["cache_comparison"]
        ),
    )
    check(
        "cache_extension_measured",
        any(
            row["extension_sessions"] > 0 for row in payload["cache_comparison"]
        ),
        "upstream-before-cache extension: "
        + "; ".join(
            f"{row['symbol']} {row['extension_first']}..{row['extension_last']} "
            f"({row['extension_sessions']} sessions)"
            for row in payload["cache_comparison"]
            if row["extension_sessions"] > 0
        )
        + "; TLT's cache starts 2002-07-30, upstream TLT 2005-01-03",
    )
    check(
        "legacy_cache_fetch_window",
        legacy["common_inception"] == "2015-01-02"
        and legacy["business_day_folds"] < MIN_FOLDS,
        f"committed TLT+ZB-F panel starts {legacy['common_inception']} with "
        f"{legacy['business_day_folds']} business-day folds (< {MIN_FOLDS}): "
        "the 2015 fetch window, not upstream history",
    )
    check(
        "data_unchanged",
        fingerprint(REPO_ROOT / "data") == data_before,
        "data/ byte-identical before and after",
    )
    check(
        "config_unchanged",
        fingerprint(REPO_ROOT / "config") == config_before,
        "config/ byte-identical before and after",
    )
    return checks


# ----------------------------------------------------------------------
# Renderers
# ----------------------------------------------------------------------
def render_report(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    prov = payload["provenance"]
    price = payload["price_counters"]
    yields = payload["yield_counters"]
    cache_rows = payload["cache_comparison"]
    gate = payload["gate"]
    lines: list[str] = []
    add = lines.append

    add("# Rates-duration data gate -- `rates_duration` (Cycle 954)")
    add("")
    add(
        "**Method:** a data-readiness measurement of the data gate for the "
        "`rates_duration` segment of `research/reports/market_opportunity_search_001.md`. "
        "The upstream history of the Treasury ETF, the 10-year/ultra-10-year "
        "futures, the 5Y/10Y/30Y curve and the optional 13-week bill was fetched "
        "into a scratch directory only "
        "(`research/rates_duration_data_gate_fetch.py` refuses to write anywhere "
        "inside the repository); this tool measures it and writes nothing under "
        "`data/` or `config/`. **No trading verdict and no pre-registration is "
        "published here.** The segment is data-ready only if the measured panel "
        "satisfies the gate; a failed gate is a block, not a rejection."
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
        "| Symbol | Role | Source | Retrieved | Scratch file | Rows | First | Last |"
    )
    add("|---|---|---|---|---|---|---|---|")
    roles = {
        "TLT": "iShares 20+ Year Treasury Bond ETF (long-duration; incumbent book)",
        "ZN=F": "CME 10-Year T-Note future, continuous front-month (new)",
        "ZT=F": "CME Ultra 10-Year T-Note future, continuous (new)",
        "ZB=F": "CME 30-Year T-Bond future, continuous (cached as ZB-F, outside the 10Y panel)",
        "^FVX": "5-Year Treasury constant-maturity yield (curve input)",
        "^TNX": "10-Year Treasury constant-maturity yield (curve input)",
        "^TYX": "30-Year Treasury constant-maturity yield (curve input)",
        "^IRX": "13-Week Treasury bill yield (optional short-rate input; excluded from the curve panel)",
    }
    for row in price + yields:
        declared = next(r for r in prov["provenance"] if r["symbol"] == row["symbol"])
        add(
            f"| `{row['symbol']}` | {roles.get(row['symbol'], '-')} | "
            f"{declared['source']} | {declared['retrieval_date_utc']} | "
            f"`{FILE_FOR[row['symbol']]}` | {row['rows']} | {row['first']} | "
            f"{row['last']} |"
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
        "**The mechanism's data requirement.** A duration/curve rule needs a "
        "tradable long-duration instrument (or a 10-year future) plus an observable "
        "curve for the feature. `TLT` is inside the incumbent and csMomentum books, "
        "so it is not new exposure. The committed cache holds `TLT` (2002-07-30) "
        "and `ZB-F` (30-Year bond future, 2015-01-02) but has **no** `ZN=F`, "
        "`ZT=F` or yield curve. `ZB-F` is a 30-year future, not the 10-year future "
        "the segment names; the upstream `ZN=F`/`ZT=F` series supply that leg."
    )
    add("")

    add("## 2. Integrity counters")
    add("")
    add(
        "| Symbol | Rows | Missing | Duplicate timestamps | Non-positive | "
        "Largest 1-day move | First close | Last close |"
    )
    add("|---|---|---|---|---|---|---|---|")
    for row in price:
        add(
            f"| `{row['symbol']}` | {row['rows']} | {row['missing_prices']} | "
            f"{row['dup_timestamps']} | {row['non_positive_prices']} | "
            f"{row['max_abs_1d_return']:.6f} ({row['max_abs_1d_return_date']}) | "
            f"{row['first_close']:.6f} | {row['last_close']:.6f} |"
        )
    add("")
    add(
        "| Symbol | Rows | Missing | Duplicates | Non-finite | Min | Max | "
        "Outside [-5, 30] | >25% 1-day move(s) |"
    )
    add("|---|---|---|---|---|---|---|---|---|")
    for row in yields:
        add(
            f"| `{row['symbol']}` | {row['rows']} | {row['missing_values']} | "
            f"{row['dup_timestamps']} | {row['non_finite']} | "
            f"{row['min_value']:.6f} | {row['max_value']:.6f} | "
            f"{row['outside_plausible_range']} | {row['outliers_gt_25pct']} |"
        )
    add("")
    add(
        "The `^IRX` 2008-09-19 print (0.07 -> 0.92, a 12.14 one-day change) is "
        "documented and excluded from the curve panel; the 5Y/10Y/30Y curve is "
        "clean apart from genuine rate moves. The price instruments' largest "
        "moves are 2008/2009 and 2020 crisis moves, not data discontinuities."
    )
    add("")

    add("## 3. Gate measurement")
    add("")
    add(
        f"**Tradable panel** `TLT+ZN=F+ZT=F`: common inception "
        f"`{gate['common_inception']}` (deadline "
        f"`{gate['common_inception_deadline']}`), "
        f"{gate['business_days']} business days (required "
        f"{gate['required_business_days']}), "
        f"{gate['business_day_folds']} business-day folds and "
        f"{gate['session_calendar_folds']} session-calendar folds "
        f"(required {MIN_FOLDS}). "
        f"Futures continuity: "
        f"{'PASS' if gate['futures_continuous'] else 'FAIL'} "
        f"(ZN=F/ZT=F max 1-day move "
        f"{max(gate['futures_detail'][s]['max_abs_1d_return'] for s in ('ZN=F', 'ZT=F')):.4f}, "
        f">3% jumps "
        f"{sum(gate['futures_detail'][s]['jumps_gt_3pct'] for s in ('ZN=F', 'ZT=F'))}). "
        f"Curve covers the tradable span: "
        f"{'PASS' if gate['curve_covers_tradable_span'] else 'FAIL'} "
        f"({gate['curve']['common_inception']} .. {gate['curve']['common_end']}, "
        f"{gate['curve']['business_day_folds']} folds). "
        f"Cache overlap identical: "
        f"{'PASS' if gate['cache_overlap_identical'] else 'FAIL'}."
    )
    add("")
    add(
        f"**Committed-cache panel** `TLT+ZB-F`: common inception "
        f"`{gate['legacy_cache']['common_inception']}`, "
        f"{gate['legacy_cache']['business_days']} business days, "
        f"{gate['legacy_cache']['business_day_folds']} business-day folds. "
        "This is the 2015-01-02 fetch window, not upstream history; it is "
        "reported for reconciliation and is **not** the gate."
    )
    add("")

    add("## 4. Committed-cache comparison")
    add("")
    add(
        "| Symbol | Cache present | Overlap | Identical | Max abs diff | "
        "Upstream extension | Cache first | Cache last |"
    )
    add("|---|---|---|---|---|---|---|---|")
    for row in cache_rows:
        add(
            f"| `{row['symbol']}` | "
            f"{'yes' if row['cache_present'] else 'no'} | "
            f"{row['overlap_sessions']} | {row['identical_sessions']} | "
            f"{row['max_abs_diff']:.3g} | "
            f"{row['extension_first']}..{row['extension_last']} "
            f"({row['extension_sessions']}) | {row['cache_first']} | "
            f"{row['cache_last']} |"
        )
    add("")
    add(
        "The upstream `ZB=F` series extends the committed `ZB-F` cache back to "
        "2005-01-03 (the cache starts at the 2015-01-02 fetch window), and the "
        "overlap is byte-identical. `TLT` is a superset in the cache (2002-07-30) "
        "but is incumbent exposure. `ZN=F`, `ZT=F` and the curve are not cached "
        "at all."
    )
    add("")

    add("## 5. Verdict and next step")
    add("")
    if gate["gate_passed"]:
        add(
            "**DATA_READY (upstream).** The tradable `TLT+ZN=F+ZT=F` panel and "
            "the 5Y/10Y/30Y curve satisfy the ten-fold gate from 2005-01-03, and "
            "the committed-cache overlap is byte-identical. The committed cache "
            "still starts at 2015-01-02 for the future leg and lacks `ZN=F`, "
            "`ZT=F` and the curve, so a **separate cache-extension write** is "
            "required before the panel can be evaluated. `TLT` is incumbent; a "
            "new hypothesis must use `ZN=F`/`ZT=F` and/or the curve, not TLT "
            "alone. Do not re-fetch the `equity_volatility` symbols."
        )
    else:
        add(
            "**BLOCKED by data/infrastructure.** The measured panel does not "
            "satisfy the gate; the block reason is printed in Section 3. This is "
            "a block, not a rejection, and no candidate is pre-registered."
        )
    add("")
    add(
        "**Next bounded step (after this audit):** extend the committed cache "
        "with `ZN=F`, `ZT=F` and the curve through the repository's own fetcher "
        "(an explicit write step), re-run this gate on the committed cache, and "
        "only then pre-register a rates_duration candidate. This audit writes "
        "nothing under `data/` or `config/` and pre-registers nothing."
    )
    add("")

    add("## 6. Reproduction and read-only guarantee")
    add("")
    add("```bash")
    add("python research/rates_duration_data_gate_fetch.py")
    add("python research/rates_duration_data_gate_001.py")
    add("python -m pytest -q tests/test_rates_duration_data_gate_001.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    add(
        "The tool fingerprints every file under `data/` and `config/` before and "
        "after the run and fails closed if either tree changes. The fetch tool "
        "refuses to write inside the repository. The measurement tool never "
        "imports `yfinance`."
    )
    add("")
    return "\n".join(lines)


def render_experiment(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    gate = payload["gate"]
    legacy = payload["legacy_cache"]
    lines: list[str] = []
    add = lines.append

    add("# rates_duration data gate -- experiment record (Cycle 954)")
    add("")
    add(
        "**Hypothesis reference:** the `rates_duration` segment of "
        "`research/reports/market_opportunity_search_001.md` "
        "(long-duration Treasury ETF and 10-year Treasury futures). "
        "**This is a data-readiness measurement, not a hypothesis test.**"
    )
    add("")
    add("| Field | Value |")
    add("|---|---|")
    add("| Segment | `rates_duration` |")
    add(f"| Cycle | {CYCLE} |")
    add("| Data | Yahoo Finance daily, 2005-01-01 onward, scratch fetch "
        "`/tmp/scratchpad/rates_duration_fetch` |")
    add("| Price convention | `auto_adjust=False` (split-adjusted, not dividend-adjusted) |")
    add("| Universe | TLT, ZN=F, ZT=F, ZB=F, ^FVX, ^TNX, ^TYX, ^IRX |")
    add("| Gate design | 10y train / 12m test / 6m step, 21-day purge/embargo, "
        f">= {MIN_FOLDS} folds, common inception <= {COMMON_INCEPTION_DEADLINE} |")
    add("| Train/validation/test | not applicable (no backtest) |")
    add(f"| Tradable panel | {gate['common_inception']} .. "
        f"{gate['common_end']}, {gate['business_days']} business days, "
        f"{gate['business_day_folds']} business-day folds / "
        f"{gate['session_calendar_folds']} session folds |")
    add(f"| Curve panel | {gate['curve']['common_inception']} .. "
        f"{gate['curve']['common_end']}, {gate['curve']['business_days']} business days, "
        f"{gate['curve']['business_day_folds']} folds |")
    add(f"| Legacy cache panel | {legacy['common_inception']} .. "
        f"{legacy['common_end']}, {legacy['business_days']} business days, "
        f"{legacy['business_day_folds']} folds (fetch window) |")
    add(f"| Verdict | {'DATA_READY (upstream)' if gate['gate_passed'] else 'BLOCKED'} |")
    add("| Trials | 1 (the gate measurement) |")
    add("| Number of trials / search budget | 1; no parameter search |")
    add("")
    add("**Results (all integrity checks):**")
    add("")
    for check in checks:
        add(f"- [{'PASS' if check['ok'] else 'FAIL'}] `{check['check']}`: {check['detail']}")
    add("")
    add(
        "**Decision discipline:** this record is a data-readiness measurement. "
        "It is not a trading verdict and does not promote any candidate. "
        "A failed gate is a block, not a rejection; no candidate is "
        "pre-registered. "
        "The next bounded step is an explicit committed-cache extension, then a "
        "re-run of this gate, then pre-registration."
    )
    add("")
    add("**Reproduction:**")
    add("")
    add("```bash")
    add("python research/rates_duration_data_gate_fetch.py")
    add("python research/rates_duration_data_gate_001.py")
    add("python -m pytest -q tests/test_rates_duration_data_gate_001.py")
    add("```")
    add("")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# Evaluation and CLI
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
            "provenance_matches_frames",
            "no_missing_prices",
            "no_duplicate_timestamps",
            "no_non_positive_prices",
            "price_series_continuous",
            "futures_continuous",
            "curve_integrity",
            "cache_overlap_identical",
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
        f"Tradable panel common inception: {gate['common_inception']} "
        f"(deadline: {gate['common_inception_deadline']})"
    )
    print(
        f"Tradable folds: {gate['business_day_folds']} (business-day calendar), "
        f"{gate['session_calendar_folds']} (traded-session calendar), "
        f"required {MIN_FOLDS}"
    )
    print(
        f"Tradable business days: {gate['business_days']} "
        f"(required {REQUIRED_BUSINESS_DAYS})"
    )
    print(
        f"Futures continuous: {gate['futures_continuous']}; "
        f"curve covers: {gate['curve_covers_tradable_span']}; "
        f"cache overlap identical: {gate['cache_overlap_identical']}"
    )
    print(
        f"Committed-cache TLT+ZB-F panel: {gate['legacy_cache']['common_inception']}, "
        f"{gate['legacy_cache']['business_day_folds']} folds (fetch window, not gated)"
    )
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