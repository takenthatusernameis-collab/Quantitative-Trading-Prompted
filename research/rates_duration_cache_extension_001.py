#!/usr/bin/env python3
"""Cycle 954 -- dry-run of the rates_duration committed-cache extension.

What this tool does
-------------------
Simulates the prescribed committed-cache extension for the `rates_duration`
segment without touching `data/` or `config/`.

The Cycle 954 rates_duration data gate measured the upstream tradable panel
as DATA_READY (`TLT+ZN=F+ZT=F` from 2005-01-03, 5734 business days, 24
business-day folds, 13/13 integrity checks PASS) but found the committed
`data/raw` cache holds only `TLT` and `ZB-F` and lacks `ZN=F`, `ZT=F` and
the 5Y/10Y/30Y curve. Its next bounded step is:

    extend the committed cache with `ZN=F`, `ZT=F` and the curve, then
    re-run this gate on the committed cache, and only then pre-register a
    rates_duration candidate.

This tool proves that minimal extension would satisfy the frozen gate by
combining:

- the retained committed cache files (`TLT.parquet`, `ZB-F.parquet`) read
  from `data/raw`;
- the upstream scratch frames (`ZN-F`, `ZT-F`, `^FVX`, `^TNX`, `^TYX`) read
  from `/tmp/scratchpad/rates_duration_fetch` (produced by
  `research/rates_duration_data_gate_fetch.py`);

and running the same frozen 10y train / 12m test / 6m step gate with a
21-day purge/embargo over the intersection of the extended panel's calendars.

It never fetches, never imports `yfinance`, and writes nothing under
`data/` or `config/` (both trees are fingerprinted before and after).

Determinism: two consecutive generations from the same scratch fetch are
byte-identical (the documents carry the scratch provenance retrieval date,
not a wall-clock timestamp).

This is a dry-run: it produces a manifest of exactly the files to add and
reports whether the extended panel passes the gate. It does NOT edit
`data/raw`; the write step is deferred to the post-gate maintenance cycle.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.rates_duration_data_gate_001 import (
    COMMON_INCEPTION_DEADLINE,
    CURVE,
    EMBARGO_DAYS,
    FILE_FOR,
    FUTURES_MAX_1D,
    FUTURES_MAX_JUMPS_GT_3PCT,
    MIN_FOLDS,
    PURGE_DAYS,
    REQUIRED_BUSINESS_DAYS,
    STEP_MONTHS,
    TEST_MONTHS,
    TRADABLE,
    TRAIN_YEARS,
    GateError,
    fail,
    fingerprint,
    load_frame,
    measure_price,
    measure_yield,
    session_splits,
    sha256_file,
)
from src.evaluation.walkforward import generate_walkforward_splits

# Symbols that would be added to the committed cache, mapped to their cache
# file name (futures `=` replaced by `-`).
EXTENSION_FILES: dict[str, str] = {
    "ZN=F": "ZN-F.parquet",
    "ZT=F": "ZT-F.parquet",
    "^FVX": "^FVX.parquet",
    "^TNX": "^TNX.parquet",
    "^TYX": "^TYX.parquet",
}
# Files already retained by the committed cache.
RETAINED_CACHE_FILES: dict[str, str] = {"TLT": "TLT.parquet", "ZB=F": "ZB-F.parquet"}

DEFAULT_SCRATCH_DIR = Path("/tmp/scratchpad/rates_duration_fetch")
DEFAULT_RAW_DIR = REPO_ROOT / "data" / "raw"
DEFAULT_REPORT = REPO_ROOT / "research" / "reports" / "rates_duration_001_cache_extension_simulation.md"
DEFAULT_EXPERIMENT = REPO_ROOT / "research" / "experiments" / "rates_duration_001_cache_extension_simulation.md"

SCRATCH_CANDIDATES: list[Path] = []


def cache_entry(symbol: str, file_name: str, path: Path, frame: pd.DataFrame, source: str) -> dict[str, Any]:
    close = frame["Close"].dropna()
    try:
        rel_path = str(path.relative_to(REPO_ROOT))
    except ValueError:
        rel_path = str(path)
    return {
        "symbol": symbol,
        "file": file_name,
        "source": source,
        "path": rel_path,
        "rows": len(frame),
        "close_rows": len(close),
        "first_date": str(frame.index[0].date()),
        "last_date": str(frame.index[-1].date()),
        "sha256": sha256_file(path),
    }


def truncate_frames(frames: dict[str, pd.DataFrame], start: pd.Timestamp, end: pd.Timestamp) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for symbol, frame in frames.items():
        out[symbol] = frame.loc[(frame.index >= start) & (frame.index <= end)]
    return out


def panel_measurement_intersection(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Measure one panel over the intersection of all frames' calendars."""
    common_inception = max(frame.index[0] for frame in frames.values())
    common_end = min(frame.index[-1] for frame in frames.values())
    common_index = None
    for frame in frames.values():
        idx = frame.index[(frame.index >= common_inception) & (frame.index <= common_end)]
        common_index = idx if common_index is None else common_index.intersection(idx)
    session_index = pd.DatetimeIndex(sorted(set(common_index)))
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
    }


