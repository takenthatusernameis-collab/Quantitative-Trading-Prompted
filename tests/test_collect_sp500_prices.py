"""Offline regression tests for research/collect_sp500_prices.py.

No network access: yfinance.download is stubbed with synthetic frames.
All writes go to tmp_path only; no data/raw, no state writes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.collect_sp500_prices as sp500

FIELDS = ("Open", "High", "Low", "Close", "Volume")


def _symbol_df(dates, close_base=100.0):
    index = pd.DatetimeIndex(
        [pd.Timestamp(d, tz="UTC") for d in dates], name="Date"
    )
    data = {
        f: [close_base + i * 0.5 if f != "Volume" else 1_000_000.0 + i * 1000.0
            for i in range(len(dates))]
        for f in FIELDS
    }
    return pd.DataFrame(data, index=index)


def _stub_download(symbol_frames):
    """Replace yfinance.download with a deterministic frame lookup."""

    def fake_download(symbol, start, end, progress=False, auto_adjust=False,
                      group_by="ticker"):
        return symbol_frames.get(symbol)

    return fake_download


# ----------------------------------------------------------------------
# _ensure_utc
# ----------------------------------------------------------------------
def test_ensure_utc_naive():
    naive = pd.DatetimeIndex(["2024-01-01 12:00"])
    out = sp500._ensure_utc(naive)
    assert str(out.tz) == "UTC"


def test_ensure_utc_aware():
    aware = pd.DatetimeIndex(["2024-01-01 12:00"]).tz_localize("America/New_York")
    out = sp500._ensure_utc(aware)
    assert str(out.tz) == "UTC"


def test_ensure_utc_list_input():
    out = sp500._ensure_utc(["2024-01-01"])
    assert isinstance(out, pd.DatetimeIndex)
    assert str(out.tz) == "UTC"


# ----------------------------------------------------------------------
# fetch_one
# ----------------------------------------------------------------------
def test_fetch_one_success(monkeypatch):
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"AAPL": _symbol_df(["2024-01-01", "2024-01-02"])}))
    df = sp500.fetch_one("AAPL", "2024-01-01", "2024-01-02")
    assert df is not None
    assert len(df) == 2
    assert list(df.columns) == list(FIELDS)
    assert str(df.index.tz) == "UTC"


def test_fetch_one_empty_returns_none(monkeypatch):
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"AAPL": pd.DataFrame()}))
    assert sp500.fetch_one("AAPL", "2024-01-01", "2024-01-02") is None


def test_fetch_one_none_returns_none(monkeypatch):
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"AAPL": None}))
    assert sp500.fetch_one("AAPL", "2024-01-01", "2024-01-02") is None


def test_fetch_one_multiindex_columns(monkeypatch):
    base = _symbol_df(["2024-01-01", "2024-01-02"])
    multi = base.copy()
    multi.columns = pd.MultiIndex.from_product([["AAPL"], list(FIELDS)])
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"AAPL": multi}))
    df = sp500.fetch_one("AAPL", "2024-01-01", "2024-01-02")
    assert df is not None
    assert list(df.columns) == list(FIELDS)


def test_fetch_one_missing_columns_filled(monkeypatch):
    raw = pd.DataFrame(
        {"open": [100.0, 101.0], "close": [100.0, 101.0]},
        index=pd.DatetimeIndex(["2024-01-01", "2024-01-02"], tz="UTC"),
    )
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"AAPL": raw}))
    df = sp500.fetch_one("AAPL", "2024-01-01", "2024-01-02")
    assert list(df.columns) == list(FIELDS)
    assert df["High"].isna().all()
    assert df["Volume"].isna().all()


# ----------------------------------------------------------------------
# build_universe
# ----------------------------------------------------------------------
def test_build_universe_aligns_calendar(monkeypatch):
    spy = _symbol_df(["2024-01-01", "2024-01-03"])  # Mon + Wed
    qqq = _symbol_df(["2024-01-02"])  # Tue only
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"SPY": spy, "QQQ": qqq}))
    df = sp500.build_universe(("SPY", "QQQ"), "2024-01-01", "2024-01-03")
    assert not df.empty
    assert [d.day for d in df.index] == [1, 2, 3]  # all weekdays
    # forward-fill: QQQ close on Wed comes from Tue value
    assert pd.notna(df.loc[pd.Timestamp("2024-01-03", tz="UTC"), ("Close", "QQQ")])


def test_build_universe_skips_failed_ticker(monkeypatch):
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2024-01-01"])}))
    df = sp500.build_universe(("SPY", "FAIL"), "2024-01-01", "2024-01-01")
    assert not df.empty
    assert ("Close", "SPY") in df.columns
    assert ("Close", "FAIL") not in df.columns


def test_build_universe_all_fail_empty(monkeypatch):
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"SPY": None, "QQQ": pd.DataFrame()}))
    df = sp500.build_universe(("SPY", "QQQ"), "2024-01-01", "2024-01-01")
    assert df.empty


# ----------------------------------------------------------------------
# validate_integrity
# ----------------------------------------------------------------------
def test_validate_integrity_basic():
    dates = pd.date_range("2024-01-01", periods=1500, freq="D", tz="UTC")
    df = pd.DataFrame(
        index=dates,
        columns=pd.MultiIndex.from_product([list(FIELDS), ("AAPL", "MSFT")]),
    )
    df[("Close", "AAPL")] = 100.0
    df[("Close", "MSFT")] = 200.0
    stats = sp500.validate_integrity(df, ("AAPL", "MSFT"))
    assert stats["AAPL"]["rows"] == 1500
    assert stats["AAPL"]["all_null"] is False
    assert stats["MSFT"]["rows"] == 1500


def test_validate_integrity_all_null():
    dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    df = pd.DataFrame(
        index=dates,
        columns=pd.MultiIndex.from_product([list(FIELDS), ("AAPL",)]),
    )
    stats = sp500.validate_integrity(df, ("AAPL",))
    assert stats["AAPL"]["rows"] == 0
    assert stats["AAPL"]["all_null"] is True


def test_validate_integrity_missing_ticker_column():
    dates = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    df = pd.DataFrame(
        index=dates,
        columns=pd.MultiIndex.from_product([list(FIELDS), ("AAPL",)]),
    )
    df[("Close", "AAPL")] = 100.0
    stats = sp500.validate_integrity(df, ("AAPL", "MISSING"))
    assert stats["MISSING"]["rows"] == 0
    assert stats["MISSING"]["all_null"] is True


# ----------------------------------------------------------------------
# sha256_file
# ----------------------------------------------------------------------
def test_sha256_file(tmp_path):
    p = tmp_path / "test.bin"
    p.write_bytes(b"hello world")
    digest = sp500.sha256_file(p)
    import hashlib
    assert digest == hashlib.sha256(b"hello world").hexdigest()


# ----------------------------------------------------------------------
# write_manifest
# ----------------------------------------------------------------------
def test_write_manifest_creates_files(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    dates = pd.date_range("2024-01-01", periods=1500, freq="D", tz="UTC")
    df = pd.DataFrame(
        index=dates,
        columns=pd.MultiIndex.from_product([list(FIELDS), ("AAPL",)]),
    )
    df[("Close", "AAPL")] = 100.0
    prices_path = raw_dir / "prices.parquet"
    df.to_parquet(prices_path)

    manifest = sp500.write_manifest(
        {"rows": 1500, "columns": 5, "start": "2024-01-01", "end": "2024-06-27"},
        raw_dir, prices_path, ("AAPL",),
    )
    assert (raw_dir / "manifest.json").exists()
    assert manifest["ticker_count"] == 1
    assert "prices_sha256" in manifest
    assert "manifest_sha256" in manifest
    assert "integrity" in manifest
    assert manifest["integrity"]["AAPL"]["rows"] == 1500


# ----------------------------------------------------------------------
# collect end-to-end (offline, stubbed)
# ----------------------------------------------------------------------
def test_collect_offline(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    spy = _symbol_df(["2024-01-01", "2024-01-02", "2024-01-03"])
    qqq = _symbol_df(["2024-01-01", "2024-01-02", "2024-01-03"])
    monkeypatch.setattr(sp500.yf, "download",
                        _stub_download({"SPY": spy, "QQQ": qqq}))
    manifest = sp500.collect(
        tickers=("SPY", "QQQ"),
        start="2024-01-01",
        end="2024-01-03",
        raw_dir=raw_dir,
    )
    assert (raw_dir / "prices.parquet").exists()
    assert (raw_dir / "manifest.json").exists()
    assert manifest["ticker_count"] == 2
    assert manifest["rows"] == 3


# ----------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------
def test_constants():
    assert sp500.DEFAULT_START == "1990-01-01"
    assert sp500.DEFAULT_END == "2024-12-31"
    assert len(sp500.DEFAULT_TICKERS) >= 40
    assert sp500.MAX_DOWNLOAD_RETRIES == 3
