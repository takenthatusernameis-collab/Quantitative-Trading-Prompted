#!/usr/bin/env python3
"""Cycle 954 -- scratch-only upstream fetch for the rates_duration data gate.

What this tool does
-------------------
Fetches daily history for the interest-rate-duration instruments named by
`research/reports/market_opportunity_search_001.md` (`rates_duration`) into a
**scratch directory** and writes a provenance report beside the frames:

- tradable long-duration instruments: the `TLT` Treasury ETF, the 10-year
  note future `ZN=F` and the ultra-10-year future `ZT=F`;
- the 5Y/10Y/30Y Treasury curve: `^FVX`, `^TNX`, `^TYX`;
- the optional 13-week bill rate `^IRX` (a short-rate input, not part of the
  curve panel);
- the 30-year bond future `ZB=F`, cached as `ZB-F` in the repository, used
  only to reproduce the committed cache's 2015 fetch window.

It is the upstream half of the data-gate measurement; the measurement is
`research/rates_duration_data_gate_001.py`.

Why a scratch directory
-------------------
The segment is reported as blocked by data/infrastructure: the committed cache
holds `TLT` (2002+) and `ZB-F` (2015+) but no 10-year note future and no curve.
This tool never touches the committed cache: it refuses to write anywhere inside
the repository, so the cache can only be rewritten in a separate, explicit step.

Price convention
----------------
The fetch uses `auto_adjust=False`, the convention of the repository's own
fetcher (`src/data/yfinance_fetcher.py`): the `Close` column is split-adjusted
by the upstream source but **not** dividend-adjusted. The committed `TLT`
cache was fetched with the same convention, so the ETF is directly comparable
with it. For the futures, the upstream continuous series is compared with the
committed `ZB-F` cache on the overlap.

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
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yfinance as yf

REPO_ROOT = Path(__file__).resolve().parent.parent

# Yahoo symbol -> scratch file name. The `=` in the futures symbols is replaced
# by `-` so the parquet names stay shell-safe and match the repository's cache
# convention (`ZB-F` for `ZB=F`).
SYMBOLS: dict[str, str] = {
    "TLT": "TLT.parquet",
    "ZN=F": "ZN-F.parquet",
    "ZT=F": "ZT-F.parquet",
    "ZB=F": "ZB-F.parquet",
    "^FVX": "^FVX.parquet",
    "^TNX": "^TNX.parquet",
    "^TYX": "^TYX.parquet",
    "^IRX": "^IRX.parquet",
}
DEFAULT_OUT_DIR = Path("/tmp/scratchpad/rates_duration_fetch")
DEFAULT_START = "2005-01-01"

SOURCE = "yahoo_finance"
PRICE_FIELD = "Close"
ADJUSTED_VS_RAW = (
    "raw (auto_adjust=False; the upstream close is split-adjusted but not "
    "dividend-adjusted -- the same convention as src/data/yfinance_fetcher.py)"
)


class FetchError(RuntimeError):
    """Raised when the fetch cannot be completed as specified (fails closed)."""


def _guard_out_dir(out_dir: Path) -> Path:
    """Refuse to write inside the repository (the committed cache is sacred)."""
    resolved = out_dir.resolve()
    if resolved == REPO_ROOT or REPO_ROOT in resolved.parents:
        raise FetchError(
            f"refusing to write inside the repository: {resolved} "
            "(the committed cache is not rewritten by this tool)"
        )
    return resolved


def fetch_symbol(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Fetch one symbol and return the normalised OHLCV frame."""
    try:
        frame = yf.download(
            symbol,
            start=start,
            end=end,
            auto_adjust=False,
            progress=False,
            actions=False,
        )
    except Exception as exc:  # pragma: no cover - network failure path
        raise FetchError(f"{symbol}: upstream fetch failed: {exc}") from exc
    if frame is None or frame.empty:
        raise FetchError(f"{symbol}: no data returned")
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    frame = frame.sort_index()
    for column in ("Open", "High", "Low", "Close", "Volume"):
        if column not in frame.columns:
            raise FetchError(f"{symbol}: upstream frame has no {column} column")
    frame.index = pd.to_datetime(frame.index)
    if frame.index.tz is not None:
        frame.index = frame.index.tz_convert("UTC").tz_localize(None)
    frame = frame[~frame.index.duplicated(keep="last")]
    return frame


def describe(
    symbol: str, file_name: str, frame: pd.DataFrame, retrieval_date: str
) -> dict[str, Any]:
    close = frame["Close"].dropna()
    if close.empty:
        raise FetchError(f"{symbol}: no valid closes")
    return {
        "symbol": symbol,
        "file": file_name,
        "source": SOURCE,
        "retrieval_date_utc": retrieval_date,
        "price_field": PRICE_FIELD,
        "adjusted_vs_raw": ADJUSTED_VS_RAW,
        "frequency": "daily",
        "rows": len(frame),
        "close_rows": len(close),
        "first_date": str(close.index.min().date()),
        "last_date": str(close.index.max().date()),
        "first_close": float(close.iloc[0]),
        "last_close": float(close.iloc[-1]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default="")
    args = parser.parse_args(argv)

    out_dir = _guard_out_dir(Path(args.out_dir))
    out_dir.mkdir(parents=True, exist_ok=True)

    end = args.end or datetime.now(UTC).date().isoformat()
    retrieval_date = datetime.now(UTC).date().isoformat()

    provenance: list[dict[str, Any]] = []
    for symbol, file_name in SYMBOLS.items():
        frame = fetch_symbol(symbol, args.start, end)
        frame.to_parquet(out_dir / file_name)
        provenance.append(describe(symbol, file_name, frame, retrieval_date))
        print(
            f"  {symbol}: rows={len(frame)} "
            f"{provenance[-1]['first_date']}..{provenance[-1]['last_date']} "
            f"-> {out_dir / file_name}"
        )

    report = {
        "cycle": 954,
        "task": "rates_duration_data_gate_measurement",
        "retrieval_date_utc": retrieval_date,
        "source": SOURCE,
        "price_field": PRICE_FIELD,
        "adjusted_vs_raw": ADJUSTED_VS_RAW,
        "request_start": args.start,
        "request_end": end,
        "output_dir": str(out_dir),
        "symbols": {symbol: file_name for symbol, file_name in SYMBOLS.items()},
        "provenance": provenance,
    }
    report_path = out_dir / "rates_duration_fetch_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"provenance report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FetchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc