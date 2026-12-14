"""Offline tests for the canonical raw-cache append-only guard.

The guard (Cycle 866) exists because ``YFinanceFetcher._save_cached`` previously
wrote the downloaded window straight to ``data/raw/<symbol>.parquet``, so any
``force=True`` fetch with ``raw_dir=None`` could silently truncate committed
history (the SPY.parquet regression recorded in Cycle 865).

No network access is required: ``yfinance.download`` is stubbed with synthetic
frames, and writes are directed at a temporary raw dir.
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path
from urllib.error import URLError

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import src.data.yfinance_fetcher as yf_mod

FIELDS = ("Open", "High", "Low", "Close", "Volume")


def _symbol_df(dates):
    index = pd.DatetimeIndex(
        [pd.Timestamp(d, tz="UTC") for d in dates], name="Date"
    )
    data = {f: [100.0 if f != "Volume" else 1_000_000.0] * len(dates) for f in FIELDS}
    return pd.DataFrame(data, index=index)


def _stub_download(symbol_frames: dict[str, pd.DataFrame]):
    """Replace yfinance.download with a deterministic frame lookup."""

    def fake_download(symbol, start, end, progress=False, auto_adjust=False,
                      group_by="ticker"):
        return symbol_frames.get(symbol)

    return fake_download


def test_save_cached_allows_append_when_download_reaches_further(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    # committed history ends 2026-10-16
    _symbol_df(["2026-10-16"]).to_parquet(raw_dir / "SPY.parquet")

    monkeypatch.setattr(yf_mod.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2026-10-16", "2026-10-19"])}))
    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-20", raw_dir=str(raw_dir), append_only=True
    )
    fetcher.fetch(force=True)

    after = pd.read_parquet(raw_dir / "SPY.parquet")
    assert len(after) == 2
    assert pd.Timestamp(after.index.max()).strftime("%Y-%m-%d") == "2026-10-19"


def test_save_cached_refuses_truncating_download(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    # committed history ends 2026-10-22 (as in the real cache)
    _symbol_df(["2026-10-01", "2026-10-22"]).to_parquet(raw_dir / "SPY.parquet")
    before = (raw_dir / "SPY.parquet").read_bytes()

    # The provider returns a window that ends BEFORE the committed history:
    # this is exactly the partial-window overwrite that truncated SPY.parquet
    # in Cycle 865 (17 rows, 2026-10-01 -> 2026-10-23, vs 8,491 committed).
    monkeypatch.setattr(yf_mod.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2026-10-01", "2026-10-15"])}))
    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-15", raw_dir=str(raw_dir), append_only=True
    )
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        fetcher.fetch(force=True)

    # nothing was written
    assert (raw_dir / "SPY.parquet").read_bytes() == before


def test_save_cached_append_only_can_be_disabled(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    _symbol_df(["2026-10-01", "2026-10-22"]).to_parquet(raw_dir / "SPY.parquet")

    monkeypatch.setattr(yf_mod.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2026-10-01", "2026-10-23"])}))
    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-23", raw_dir=str(raw_dir),
        append_only=False,
    )
    # must not raise: the guard is opt-out, not opt-in
    fetcher.fetch(force=True)
    after = pd.read_parquet(raw_dir / "SPY.parquet")
    assert pd.Timestamp(after.index.max()).strftime("%Y-%m-%d") == "2026-10-23"


def test_save_cached_allows_write_when_no_committed_cache(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    monkeypatch.setattr(yf_mod.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2026-10-01", "2026-10-23"])}))
    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-23", raw_dir=str(raw_dir), append_only=True
    )
    fetcher.fetch(force=True)
    after = pd.read_parquet(raw_dir / "SPY.parquet")
    assert len(after) == 2


def test_fetch_universe_default_is_append_only(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    _symbol_df(["2026-10-01", "2026-10-22"]).to_parquet(raw_dir / "SPY.parquet")

    # Provider returns a window ending before the committed history end.
    monkeypatch.setattr(yf_mod.yf, "download",
                        _stub_download({"SPY": _symbol_df(["2026-10-01", "2026-10-15"])}))
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        yf_mod.fetch_universe(["SPY"], "2026-10-01", "2026-10-15",
                              raw_dir=str(raw_dir), force=True)


# ---------------------------------------------------------------------------
# Retry on transient provider errors (Cycle 1148).  The fetcher previously
# called yfinance.download once and let any HTTPError/URLError propagate as an
# unhandled exception that aborted the whole extension run.  A bounded retry
# converts a transient outage into a clean failure.
# ---------------------------------------------------------------------------

def _make_transient_error_factory(errors, sleep=0.0):
    """Return a download stub that raises ``errors`` in sequence.

    ``sleep`` is patched onto ``time.sleep`` so the tests do not actually wait.
    Entries in ``errors`` that are exception instances are raised; any other
    entry (typically a DataFrame) is returned verbatim.  Once ``errors`` are
    exhausted the stub returns a valid frame.
    """
    calls = {"n": 0, "sleeps": []}
    good_frame = _symbol_df(["2026-10-01", "2026-10-22"])

    def fake_download(symbol, start, end, progress=False, auto_adjust=False,
                      group_by="ticker"):
        i = calls["n"]
        calls["n"] += 1
        if i < len(errors):
            item = errors[i]
            if isinstance(item, BaseException):
                raise item
            return item
        return good_frame

    def fake_sleep(seconds):
        calls["sleeps"].append(seconds)

    return fake_download, fake_sleep, calls


def test_download_retries_transient_error_then_succeeds(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    from urllib.error import HTTPError

    err = HTTPError("http://x", 429, "Too Many Requests", {}, None)
    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [err, err, _symbol_df(["2026-10-01", "2026-10-22"])]
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)

    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-22", raw_dir=str(raw_dir), append_only=False
    )
    df = fetcher.fetch(force=True)

    assert calls["n"] == 3
    assert calls["sleeps"] == [yf_mod.DOWNLOAD_BACKOFF_SECONDS * 1,
                               yf_mod.DOWNLOAD_BACKOFF_SECONDS * 2]
    assert len(df) == 2


def test_download_raises_after_max_retries(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    from urllib.error import HTTPError

    err = HTTPError("http://x", 429, "Too Many Requests", {}, None)
    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [err] * yf_mod.MAX_DOWNLOAD_RETRIES
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)

    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-22", raw_dir=str(raw_dir), append_only=False
    )
    with pytest.raises(RuntimeError, match="failed after 3 attempts"):
        fetcher.fetch(force=True)

    assert calls["n"] == yf_mod.MAX_DOWNLOAD_RETRIES
    assert len(calls["sleeps"]) == yf_mod.MAX_DOWNLOAD_RETRIES - 1
    # nothing was written to the cache
    assert not (raw_dir / "SPY.parquet").exists()


def test_download_does_not_retry_non_retryable_error(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [ValueError("bad data")]
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)

    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-22", raw_dir=str(raw_dir), append_only=False
    )
    with pytest.raises(ValueError, match="bad data"):
        fetcher.fetch(force=True)

    assert calls["n"] == 1
    assert calls["sleeps"] == []
    assert not (raw_dir / "SPY.parquet").exists()


def test_download_retries_urlerror(monkeypatch, tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()

    err = URLError("connection refused")
    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [err, _symbol_df(["2026-10-01", "2026-10-22"])]
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)

    fetcher = yf_mod.YFinanceFetcher(
        ["SPY"], "2026-10-01", "2026-10-22", raw_dir=str(raw_dir), append_only=False
    )
    df = fetcher.fetch(force=True)
    assert calls["n"] == 2
    assert len(df) == 2


# ---------------------------------------------------------------------------
# Extended synthetic coverage (session 16): constructor/settings seams,
# cache load/save branches, download normalization, alignment, and the
# remaining retryable-error paths.  All writes go to tmp_path only.
# ---------------------------------------------------------------------------

def _fetcher(tmp_path, **kwargs):
    kwargs.setdefault("raw_dir", str(tmp_path / "raw"))
    kwargs.setdefault("append_only", False)
    return yf_mod.YFinanceFetcher(["SPY"], "2026-10-01", "2026-10-22", **kwargs)


def test_retry_constants_pinned():
    from urllib.error import HTTPError

    assert yf_mod.MAX_DOWNLOAD_RETRIES == 3
    assert yf_mod.DOWNLOAD_BACKOFF_SECONDS == 2.0
    assert yf_mod.RETRYABLE_ERRORS == (HTTPError, URLError, ConnectionError)


def test_load_settings_tmp_roundtrip_and_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(yf_mod, "_project_root", lambda: tmp_path)
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "settings.yaml").write_text("data:\n  raw_dir: somewhere/raw\n")
    assert yf_mod.load_settings() == {"data": {"raw_dir": "somewhere/raw"}}
    (cfg / "settings.yaml").write_text("")
    assert yf_mod.load_settings() == {}


def test_project_root_is_repo_root():
    root = yf_mod._project_root()
    assert (root / "config" / "settings.yaml").exists()
    assert (root / "src" / "data" / "yfinance_fetcher.py").exists()


def test_ensure_utc_naive_aware_and_list_input():
    naive = pd.DatetimeIndex(["2026-10-01 12:00"])
    out = yf_mod._ensure_utc(naive)
    assert str(out.tz) == "UTC"
    assert out[0].hour == 12
    aware = pd.DatetimeIndex(["2026-10-01 12:00"]).tz_localize("America/New_York")
    out2 = yf_mod._ensure_utc(aware)
    assert str(out2.tz) == "UTC"
    assert out2[0].hour == 16  # EDT is UTC-4 in October
    out3 = yf_mod._ensure_utc(["2026-10-01"])
    assert isinstance(out3, pd.DatetimeIndex)
    assert str(out3.tz) == "UTC"


def test_init_defaults_symbols_copy_and_raw_dir_from_settings(tmp_path, monkeypatch):
    target = tmp_path / "cfgraw"
    monkeypatch.setattr(yf_mod, "load_settings", lambda: {"data": {"raw_dir": str(target)}})
    symbols = ["SPY", "QQQ"]
    fetcher = yf_mod.YFinanceFetcher(symbols, "2026-10-01")
    symbols.append("IWM")
    assert fetcher.symbols == ["SPY", "QQQ"]
    assert fetcher.append_only is True
    assert fetcher.raw_dir == target
    assert target.is_dir()
    assert len(fetcher.end_date) == 10 and fetcher.end_date[4] == "-"


def test_init_explicit_end_date_and_missing_data_section(tmp_path, monkeypatch):
    monkeypatch.setattr(yf_mod, "load_settings", dict)
    fetcher = yf_mod.YFinanceFetcher(
        ("SPY",), "2026-10-01", end_date="2026-10-22", raw_dir=str(tmp_path / "r")
    )
    assert fetcher.end_date == "2026-10-22"
    assert fetcher.symbols == ["SPY"]
    assert fetcher.start_date == "2026-10-01"


def test_cache_path_sanitizes_symbol(tmp_path):
    fetcher = _fetcher(tmp_path)
    assert fetcher._cache_path("BRK/B") == tmp_path / "raw" / "BRK-B.parquet"
    assert fetcher._cache_path("A=B") == tmp_path / "raw" / "A-B.parquet"
    assert fetcher._cache_path("SPY") == tmp_path / "raw" / "SPY.parquet"


def test_load_cached_missing_corrupt_empty_and_naive_tz(tmp_path):
    fetcher = _fetcher(tmp_path)
    assert fetcher._load_cached("SPY") is None
    (fetcher._cache_path("SPY")).write_bytes(b"not parquet")
    assert fetcher._load_cached("SPY") is None
    pd.DataFrame({"Close": []}).to_parquet(fetcher._cache_path("SPY"))
    assert fetcher._load_cached("SPY") is None
    naive = _symbol_df(["2026-10-02", "2026-10-01"]).tz_localize(None)
    naive.to_parquet(fetcher._cache_path("SPY"))
    loaded = fetcher._load_cached("SPY")
    assert str(loaded.index.tz) == "UTC"
    assert [d.day for d in loaded.index] == [1, 2]


def test_fetch_symbol_cache_hit_skips_download_and_force_redownloads(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    _symbol_df(["2026-10-01"]).to_parquet(fetcher._cache_path("SPY"))
    calls = {"n": 0}

    def fake_download(symbol, start, end, progress=False, auto_adjust=False, group_by="ticker"):
        calls["n"] += 1
        return _symbol_df(["2026-10-01", "2026-10-22"])

    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    cached = fetcher.fetch_symbol("SPY")
    assert len(cached) == 1
    assert calls["n"] == 0
    fresh = fetcher.fetch_symbol("SPY", force=True)
    assert len(fresh) == 2
    assert calls["n"] == 1


def test_fetch_and_fetch_symbol_raise_on_none_or_empty_download(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    for bad in (None, pd.DataFrame()):
        monkeypatch.setattr(yf_mod.yf, "download", _stub_download({"SPY": bad}))
        with pytest.raises(RuntimeError, match="No data returned for SPY"):
            fetcher.fetch_symbol("SPY", force=True)
        with pytest.raises(RuntimeError, match="No data returned for SPY"):
            fetcher.fetch(force=True)


def test_download_once_normalizes_columns_dedupes_and_sorts(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    index = pd.DatetimeIndex(
        ["2026-10-02", "2026-10-01", "2026-10-01"], tz="UTC"
    )
    raw = pd.DataFrame(
        {"open": [102.0, 100.0, 101.0], "close": [102.0, 100.0, 101.0],
         "adjclose": [9.0, 9.0, 9.0]},
        index=index,
    )
    monkeypatch.setattr(yf_mod.yf, "download", _stub_download({"SPY": raw}))
    out = fetcher._download_once("SPY")
    assert list(out.columns) == list(FIELDS)
    assert [d.day for d in out.index] == [1, 2]
    assert out.loc[out.index[0], "Close"] == 101.0  # duplicate keeps last
    assert out["High"].isna().all() and out["Volume"].isna().all()


def test_download_once_multiindex_and_empty_returns_none(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    base = _symbol_df(["2026-10-01"])
    multi = base.copy()
    multi.columns = pd.MultiIndex.from_product([["SPY"], list(FIELDS)])
    monkeypatch.setattr(yf_mod.yf, "download", _stub_download({"SPY": multi}))
    out = fetcher._download_once("SPY")
    assert list(out.columns) == list(FIELDS)
    assert out.iloc[0]["Close"] == 100.0
    monkeypatch.setattr(yf_mod.yf, "download", _stub_download({"SPY": None}))
    assert fetcher._download_once("SPY") is None
    monkeypatch.setattr(yf_mod.yf, "download", _stub_download({"SPY": pd.DataFrame()}))
    assert fetcher._download_once("SPY") is None


def test_download_retries_connection_error(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [ConnectionError("reset"), _symbol_df(["2026-10-01", "2026-10-22"])]
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)
    df = fetcher.fetch(force=True)
    assert calls["n"] == 2
    assert calls["sleeps"] == [yf_mod.DOWNLOAD_BACKOFF_SECONDS]
    assert len(df) == 2


def test_download_exhaustion_chains_cause(tmp_path, monkeypatch):
    fetcher = _fetcher(tmp_path)
    fake_download, fake_sleep, calls = _make_transient_error_factory(
        [URLError("down")] * yf_mod.MAX_DOWNLOAD_RETRIES
    )
    monkeypatch.setattr(yf_mod.yf, "download", fake_download)
    monkeypatch.setattr(yf_mod.time, "sleep", fake_sleep)
    with pytest.raises(RuntimeError, match="failed after 3 attempts") as excinfo:
        fetcher.fetch(force=True)
    assert isinstance(excinfo.value.__cause__, URLError)
    assert calls["n"] == yf_mod.MAX_DOWNLOAD_RETRIES


def test_save_cached_equal_end_allowed_and_corrupt_committed_allowed(tmp_path):
    fetcher = _fetcher(tmp_path, append_only=True)
    path = fetcher._cache_path("SPY")
    _symbol_df(["2026-10-22"]).to_parquet(path)
    # Equal end date is not a truncation (guard fires only on strictly <).
    replacement = _symbol_df(["2026-10-22"])
    replacement.loc[replacement.index[0], "Close"] = 555.0
    fetcher._save_cached("SPY", replacement)
    assert pd.read_parquet(path).iloc[0]["Close"] == 555.0
    # Corrupt committed cache -> committed_max is None -> overwrite allowed.
    path.write_bytes(b"garbage")
    fetcher._save_cached("SPY", _symbol_df(["2026-10-01"]))
    assert len(pd.read_parquet(path)) == 1


def test_align_empty_weekday_filter_and_ffill():
    assert yf_mod.YFinanceFetcher._align({}).empty
    spy = _symbol_df(["2026-10-01", "2026-10-03"])  # Thu + Sat
    spy.loc[spy.index[0], "Close"] = 100.0
    spy.loc[spy.index[1], "Close"] = 999.0
    qqq = _symbol_df(["2026-10-02"])  # Fri only
    qqq.loc[qqq.index[0], "Close"] = 200.0
    out = yf_mod.YFinanceFetcher._align({"SPY": spy, "QQQ": qqq})
    assert [d.day for d in out.index] == [1, 2]  # Saturday dropped
    assert list(out.columns)[:2] == [("Open", "SPY"), ("Open", "QQQ")]
    fri = pd.Timestamp("2026-10-02", tz="UTC")
    assert out.loc[fri, ("Close", "SPY")] == 100.0  # forward-filled
    assert out.loc[fri, ("Close", "QQQ")] == 200.0
    thu = pd.Timestamp("2026-10-01", tz="UTC")
    assert pd.isna(out.loc[thu, ("Close", "QQQ")])


def test_public_signature_defaults_are_append_only():
    fetch_sig = inspect.signature(yf_mod.fetch_universe)
    assert fetch_sig.parameters["append_only"].default is True
    assert fetch_sig.parameters["force"].default is False
    assert fetch_sig.parameters["end_date"].default is None
    assert fetch_sig.parameters["raw_dir"].default is None
    init_sig = inspect.signature(yf_mod.YFinanceFetcher.__init__)
    assert init_sig.parameters["append_only"].default is True
    assert init_sig.parameters["end_date"].default is None
    assert init_sig.parameters["raw_dir"].default is None
    fetch_method_sig = inspect.signature(yf_mod.YFinanceFetcher.fetch)
    assert fetch_method_sig.parameters["force"].default is False