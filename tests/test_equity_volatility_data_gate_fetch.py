"""Synthetic unit tests for research/equity_volatility_data_gate_fetch.py.

The upstream fetch tool (Cycle 953) has no dedicated test file.  These tests
cover its pure helpers and its fetch normalization/guard logic offline:

* ``_guard_out_dir`` refuses to write inside the repository and accepts a
  scratch path (the committed cache is sacred);
* ``fetch_symbol`` flattens a MultiIndex column frame, normalizes a tz-aware
  index to naive UTC, sorts, dedupes duplicate timestamps (keep last), and
  fails closed on empty/None frames, missing OHLCV columns and upstream
  exceptions (yfinance is monkeypatched -- no network);
* ``describe`` computes the provenance metadata from the in-memory frame,
  drops NaN closes from the close-only counters, and fails closed when there
  are no valid closes.

The tests are synthetic/tmp only: they never call the network, never touch
``data/raw`` or the canonical paper-trading state, and never write inside the
repository.  The repository's fetch convention (auto_adjust=False, Close
column, naive-UTC index after normalization) is pinned.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.equity_volatility_data_gate_fetch as mod


def _frame(rows: list[tuple]) -> pd.DataFrame:
    """Build an OHLCV frame from (date, open, high, low, close, volume) rows."""
    index = pd.DatetimeIndex([pd.Timestamp(r[0]) for r in rows])
    return pd.DataFrame(
        {
            "Open": [r[1] for r in rows],
            "High": [r[2] for r in rows],
            "Low": [r[3] for r in rows],
            "Close": [r[4] for r in rows],
            "Volume": [r[5] for r in rows],
        },
        index=index,
    )


def _download_ok(frame: pd.DataFrame):
    """Return a fake ``yf.download`` that yields ``frame`` for any request."""

    def _fake(*args, **kwargs):
        return frame

    return _fake


class TestGuardOutDir:
    """Tests for the read-only guard ``_guard_out_dir``."""

    def test_accepts_scratch_outside_repo(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "REPO_ROOT", tmp_path / "repo")
        (tmp_path / "repo").mkdir()
        out = tmp_path / "scratch"
        assert mod._guard_out_dir(out) == out.resolve()

    def test_accepts_sibling_outside_repo(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "REPO_ROOT", tmp_path / "repo")
        (tmp_path / "repo").mkdir()
        out = tmp_path / "other"
        assert mod._guard_out_dir(out) == out.resolve()

    def test_refuses_repo_root(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "REPO_ROOT", tmp_path / "repo")
        (tmp_path / "repo").mkdir()
        with pytest.raises(mod.FetchError):
            mod._guard_out_dir(tmp_path / "repo")

    def test_refuses_repo_subdir(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "REPO_ROOT", tmp_path / "repo")
        (tmp_path / "repo" / "data" / "raw").mkdir(parents=True)
        with pytest.raises(mod.FetchError):
            mod._guard_out_dir(tmp_path / "repo" / "data" / "raw")

    def test_refuses_repo_root_when_not_created(self, tmp_path, monkeypatch):
        # The guard is purely lexical/resolution based; REPO_ROOT need not exist.
        monkeypatch.setattr(mod, "REPO_ROOT", tmp_path / "missing")
        with pytest.raises(mod.FetchError):
            mod._guard_out_dir(tmp_path / "missing")


class TestFetchSymbol:
    """Tests for ``fetch_symbol`` normalization and fail-closed paths."""

    def _patch(self, monkeypatch, frame):
        monkeypatch.setattr(mod.yf, "download", _download_ok(frame))

    def test_normal_frame_returned_naive_utc_sorted(self, monkeypatch):
        frame = _frame(
            [
                ("2026-01-05", 100.0, 101.0, 99.0, 100.5, 1000),
                ("2026-01-02", 99.0, 100.0, 98.0, 99.5, 900),
            ]
        )
        self._patch(monkeypatch, frame)
        out = mod.fetch_symbol("^VIX", "2026-01-01", "2026-01-10")
        assert list(out.index) == [pd.Timestamp("2026-01-02"), pd.Timestamp("2026-01-05")]
        assert out.index.tz is None
        assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
        assert out["Close"].tolist() == [99.5, 100.5]

    def test_flattens_multiindex_columns(self, monkeypatch):
        frame = _frame([("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000)])
        frame.columns = pd.MultiIndex.from_product([frame.columns, ["Close"]])
        self._patch(monkeypatch, frame)
        out = mod.fetch_symbol("VXX", "2026-01-01", "2026-01-10")
        assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]

    def test_tz_aware_index_becomes_naive_utc(self, monkeypatch):
        frame = _frame([("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000)])
        frame.index = frame.index.tz_localize("America/New_York")
        self._patch(monkeypatch, frame)
        out = mod.fetch_symbol("VIXY", "2026-01-01", "2026-01-10")
        assert out.index.tz is None
        # 00:00 EST (UTC-5 in January) == 05:00 UTC on the same date.
        assert out.index[0] == pd.Timestamp("2026-01-02 05:00:00")

    def test_dedupes_duplicate_index_keep_last(self, monkeypatch):
        frame = _frame(
            [
                ("2026-01-01", 100.0, 101.0, 99.0, 100.0, 1000),
                ("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000),
                ("2026-01-02", 100.0, 101.0, 99.0, 999.0, 1000),
                ("2026-01-03", 100.0, 101.0, 99.0, 200.0, 1000),
            ]
        )
        self._patch(monkeypatch, frame)
        out = mod.fetch_symbol("VXZ", "2026-01-01", "2026-01-10")
        assert len(out) == 3
        assert not out.index.duplicated().any()
        # The later duplicate (999.0) wins over the earlier one (100.5).
        assert out.loc[pd.Timestamp("2026-01-02"), "Close"] == 999.0

    def test_empty_frame_raises(self, monkeypatch):
        self._patch(monkeypatch, _frame([]))
        with pytest.raises(mod.FetchError):
            mod.fetch_symbol("^VIX", "2026-01-01", "2026-01-10")

    def test_none_frame_raises(self, monkeypatch):
        self._patch(monkeypatch, None)
        with pytest.raises(mod.FetchError):
            mod.fetch_symbol("^VIX", "2026-01-01", "2026-01-10")

    def test_missing_required_column_raises(self, monkeypatch):
        frame = _frame([("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000)])
        frame = frame.drop(columns=["Volume"])
        self._patch(monkeypatch, frame)
        with pytest.raises(mod.FetchError):
            mod.fetch_symbol("^VIX", "2026-01-01", "2026-01-10")

    def test_network_exception_raises(self, monkeypatch):
        def _boom(*args, **kwargs):
            raise RuntimeError("network down")

        monkeypatch.setattr(mod.yf, "download", _boom)
        with pytest.raises(mod.FetchError) as excinfo:
            mod.fetch_symbol("^VIX", "2026-01-01", "2026-01-10")
        assert "network down" in str(excinfo.value)
        assert "^VIX" in str(excinfo.value)


class TestDescribe:
    """Tests for the provenance ``describe`` helper."""

    def test_computes_metadata(self):
        frame = _frame(
            [
                ("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000),
                ("2026-01-05", 100.5, 101.5, 100.0, 101.0, 1100),
            ]
        )
        meta = mod.describe("VXX", frame, "2026-12-25")
        assert meta["symbol"] == "VXX"
        assert meta["source"] == mod.SOURCE
        assert meta["retrieval_date_utc"] == "2026-12-25"
        assert meta["price_field"] == mod.PRICE_FIELD
        assert meta["adjusted_vs_raw"] == mod.ADJUSTED_VS_RAW
        assert meta["frequency"] == "daily"
        assert meta["rows"] == 2
        assert meta["close_rows"] == 2
        assert meta["first_date"] == "2026-01-02"
        assert meta["last_date"] == "2026-01-05"
        assert meta["first_close"] == 100.5
        assert meta["last_close"] == 101.0

    def test_drops_nan_closes(self):
        frame = _frame(
            [
                ("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000),
                ("2026-01-05", 100.5, 101.5, 100.0, float("nan"), 1100),
            ]
        )
        meta = mod.describe("VXZ", frame, "2026-12-25")
        assert meta["rows"] == 2
        assert meta["close_rows"] == 1
        assert meta["first_date"] == "2026-01-02"
        assert meta["last_date"] == "2026-01-02"
        assert meta["last_close"] == 100.5

    def test_no_valid_closes_raises(self):
        frame = _frame([("2026-01-02", 100.0, 101.0, 99.0, float("nan"), 1000)])
        with pytest.raises(mod.FetchError):
            mod.describe("^VIX", frame, "2026-12-25")

    def test_empty_frame_raises(self):
        with pytest.raises(mod.FetchError):
            mod.describe("^VIX", _frame([]), "2026-12-25")


class TestMain:
    """Tests for the ``main`` CLI wiring (guard refusal + scratch happy path)."""

    def test_happy_path_writes_scratch_report(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod.yf, "download", _download_ok(_frame(
            [("2026-01-02", 100.0, 101.0, 99.0, 100.5, 1000)]
        )))
        out_dir = tmp_path / "scratch"
        assert mod.main(["--out-dir", str(out_dir), "--start", "2026-01-01"]) == 0
        for symbol in mod.SYMBOLS:
            assert (out_dir / f"{symbol}.parquet").exists()
        report = json.loads((out_dir / "volatility_fetch_report.json").read_text())
        assert report["cycle"] == 953
        assert report["symbols"] == list(mod.SYMBOLS)
        assert len(report["provenance"]) == len(mod.SYMBOLS)
        for entry in report["provenance"]:
            assert entry["rows"] == 1
            assert entry["close_rows"] == 1
            assert entry["symbol"] in mod.SYMBOLS

    def test_repo_write_refused_exits_2(self, tmp_path):
        # Real CLI contract: the read-only guard refuses a repo out-dir before
        # any write/fetch and the __main__ wrapper exits 2 with a message.
        import subprocess
        import sys

        repo_root = Path(__file__).resolve().parent.parent
        proc = subprocess.run(
            [sys.executable, str(repo_root / "research" / "equity_volatility_data_gate_fetch.py"),
             "--out-dir", str(repo_root)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 2, proc.stderr
        assert "refusing to write inside the repository" in proc.stderr
