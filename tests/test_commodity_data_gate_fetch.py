"""First unit coverage for research/commodity_data_gate_fetch.py.

That module is the Cycle-949 scratch-only upstream fetch half of the
commodity data gate (the measurement is ``commodity_data_gate_001``). It
previously had no direct test coverage: ``test_commodity_data_gate_001``
only string-pins that ``_guard_out_dir`` exists in the source. These tests
pin, on synthetic frames only (``yf.download`` monkeypatched, ``main``
writes only under ``tmp_path``):

- frozen constants (universe, scratch default, start, source/price field,
  ``auto_adjust=False`` provenance wording) and ``FetchError`` subclassing;
- ``_guard_out_dir`` fail-closed refusal inside the repository (root and
  subdirectories) and acceptance outside it;
- ``fetch_symbol`` normalisation: empty/``None`` fail-closed, download call
  contract, MultiIndex ``xs``, title-cased columns with missing OHLCV
  filled NaN in canonical order, UTC localisation/conversion, duplicate
  keep-last, sorting, and NaN-Close rows dropped;
- ``describe`` provenance closed form and its no-close fail-closed branch;
- ``main`` end-to-end on a monkeypatched ``fetch_symbol`` (parquets +
  JSON report contract), default-end fallback, in-repo refusal before any
  write, and propagation of a fetch failure.

No network, no canonical cache/state read, no ``data/raw`` access.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import commodity_data_gate_fetch as mod


def _frame(rows) -> pd.DataFrame:
    idx = pd.to_datetime([r[0] for r in rows])
    return pd.DataFrame(
        {
            "open": [r[1] for r in rows],
            "high": [r[2] for r in rows],
            "low": [r[3] for r in rows],
            "close": [r[4] for r in rows],
            "volume": [r[5] for r in rows],
        },
        index=idx,
    )


def _synthetic_frame(symbol="DBC") -> pd.DataFrame:
    idx = pd.to_datetime(["2024-06-03", "2024-06-04"]).tz_localize("UTC")
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [10.5, 11.5],
            "Low": [9.5, 10.5],
            "Close": [10.25, 11.25],
            "Volume": [100.0, 200.0],
        },
        index=idx,
    )


def test_frozen_constants_and_error_type() -> None:
    assert mod.SYMBOLS == ("DBC", "BNO", "UNG", "GLD")
    assert mod.DEFAULT_OUT_DIR == Path("/tmp/scratchpad/commodity_fetch")
    assert not mod.DEFAULT_OUT_DIR.resolve().is_relative_to(mod.REPO_ROOT)
    assert mod.DEFAULT_START == "2000-01-01"
    assert mod.SOURCE == "yahoo_finance"
    assert mod.PRICE_FIELD == "Close"
    assert "auto_adjust=False" in mod.ADJUSTED_VS_RAW
    assert "src/data/yfinance_fetcher.py" in mod.ADJUSTED_VS_RAW
    assert issubclass(mod.FetchError, RuntimeError)


def test_guard_out_dir_refuses_repo_root_and_subdirs() -> None:
    with pytest.raises(mod.FetchError, match="refusing to write inside"):
        mod._guard_out_dir(mod.REPO_ROOT)
    with pytest.raises(mod.FetchError, match="refusing to write inside"):
        mod._guard_out_dir(mod.REPO_ROOT / "data" / "raw")


def test_guard_out_dir_accepts_outside_repo(tmp_path) -> None:
    resolved = mod._guard_out_dir(tmp_path / "scratch")
    assert resolved == (tmp_path / "scratch").resolve()
    assert mod.REPO_ROOT not in resolved.parents


def test_fetch_symbol_rejects_none_and_empty(monkeypatch) -> None:
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: None)
    with pytest.raises(mod.FetchError, match="no data returned for DBC"):
        mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")

    monkeypatch.setattr(
        mod.yf, "download", lambda *a, **k: pd.DataFrame(columns=["close"])
    )
    with pytest.raises(mod.FetchError, match="no data returned for BNO"):
        mod.fetch_symbol("BNO", "2000-01-01", "2024-06-10")


def test_fetch_symbol_normalises_frame_and_call_contract(monkeypatch) -> None:
    calls = {}

    def fake_download(symbol, **kwargs):
        calls["symbol"] = symbol
        calls["kwargs"] = kwargs
        # Unsorted, one duplicate (keep-last wins), one NaN close (dropped).
        return _frame(
            [
                ("2024-06-04", 11.0, 11.5, 10.5, 11.25, 200.0),
                ("2024-06-03", 10.0, 10.5, 9.5, 10.0, 100.0),
                ("2024-06-03", 10.0, 10.6, 9.4, 10.25, 150.0),
                ("2024-06-05", 12.0, 12.5, 11.5, float("nan"), 300.0),
            ]
        )

    monkeypatch.setattr(mod.yf, "download", fake_download)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")

    assert calls["symbol"] == "DBC"
    assert calls["kwargs"] == {
        "start": "2000-01-01",
        "end": "2024-06-10",
        "progress": False,
        "auto_adjust": False,
        "group_by": "ticker",
    }
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert [str(d.date()) for d in out.index] == ["2024-06-03", "2024-06-04"]
    assert out.index.tz is not None and str(out.index.tz) == "UTC"
    assert out["Close"].tolist() == [10.25, 11.25]
    assert out["Volume"].tolist() == [150.0, 200.0]


def test_fetch_symbol_fills_missing_columns_and_multiindex(monkeypatch) -> None:
    idx = pd.to_datetime(["2024-06-03"])
    flat = pd.DataFrame({"close": [42.0]}, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: flat)
    out = mod.fetch_symbol("GLD", "2000-01-01", "2024-06-10")
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert out["Close"].tolist() == [42.0]
    assert pd.isna(out["Open"].iloc[0])
    assert pd.isna(out["Volume"].iloc[0])

    multi = pd.MultiIndex.from_product(
        [["UNG"], ["open", "high", "low", "close", "volume"]]
    )
    mframe = pd.DataFrame([[1.0, 2.0, 0.5, 1.5, 10.0]], columns=multi, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: mframe)
    out2 = mod.fetch_symbol("UNG", "2000-01-01", "2024-06-10")
    assert out2["Close"].tolist() == [1.5]
    assert out2["Volume"].tolist() == [10.0]


def test_fetch_symbol_converts_tz_aware_index_to_utc(monkeypatch) -> None:
    idx = pd.DatetimeIndex(["2024-06-03 00:00"], tz="America/New_York")
    frame = pd.DataFrame({"close": [7.0]}, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: frame)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    # June in New York is EDT (UTC-4): local midnight is 04:00 UTC same day.
    assert out.index[0] == pd.Timestamp("2024-06-03 04:00", tz="UTC")


def test_describe_closed_form_and_no_close_fail_closed() -> None:
    frame = _synthetic_frame()
    frame.loc[frame.index[0], "Close"] = float("nan")
    # rows counts every frame row; close_* counts only non-NaN closes, and
    # first_close is the first non-NaN close (iloc[0] of the dropped series).
    rec = mod.describe("DBC", frame, "2024-06-10")
    assert rec == {
        "symbol": "DBC",
        "status": "OK",
        "source": "yahoo_finance",
        "retrieval_date_utc": "2024-06-10",
        "price_field": "Close",
        "adjusted_vs_raw": mod.ADJUSTED_VS_RAW,
        "frequency": "daily",
        "rows": 2,
        "close_rows": 1,
        "first_date": "2024-06-04",
        "last_date": "2024-06-04",
        "first_close": 11.25,
        "last_close": 11.25,
    }

    bad = _synthetic_frame()
    bad["Close"] = float("nan")
    with pytest.raises(mod.FetchError, match="carries no close"):
        mod.describe("BNO", bad, "2024-06-10")


def test_main_writes_parquets_and_report(monkeypatch, tmp_path) -> None:
    seen = []

    def fake_fetch(symbol, start, end):
        seen.append((symbol, start, end))
        assert start == "2001-01-01"
        assert end == "2024-06-10"
        return _synthetic_frame(symbol)

    monkeypatch.setattr(mod, "fetch_symbol", fake_fetch)
    out_dir = tmp_path / "fetch-out"
    assert mod.main(["--out-dir", str(out_dir), "--start", "2001-01-01",
                     "--end", "2024-06-10"]) == 0
    assert [s for s, _, _ in seen] == list(mod.SYMBOLS)
    for symbol in mod.SYMBOLS:
        written = pd.read_parquet(out_dir / f"{symbol}.parquet")
        assert written["Close"].tolist() == [10.25, 11.25]

    report = json.loads((out_dir / "commodity_fetch_report.json").read_text())
    assert report["cycle"] == 949
    assert report["task"] == "commodity_data_gate_measurement"
    assert report["source"] == mod.SOURCE
    assert report["price_field"] == mod.PRICE_FIELD
    assert report["request_start"] == "2001-01-01"
    assert report["request_end"] == "2024-06-10"
    assert report["output_dir"] == str(out_dir.resolve())
    assert report["symbols"] == list(mod.SYMBOLS)
    assert [p["symbol"] for p in report["provenance"]] == list(mod.SYMBOLS)
    assert all(p["retrieval_date_utc"] == report["retrieval_date_utc"]
               for p in report["provenance"])
    assert all(p["rows"] == 2 and p["first_close"] == 10.25
               for p in report["provenance"])


def test_main_default_end_is_today_utc(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        mod, "fetch_symbol", lambda s, start, end: _synthetic_frame(s)
    )
    before = datetime.now(UTC).date()
    out_dir = tmp_path / "fetch-default"
    assert mod.main(["--out-dir", str(out_dir)]) == 0
    after = datetime.now(UTC).date()
    report = json.loads((out_dir / "commodity_fetch_report.json").read_text())
    assert date.fromisoformat(report["request_end"]) in {before, after}
    assert report["request_start"] == mod.DEFAULT_START


def test_main_refuses_in_repo_out_dir_without_writing(monkeypatch, tmp_path) -> None:
    def boom(*args):  # pragma: no cover - must never be reached
        raise AssertionError("fetch_symbol must not be called")

    monkeypatch.setattr(mod, "fetch_symbol", boom)
    target = mod.REPO_ROOT / "scratch-must-not-exist-fetch-test"
    with pytest.raises(mod.FetchError, match="refusing to write inside"):
        mod.main(["--out-dir", str(target)])
    assert not target.exists()


def test_main_propagates_fetch_failure(monkeypatch, tmp_path) -> None:
    def failing(symbol, start, end):
        raise mod.FetchError(f"no data returned for {symbol}")

    monkeypatch.setattr(mod, "fetch_symbol", failing)
    out_dir = tmp_path / "fetch-fail"
    with pytest.raises(mod.FetchError, match="no data returned for DBC"):
        mod.main(["--out-dir", str(out_dir), "--end", "2024-06-10"])
    assert not (out_dir / "commodity_fetch_report.json").exists()


def test_fetch_symbol_drops_all_nan_close_rows(monkeypatch) -> None:
    """Rows with NaN Close are dropped even if other OHLCV columns have values."""
    def fake_download(symbol, **kwargs):
        return _frame(
            [
                ("2024-06-03", 10.0, 10.5, 9.5, 10.25, 100.0),
                ("2024-06-04", 11.0, 11.5, 10.5, float("nan"), 200.0),
                ("2024-06-05", 12.0, 12.5, 11.5, float("nan"), 300.0),
            ]
        )

    monkeypatch.setattr(mod.yf, "download", fake_download)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    assert len(out) == 1
    assert out["Close"].tolist() == [10.25]


def test_fetch_symbol_handles_all_columns_nan_except_close(monkeypatch) -> None:
    """Missing OHLC columns are filled with NaN; Close is preserved."""
    idx = pd.to_datetime(["2024-06-03"])
    flat = pd.DataFrame({"close": [42.0]}, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: flat)
    out = mod.fetch_symbol("GLD", "2000-01-01", "2024-06-10")
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert out["Close"].tolist() == [42.0]
    assert pd.isna(out["Open"].iloc[0])
    assert pd.isna(out["High"].iloc[0])
    assert pd.isna(out["Low"].iloc[0])
    assert pd.isna(out["Volume"].iloc[0])


def test_fetch_symbol_duplicate_timestamps_keep_last(monkeypatch) -> None:
    """Duplicate timestamps are resolved by keeping the last occurrence."""
    def fake_download(symbol, **kwargs):
        return _frame(
            [
                ("2024-06-03", 10.0, 10.5, 9.5, 10.0, 100.0),
                ("2024-06-03", 11.0, 11.5, 10.5, 11.0, 200.0),
                ("2024-06-03", 12.0, 12.5, 11.5, 12.0, 300.0),
            ]
        )

    monkeypatch.setattr(mod.yf, "download", fake_download)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    assert len(out) == 1
    assert out["Close"].iloc[0] == 12.0
    assert out["Volume"].iloc[0] == 300.0


def test_fetch_symbol_sorts_index_chronologically(monkeypatch) -> None:
    """Output index is sorted ascending regardless of download order."""
    def fake_download(symbol, **kwargs):
        return _frame(
            [
                ("2024-06-05", 12.0, 12.5, 11.5, 12.0, 300.0),
                ("2024-06-03", 10.0, 10.5, 9.5, 10.0, 100.0),
                ("2024-06-04", 11.0, 11.5, 10.5, 11.0, 200.0),
            ]
        )

    monkeypatch.setattr(mod.yf, "download", fake_download)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    dates = [str(d.date()) for d in out.index]
    assert dates == ["2024-06-03", "2024-06-04", "2024-06-05"]


def test_fetch_symbol_preserves_utc_timezone_on_naive_index(monkeypatch) -> None:
    """Naive datetime index is localized to UTC."""
    idx = pd.DatetimeIndex(["2024-06-03", "2024-06-04"])
    frame = pd.DataFrame({"close": [10.0, 11.0]}, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: frame)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    assert out.index.tz is not None
    assert str(out.index.tz) == "UTC"


def test_fetch_symbol_converts_aware_index_to_utc(monkeypatch) -> None:
    """Timezone-aware index is converted to UTC."""
    # June in London is BST (UTC+1): local midnight is 23:00 UTC previous day.
    idx = pd.DatetimeIndex(["2024-06-03 00:00", "2024-06-04 00:00"], tz="Europe/London")
    frame = pd.DataFrame({"close": [10.0, 11.0]}, index=idx)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: frame)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    assert out.index.tz is not None
    assert str(out.index.tz) == "UTC"
    assert out.index[0] == pd.Timestamp("2024-06-02 23:00", tz="UTC")
    assert out.index[1] == pd.Timestamp("2024-06-03 23:00", tz="UTC")


def test_describe_single_row_frame(monkeypatch) -> None:
    """describe works correctly with a single-row frame."""
    frame = _synthetic_frame()
    frame = frame.iloc[[0]]
    rec = mod.describe("DBC", frame, "2024-06-10")
    assert rec["rows"] == 1
    assert rec["close_rows"] == 1
    assert rec["first_date"] == rec["last_date"] == "2024-06-03"
    assert rec["first_close"] == rec["last_close"] == 10.25


def test_describe_nan_in_non_close_columns(monkeypatch) -> None:
    """describe ignores NaN in non-Close columns; only Close NaN drops rows."""
    frame = _synthetic_frame()
    frame.loc[frame.index[0], "Open"] = float("nan")
    frame.loc[frame.index[0], "Volume"] = float("nan")
    rec = mod.describe("DBC", frame, "2024-06-10")
    assert rec["rows"] == 2
    assert rec["close_rows"] == 2
    assert rec["first_close"] == 10.25
    assert rec["last_close"] == 11.25


def test_main_custom_start_date(monkeypatch, tmp_path) -> None:
    """main respects custom --start argument."""
    seen = {}

    def fake_fetch(symbol, start, end):
        seen[symbol] = (start, end)
        return _synthetic_frame(symbol)

    monkeypatch.setattr(mod, "fetch_symbol", fake_fetch)
    out_dir = tmp_path / "fetch-custom"
    assert mod.main(["--out-dir", str(out_dir), "--start", "2010-01-01", "--end", "2024-06-10"]) == 0
    assert seen["DBC"][0] == "2010-01-01"
    assert seen["DBC"][1] == "2024-06-10"


def test_main_retrieval_date_is_today_utc(monkeypatch, tmp_path) -> None:
    """Report retrieval_date_utc matches today in UTC."""
    monkeypatch.setattr(mod, "fetch_symbol", lambda s, start, end: _synthetic_frame(s))
    out_dir = tmp_path / "fetch-retrieval"
    assert mod.main(["--out-dir", str(out_dir), "--end", "2024-06-10"]) == 0
    import json
    from datetime import UTC, datetime
    report = json.loads((out_dir / "commodity_fetch_report.json").read_text())
    today = datetime.now(UTC).date().isoformat()
    assert report["retrieval_date_utc"] == today


def test_main_report_contains_expected_keys(monkeypatch, tmp_path) -> None:
    """Report JSON contains all expected top-level keys."""
    monkeypatch.setattr(mod, "fetch_symbol", lambda s, start, end: _synthetic_frame(s))
    out_dir = tmp_path / "fetch-keys"
    assert mod.main(["--out-dir", str(out_dir), "--end", "2024-06-10"]) == 0
    import json
    report = json.loads((out_dir / "commodity_fetch_report.json").read_text())
    expected_keys = {
        "cycle", "task", "retrieval_date_utc", "source", "price_field",
        "adjusted_vs_raw", "request_start", "request_end", "output_dir",
        "symbols", "provenance"
    }
    assert set(report.keys()) == expected_keys
    assert isinstance(report["provenance"], list)
    assert len(report["provenance"]) == len(mod.SYMBOLS)


def test_guard_out_dir_resolves_symlinks(monkeypatch, tmp_path) -> None:
    """_guard_out_dir resolves symlinks before checking repo containment."""
    real_dir = tmp_path / "real-scratch"
    real_dir.mkdir()
    link_dir = tmp_path / "link-scratch"
    link_dir.symlink_to(real_dir)
    resolved = mod._guard_out_dir(link_dir)
    assert resolved == real_dir.resolve()
    assert mod.REPO_ROOT not in resolved.parents


def test_fetch_symbol_returns_empty_frame_after_dropna(monkeypatch) -> None:
    """If all rows have NaN Close after normalization, fetch_symbol returns empty frame (describe will raise)."""
    def fake_download(symbol, **kwargs):
        return _frame(
            [
                ("2024-06-03", 10.0, 10.5, 9.5, float("nan"), 100.0),
                ("2024-06-04", 11.0, 11.5, 10.5, float("nan"), 200.0),
            ]
        )

    monkeypatch.setattr(mod.yf, "download", fake_download)
    out = mod.fetch_symbol("DBC", "2000-01-01", "2024-06-10")
    assert len(out) == 0
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