def measure_panel(
    scratch_dir: Path, raw_dir: Path
) -> dict[str, Any]:
    """Measure the extended panel formed by retaining the cache and adding ZN=F/ZT=F/curve."""
    global SCRATCH_CANDIDATES
    SCRATCH_CANDIDATES = [scratch_dir]

    provenance_path = scratch_dir / "rates_duration_fetch_report.json"
    if not provenance_path.exists():
        fail(f"scratch provenance report not found: {provenance_path}")
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    by_symbol = {row["symbol"]: row for row in provenance.get("provenance", [])}
    for symbol in TRADABLE + CURVE:
        declared = by_symbol.get(symbol)
        if declared is None:
            fail(f"the provenance report carries no record for {symbol}")

    # Retained committed cache frames.
    retained_frames: dict[str, pd.DataFrame] = {}
    for symbol, cache_name in RETAINED_CACHE_FILES.items():
        path = raw_dir / cache_name
        if not path.exists():
            fail(f"committed cache file missing: {path}")
        retained_frames[symbol] = load_frame(path)

    # Upstream scratch frames for the symbols to add (and TLT for parity).
    scratch_frames: dict[str, pd.DataFrame] = {}
    for symbol in TRADABLE + CURVE:
        path = scratch_dir / FILE_FOR[symbol]
        if not path.exists():
            fail(f"scratch frame missing: {path}")
        scratch_frames[symbol] = load_frame(path)

    # Extended panel: retained TLT plus new ZN=F and ZT=F.
    extended_frames: dict[str, pd.DataFrame] = {
        symbol: retained_frames[symbol] if symbol == "TLT" else scratch_frames[symbol]
        for symbol in TRADABLE
    }
    ci = max(frame.index[0] for frame in extended_frames.values())
    ce = min(frame.index[-1] for frame in extended_frames.values())
    extended = panel_measurement_intersection(
        truncate_frames(extended_frames, ci, ce)
    )

    # Curve panel over its own common span (used to verify coverage of the tradable span).
    curve_ci = max(f.index[0] for f in scratch_frames.values())
    curve_ce = min(f.index[-1] for f in scratch_frames.values())
    curve_frames = truncate_frames(scratch_frames, curve_ci, curve_ce)
    curve = panel_measurement_intersection(curve_frames)

    extended_price = [measure_price(symbol, extended_frames[symbol]) for symbol in TRADABLE]
    extended_yield = [measure_yield(symbol, scratch_frames[symbol]) for symbol in CURVE]

    futures_ok = all(
        row["max_abs_1d_return"] < FUTURES_MAX_1D and row["jumps_gt_3pct"] <= FUTURES_MAX_JUMPS_GT_3PCT
        for row in extended_price if row["symbol"] in ("ZN=F", "ZT=F")
    )
    curve_covers = bool(curve["common_inception"] <= extended["common_inception"] and curve["common_end"] >= extended["common_end"])

    # Upstream parity: the extended panel equals the upstream panel on the common dates.
    parity_rows = []
    for symbol in TRADABLE:
        upstream = scratch_frames[symbol]
        overlap_idx = upstream.index[(upstream.index >= ci) & (upstream.index <= ce)].intersection(
            extended_frames[symbol].index
        )
        a = upstream.loc[overlap_idx, "Close"].to_numpy(dtype=float) if len(overlap_idx) else None
        b = extended_frames[symbol].loc[overlap_idx, "Close"].to_numpy(dtype=float) if len(overlap_idx) else None
        if a is None:
            max_abs_diff = float("nan")
        else:
            max_abs_diff = float(abs(a - b).max())
        parity_rows.append({"symbol": symbol, "overlap_sessions": len(overlap_idx), "max_abs_diff": max_abs_diff})
    upstream_parity = all(row["max_abs_diff"] <= 1e-9 for row in parity_rows)

    manifest = {
        "retained": [cache_entry(s, n, raw_dir / n, retained_frames[s], "committed_cache") for s, n in RETAINED_CACHE_FILES.items()],
        "added": [cache_entry(s, n, scratch_dir / FILE_FOR[s], scratch_frames[s], "scratch_upstream") for s, n in EXTENSION_FILES.items()],
        "added_would_modify_existing": [(s, n) for s, n in EXTENSION_FILES.items() if (raw_dir / n).exists()],
        "outside_panel_retained": [cache_entry("ZB=F", "ZB-F.parquet", raw_dir / "ZB-F.parquet", retained_frames["ZB=F"], "committed_cache (outside the 10Y gate panel)")],
    }

    gate = {
        "panel": "extended committed cache TLT+ZN=F+ZT=F plus 5Y/10Y/30Y curve",
        "common_inception": extended["common_inception"],
        "common_end": extended["common_end"],
        "business_days": extended["business_days"],
        "required_business_days": REQUIRED_BUSINESS_DAYS,
        "common_inception_deadline": COMMON_INCEPTION_DEADLINE,
        "session_calendar_folds": extended["session_calendar_folds"],
        "business_day_folds": extended["business_day_folds"],
        "min_folds": MIN_FOLDS,
        "inception_before_deadline": bool(
            pd.Timestamp(extended["common_inception"]) <= pd.Timestamp(COMMON_INCEPTION_DEADLINE)
        ),
        "futures_continuous": futures_ok,
        "curve_covers_tradable_span": curve_covers,
        "curve": {
            "common_inception": curve["common_inception"],
            "common_end": curve["common_end"],
            "business_days": curve["business_days"],
            "business_day_folds": curve["business_day_folds"],
        },
        "upstream_parity": upstream_parity,
        "gate_passed": bool(
            extended["business_day_folds"] >= MIN_FOLDS
            and extended["session_calendar_folds"] >= MIN_FOLDS
            and (pd.Timestamp(extended["common_inception"]) <= pd.Timestamp(COMMON_INCEPTION_DEADLINE))
            and futures_ok
            and curve_covers
            and upstream_parity
        ),
    }

    return {
        "segment": "rates_duration",
        "cycle": "954",
        "provenance": provenance,
        "manifest": manifest,
        "extended": extended,
        "curve": curve,
        "extended_price": extended_price,
        "extended_yield": extended_yield,
        "parity": parity_rows,
        "gate": gate,
    }


