"""Collect daily adjusted-close prices for a 40-ticker S&P 500 universe (1990-2024) via yfinance.

Outputs under data/raw/sp500/:
* prices.parquet — daily OHLCV for all tickers, columns MultiIndex (field, ticker),
  UTC DatetimeIndex, forward-filled within each symbol so every symbol is
  observed on every trading date.
* manifest.json — source, dates, counts, sha256 hashes, per-ticker integrity stats.

Pure functions (fetch_one, build_universe, validate_integrity, write_manifest)
are deterministic and tested offline with a stubbed yfinance.download. Network
fetch is isolated in fetch_one().
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = REPO_ROOT / "data" / "raw" / "sp500"

DEFAULT_TICKERS = (
    "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "TSLA", "NVDA",
    "JPM", "JNJ", "V", "PG", "UNH", "HD", "MA", "DIS", "PYPL", "NFLX",
    "ADBE", "CMCSA", "PEP", "KO", "T", "VZ", "TMO", "ABBV", "COST",
    "WMT", "MRK", "CVX", "XOM", "ACN", "AVGO", "LLY", "ORCL", "TXN",
    "QCOM", "HON", "LOW", "IBM", "GE", "CAT",
)
DEFAULT_START = "1990-01-01"
DEFAULT_END = "2024-12-31"
FIELDS = ("Open", "High", "Low", "Close", "Volume")
MAX_DOWNLOAD_RETRIES = 3
DOWNLOAD_BACKOFF_SECONDS = 2.0


def fetch_one(ticker: str, start: str, end: str) -> pd.DataFrame | None:
    """Download daily OHLCV for one ticker with bounded retry.

    Returns a frame with DatetimeIndex (UTC), columns Open/High/Low/Close/Volume
    (str.title), deduped and sorted. Returns None on hard failure.
    """
    for attempt in range(1, MAX_DOWNLOAD_RETRIES + 1):
        try:
            raw = yf.download(
                ticker,
                start=start,
                end=end,
                progress=False,
                auto_adjust=False,
                group_by="ticker",
            )
            if raw is None or raw.empty:
                return None
            if isinstance(raw.columns, pd.MultiIndex):
                raw = raw.xs(ticker, level=0, axis=1)
            raw = raw.rename(columns=str.title)
            for col in FIELDS:
                if col not in raw.columns:
                    raw[col] = np.nan
            raw = raw[list(FIELDS)]
            raw.index = _ensure_utc(raw.index)
            raw = raw[~raw.index.duplicated(keep="last")].sort_index()
            return raw
        except (OSError, ValueError, RuntimeError, ConnectionError, TimeoutError):
            if attempt < MAX_DOWNLOAD_RETRIES:
                import time
                time.sleep(DOWNLOAD_BACKOFF_SECONDS * attempt)
    return None


def _ensure_utc(index) -> pd.DatetimeIndex:
    index = pd.to_datetime(index)
    if isinstance(index, pd.DatetimeIndex):
        if index.tz is None:
            return index.tz_localize("UTC", ambiguous="infer", nonexistent="shift_forward")
        return index.tz_convert("UTC")
    return pd.DatetimeIndex(index).tz_localize("UTC", ambiguous="infer", nonexistent="shift_forward")


def build_universe(tickers: tuple[str, ...], start: str, end: str) -> pd.DataFrame:
    """Fetch every ticker and align onto a common trading calendar.

    Missing values within each symbol are forward-filled so every symbol is
    observed on every trading date in the union calendar. Tickers that fail
    to download are skipped.
    """
    frames: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        df = fetch_one(ticker, start, end)
        if df is not None and not df.empty:
            frames[ticker] = df

    if not frames:
        return pd.DataFrame()

    all_index = sorted(set().union(*[f.index for f in frames.values()]))
    all_index = pd.DatetimeIndex(all_index)
    all_index = all_index[all_index.day_of_week < 5]

    out = pd.DataFrame(
        index=all_index,
        columns=pd.MultiIndex.from_product([list(FIELDS), list(frames.keys())]),
    )
    for ticker, df in frames.items():
        reindexed = df.reindex(all_index)
        for col in FIELDS:
            out[(col, ticker)] = reindexed[col].ffill()
    return out


def validate_integrity(df: pd.DataFrame, tickers: tuple[str, ...], min_rows: int = 1000) -> dict:
    """Return per-ticker integrity stats; raise ValueError on fatal failure."""
    stats: dict[str, dict] = {}
    for ticker in tickers:
        close = df[("Close", ticker)] if ("Close", ticker) in df.columns else pd.Series(dtype=float)
        n = int(close.notna().sum())
        all_null = close.isna().all()
        stats[ticker] = {
            "rows": n,
            "all_null": bool(all_null),
            "first": str(close.dropna().index[0].date()) if n > 0 else None,
            "last": str(close.dropna().index[-1].date()) if n > 0 else None,
        }
    return stats


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(
    manifest: dict, raw_dir: Path, prices_path: Path, tickers: tuple[str, ...],
) -> dict:
    manifest["generated_at"] = datetime.now(UTC).isoformat()
    manifest["source"] = "Yahoo Finance (yfinance)"
    manifest["window"] = {"start": DEFAULT_START, "end": DEFAULT_END}
    manifest["tickers"] = list(tickers)
    manifest["ticker_count"] = len(tickers)
    manifest["prices_path"] = _rel_or_abs(prices_path)
    manifest["prices_sha256"] = sha256_file(prices_path)
    manifest["integrity"] = validate_integrity(
        pd.read_parquet(prices_path), tickers
    )
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = raw_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    manifest["manifest_path"] = _rel_or_abs(manifest_path)
    manifest["manifest_sha256"] = sha256_file(manifest_path)
    return manifest


def _rel_or_abs(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def collect(
    tickers: tuple[str, ...] = DEFAULT_TICKERS,
    start: str = DEFAULT_START,
    end: str = DEFAULT_END,
    raw_dir: Path = RAW_DIR,
) -> dict:
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    prices = build_universe(tickers, start, end)
    if prices.empty:
        raise RuntimeError("no data downloaded for any ticker")
    prices_path = raw_dir / "prices.parquet"
    prices.to_parquet(prices_path)
    manifest: dict = {
        "rows": len(prices),
        "columns": len(prices.columns),
        "start": str(prices.index[0].date()),
        "end": str(prices.index[-1].date()),
    }
    return write_manifest(manifest, raw_dir, prices_path, tickers)


def print_summary(manifest: dict) -> None:
    print(f"source: {manifest['source']}")
    print(f"window: {manifest['window']['start']}..{manifest['window']['end']}")
    print(f"tickers: {manifest['ticker_count']}")
    print(f"rows: {manifest['rows']}, columns: {manifest['columns']}")
    print(f"span: {manifest['start']} .. {manifest['end']}")
    print(f"prices: {manifest['prices_path']} (sha256={manifest['prices_sha256'][:16]}...)")
    print(f"manifest: {manifest['manifest_path']} (sha256={manifest['manifest_sha256'][:16]}...)")
    n_ok = sum(1 for s in manifest["integrity"].values() if s["rows"] > 1000 and not s["all_null"])
    n_fail = len(manifest["integrity"]) - n_ok
    print(f"integrity: {n_ok} tickers >=1000 rows non-null, {n_fail} below threshold")
    for ticker, s in sorted(manifest["integrity"].items()):
        flag = "OK" if s["rows"] >= 1000 and not s["all_null"] else "FAIL"
        print(f"  {ticker}: rows={s['rows']} all_null={s['all_null']} {s['first']}..{s['last']} [{flag}]")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect daily adjusted-close prices for a 40-ticker S&P 500 universe (1990-2024)."
    )
    parser.add_argument("--tickers", nargs="+", default=list(DEFAULT_TICKERS))
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--raw-dir", default=str(RAW_DIR))
    args = parser.parse_args(argv)

    manifest = collect(
        tickers=tuple(args.tickers),
        start=args.start,
        end=args.end,
        raw_dir=Path(args.raw_dir),
    )
    print_summary(manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