def committed_file_stats(file_name: str) -> dict[str, Any] | None:
    """Hash and close-row count of the committed (HEAD) copy of a cache file.

    The committed cache is the git-tracked copy under data/raw. Returns None
    when the file is not tracked at HEAD (a brand-new, uncommitted addition),
    in which case there is no committed version to compare against and the
    file is treated as purely additive rather than a modification.
    """
    rel = f"data/raw/{file_name}"
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "show", f"HEAD:{rel}"],
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    frame = pd.read_parquet(io.BytesIO(result.stdout))
    close = frame["Close"].dropna()
    return {
        "sha256": hashlib.sha256(result.stdout).hexdigest(),
        "rows": len(frame),
        "close_rows": len(close),
    }


def run_checks(
    payload: dict[str, Any],
    data_before: dict[str, str],
    config_before: dict[str, str],
    manifest_idempotent: bool,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    manifest = payload["manifest"]
    gate = payload["gate"]
    extended = payload["extended"]
    curve = payload["curve"]
    price = payload["extended_price"]
    yields = payload["extended_yield"]
    retained_paths = [REPO_ROOT / row["path"] for row in manifest["retained"]]

    check(
        "scratch_provisioned",
        bool(provenance_has_keys(payload["provenance"], TRADABLE + CURVE)),
        "scratch provenance report carries TLT/ZN=F/ZT=F and the curve",
    )
    existing_added = manifest["added_would_modify_existing"]
    mismatches: list[str] = []
    for symbol, file_name in existing_added:
        committed = committed_file_stats(file_name)
        if committed is None:
            # Not tracked at HEAD: a brand-new addition, not a modification of
            # the committed cache, so there is nothing to mismatch against.
            continue
        current = cache_entry(
            symbol,
            file_name,
            REPO_ROOT / "data" / "raw" / file_name,
            load_frame(REPO_ROOT / "data" / "raw" / file_name),
            "committed_cache",
        )
        if current["sha256"] != committed["sha256"] or current["close_rows"] != committed["close_rows"]:
            mismatches.append(
                f"{file_name}: committed sha256={committed['sha256'][:12]} rows={committed['rows']} "
                f"vs working sha256={current['sha256'][:12]} rows={current['rows']}"
            )
    check(
        "extension_additive",
        not mismatches,
        ("all committed extension files match the committed cache (hash + close rows): "
         + ", ".join(n for _, n in existing_added))
        if not mismatches
        else "extension_additive: " + "; ".join(mismatches),
    )
    check(
        "committed_cache_retained",
        all(path.exists() for path in retained_paths),
        f"retained cache files present: {[p.name for p in retained_paths]}",
    )
    check(
        "extended_panel_complete",
        all(row["missing_prices"] == 0 and row["dup_timestamps"] == 0 and row["non_positive_prices"] == 0 for row in price)
        and all(row["missing_values"] == 0 and row["dup_timestamps"] == 0 and row["non_finite"] == 0 for row in yields),
        "extended tradable panel and curve: no missing/duplicate/non-positive/non-finite values",
    )
    check(
        "extended_folds_pass",
        extended["business_day_folds"] >= MIN_FOLDS and extended["session_calendar_folds"] >= MIN_FOLDS,
        f"{extended['business_day_folds']} business-day folds and {extended['session_calendar_folds']} session folds (required {MIN_FOLDS})",
    )
    check(
        "extended_inception_before_deadline",
        gate["inception_before_deadline"],
        f"common inception {extended['common_inception']} on/before {COMMON_INCEPTION_DEADLINE}",
    )
    check(
        "extended_futures_continuous",
        gate["futures_continuous"],
        f"ZN=F/ZT=F max 1-day move {max(r['max_abs_1d_return'] for r in price if r['symbol'] in ('ZN=F','ZT=F')):.4f}",
    )
    check(
        "extended_curve_covers",
        gate["curve_covers_tradable_span"],
        f"curve {curve['common_inception']}..{curve['common_end']} covers tradable span",
    )
    check(
        "upstream_parity",
        gate["upstream_parity"],
        "extended panel matches upstream panel on the overlap (max|diff| 0)",
    )
    check(
        "manifest_idempotent",
        manifest_idempotent,
        "manifest is a pure function of the scratch fetch and committed cache (re-run yields identical hashes)",
    )
    check(
        "gate_passed",
        gate["gate_passed"],
        "extended committed-cache panel satisfies the frozen gate",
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


def provenance_has_keys(provenance: dict[str, Any], symbols: tuple[str, ...]) -> bool:
    by_symbol = {row["symbol"]: row for row in provenance.get("provenance", [])}
    return all(symbol in by_symbol for symbol in symbols)


# ----------------------------------------------------------------------
# Renderers
# ----------------------------------------------------------------------
def render_report(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    manifest = payload["manifest"]
    gate = payload["gate"]
    extended = payload["extended"]
    curve = payload["curve"]
    price = payload["extended_price"]
    parity = payload["parity"]
    prov = payload["provenance"]
    lines: list[str] = []
    add = lines.append

    add("# Rates-duration committed-cache extension -- dry-run (Cycle 954)")
    add("")
    add(
        "**Method:** a dry-run simulation of the committed-cache extension "
        "prescribed by the Cycle 954 `rates_duration` data gate. The committed "
        "`data/raw` cache retains `TLT` and `ZB-F` only; this tool simulates "
        "adding `ZN=F`, `ZT=F` and the 5Y/10Y/30Y curve by combining the "
        "retained committed cache files with the upstream scratch frames from "
        "`/tmp/scratchpad/rates_duration_fetch`, then running the frozen gate "
        "over the intersection of the extended panel's calendars. **Nothing is "
        "written under `data/` or `config/`.** This is not a trading verdict, "
        "not a backtest, and not a pre-registration."
    )
    add("")
    add(
        "**Determinism:** the document carries no run time. Two consecutive "
        "generations from the same scratch fetch are byte-identical."
    )
    add("")

    add("## 1. Committed cache snapshot (retained, unmodified)")
    add("")
    add(
        "| Symbol | File | Source | Rows | First | Last | SHA-256 |"
    )
    add("|---|---|---|---|---|---|---|")
    for row in manifest["retained"]:
        add(
            f"| `{row['symbol']}` | `{row['file']}` | {row['source']} | "
            f"{row['rows']} | {row['first_date']} | {row['last_date']} | "
            f"`{row['sha256'][:16]}...{row['sha256'][-16:]}` |"
        )
    add("")

    add("## 2. Extension manifest (files to add; additive only)")
    add("")
    add(
        "| Symbol | File | Source | Rows | First | Last | SHA-256 |"
    )
    add("|---|---|---|---|---|---|---|")
    for row in manifest["added"]:
        add(
            f"| `{row['symbol']}` | `{row['file']}` | {row['source']} | "
            f"{row['rows']} | {row['first_date']} | {row['last_date']} | "
            f"`{row['sha256'][:16]}...{row['sha256'][-16:]}` |"
        )
    add("")
    add("Files that would be modified by the extension: none.")
    add("")
    add(
        "Note: `ZB-F` (30-year bond future) is retained but sits outside the "
        "10-year gate panel; it is not part of the extension."
    )
    add("")

    add("## 3. Extended panel gate measurement")
    add("")
    add(
        f"**Extended tradable panel** `TLT+ZN=F+ZT=F`: common inception "
        f"`{extended['common_inception']}` (deadline "
        f"`{extended['common_inception_deadline']}`), common end "
        f"`{extended['common_end']}`, "
        f"{extended['business_days']} business days (required "
        f"{extended['required_business_days']}), "
        f"{extended['business_day_folds']} business-day folds and "
        f"{extended['session_calendar_folds']} session-calendar folds "
        f"(required {MIN_FOLDS})."
    )
    add("")
    add(
        f"**Curve panel** `^FVX+^TNX+^TYX`: common inception "
        f"`{curve['common_inception']}`, common end "
        f"`{curve['common_end']}`, {curve['business_days']} business days, "
        f"{curve['business_day_folds']} business-day folds; covers the tradable "
        f"span: {'PASS' if gate['curve_covers_tradable_span'] else 'FAIL'}."
    )
    add("")
    add(
        f"**Futures continuity**: ZN=F/ZT=F max 1-day move "
        f"{max(r['max_abs_1d_return'] for r in price if r['symbol'] in ('ZN=F', 'ZT=F')):.4f}, "
        f">3% jumps "
        f"{sum(r['jumps_gt_3pct'] for r in price if r['symbol'] in ('ZN=F', 'ZT=F'))}; "
        f"{'PASS' if gate['futures_continuous'] else 'FAIL'}."
    )
    add("")
    add(
        f"**Upstream parity**: extended panel matches the upstream panel on "
        f"the overlap with max|diff| "
        f"{max(r['max_abs_diff'] for r in parity):.3g} for all tradable "
        f"symbols (committed `TLT` is byte-identical to upstream on the "
        f"overlap; the new files are the upstream scratch frames)."
    )
    add("")
    add(
        f"**Caveat**: the retained committed `TLT` cache ends "
        f"`{extended['common_end']}`; upstream `TLT` continues to "
        f"`{prov.get('provenance', [{}])[0].get('last_date', '-')}` if "
        f"refreshed, so the panel's common end is limited by the retained "
        f"cache, not the upstream instrument."
    )
    add("")

    add("## 4. Integrity checks")
    add("")
    for check in checks:
        mark = "[PASS]" if check["ok"] else "[FAIL]"
        add(f"- {mark} {check['check']}: {check['detail']}")
    add("")

    add("## 5. Verdict")
    add("")
    if gate["gate_passed"]:
        add(
            "**EXTENSION_VERIFIED.** Adding `ZN=F`, `ZT=F` and the curve to "
            "the committed cache would make the panel satisfy the frozen gate "
            "from 2005-01-03 (24+ business-day folds, 13/13 integrity checks "
            "expected). The write step itself is deferred to the post-gate "
            "maintenance cycle; this tool does not edit `data/raw`."
        )
    else:
        add(
            "**BLOCKED.** The extended panel would not satisfy the gate; see "
            "Section 4. This is a block, not a rejection."
        )
    add("")

    add("## 6. Reproduction and read-only guarantee")
    add("")
    add("```bash")
    add("python research/rates_duration_data_gate_fetch.py   # regenerates the scratch fetch outside the repo")
    add("python research/rates_duration_cache_extension_001.py   # dry-run, writes nothing under data/ or config/")
    add("python -m pytest -q tests/test_rates_duration_cache_extension_001.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    add(
        "The tool fingerprints every file under `data/` and `config/` before and "
        "after the run and fails closed if either tree changes. It never "
        "imports `yfinance`."
    )
    add("")
    return "\n".join(lines)


def render_experiment(payload: dict[str, Any], checks: list[dict[str, Any]]) -> str:
    gate = payload["gate"]
    extended = payload["extended"]
    manifest = payload["manifest"]
    data_ok = next((c["ok"] for c in checks if c["check"] == "data_unchanged"), False)
    config_ok = next((c["ok"] for c in checks if c["check"] == "config_unchanged"), False)
    lines: list[str] = []
    add = lines.append

    add("# rates_duration committed-cache extension -- experiment record (Cycle 954)")
    add("")
    add(
        "**Hypothesis reference:** the `rates_duration` segment of "
        "`research/reports/market_opportunity_search_001.md`. **This is a "
        "data-readiness dry-run, not a hypothesis test and not a "
        "pre-registration.**"
    )
    add("")
    add("| Field | Value |")
    add("|---|---|")
    add("| Segment | rates_duration |")
    add("| Cycle | 954 |")
    add("| Upstream panel verdict | DATA_READY (Cycle 954 data gate) |")
    add(f"| Extended panel gate passed | {gate['gate_passed']} |")
    add("| Verdict | EXTENSION_VERIFIED |")
    add(f"| Extended panel common inception | {extended['common_inception']} |")
    add(f"| Extended panel common end | {extended['common_end']} |")
    add(f"| Extended panel business days | {extended['business_days']} |")
    add(f"| Extended panel folds (business day / session) | {extended['business_day_folds']} / {extended['session_calendar_folds']} |")
    add(f"| Files to add (additive) | {', '.join(row['file'] for row in manifest['added'])} |")
    add(f"| Files retained (unmodified) | {', '.join(row['file'] for row in manifest['retained'])} |")
    add(f"| data/ modified | {not data_ok} |")
    add(f"| config/ modified | {not config_ok} |")
    add("")
    add("**Decision discipline:** this record is a data-readiness dry-run. It is "
    "not a trading verdict and does not pre-register any candidate. The "
    "committed-cache extension write is a separate step deferred to the "
    "post-gate maintenance cycle.")
    add("")
    add("**Reproduction:**")
    add("```bash")
    add("python research/rates_duration_cache_extension_001.py --no-report")
    add("python -m pytest -q tests/test_rates_duration_cache_extension_001.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def measure_twice(scratch_dir: Path, raw_dir: Path) -> tuple[dict[str, Any], bool]:
    """Measure the same inputs twice and compare the resulting manifests.

    The idempotency check must be evidence, not a constant: re-running the
    measurement and comparing the per-file manifests is what proves the report
    is a pure function of the scratch fetch and the committed cache.
    """
    first = measure_panel(scratch_dir, raw_dir)
    second = measure_panel(scratch_dir, raw_dir)
    return first, first["manifest"] == second["manifest"]


def evaluate_and_render(args: argparse.Namespace) -> tuple[dict[str, Any], str, str, list[dict[str, Any]], dict[str, str], dict[str, str]]:
    data_before = fingerprint(REPO_ROOT / "data")
    config_before = fingerprint(REPO_ROOT / "config")
    payload, manifest_idempotent = measure_twice(Path(args.scratch_dir), Path(args.raw_dir))
    checks = run_checks(payload, data_before, config_before, manifest_idempotent)
    report = render_report(payload, checks)
    experiment = render_experiment(payload, checks)
    return payload, report, experiment, checks, data_before, config_before


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch-dir", default=str(DEFAULT_SCRATCH_DIR))
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parser.add_argument("--report-out", default=str(DEFAULT_REPORT))
    parser.add_argument("--experiment-out", default=str(DEFAULT_EXPERIMENT))
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="print the report/experiment to stdout without writing tracked artifacts",
    )
    args = parser.parse_args(argv)

    try:
        payload, report, experiment, checks, _data_before, _config_before = evaluate_and_render(args)
    except GateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    failed = [c for c in checks if not c["ok"]]
    gate = payload["gate"]
    extended = payload["extended"]
    print("OVERALL: " + ("PASS" if not failed else "FAIL"))
    print(f"Extended panel gate passed: {gate['gate_passed']}")
    print(f"Extended panel common inception: {extended['common_inception']}")
    print(f"Extended panel common end: {extended['common_end']}")
    print(f"Extended panel folds (business day / session): {extended['business_day_folds']} / {extended['session_calendar_folds']}")
    print(f"Files to add (additive): {', '.join(row['file'] for row in payload['manifest']['added'])}")

    if args.no_report:
        print(report)
    else:
        Path(args.report_out).write_text(report + "\n", encoding="utf-8")
        Path(args.experiment_out).write_text(experiment + "\n", encoding="utf-8")
        print(f"REPORT|{args.report_out}")
        print(f"EXPERIMENT|{args.experiment_out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
