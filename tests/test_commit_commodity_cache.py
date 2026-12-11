"""Regression guard for research/commit_commodity_cache.py.

That script is the Cycle-950 tool that extends the committed commodity
panel under ``data/raw/`` from a fetched scratch panel, verifying that every
overlapping Close value is byte-identical before writing anything. It had
no test coverage at all (no ``tests/test_commit_commodity_cache.py`` and no
basename reference in ``tests/ src/ scripts/``), so a regression in its
fetcher-convention normalisation or its fail-closed overlap guard could
silently corrupt the committed cache. These tests pin, on synthetic
tmp_path parquet frames only:

- pinned symbols/paths and the fail-closed ``CommitError`` contract;
- ``ensure_fetcher_convention`` (``str.title`` columns with missing OHLCV
  added as NaN, exact column order, UTC index, dedup keep-last, sorted);
- ``load_price_frame`` (UTC conversion and fail-closed missing-Close);
- ``commit`` success on synthetic scratch/raw dirs (overlap identical,
  cache extended to the scratch start) and its fail-closed paths
  (overlap mismatch / no overlap / missing scratch / missing cache),
  asserting a failed commit leaves the cache bytes untouched;
- ``main`` exit codes on synthetic dirs.

``main`` is only ever invoked with explicit tmp scratch/raw dirs; the real
``data/raw`` cache and the default scratch path are never touched.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import commit_commodity_cache as mod


def _frame(dates: list[str], closes: list[float], tz: str | None = "UTC") -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": [1.0] * len(dates),
        },
        index=pd.to_datetime(dates, utc=True) if tz == "UTC" else pd.to_datetime(dates),
    )


def _dirs(tmp_path: Path) -> tuple[Path, Path]:
    scratch = tmp_path / "scratch"
    raw = tmp_path / "raw"
    scratch.mkdir()
    raw.mkdir()
    return scratch, raw


def _populate(scratch: Path, raw: Path) -> None:
    for symbol in mod.SYMBOLS:
        _frame(["2020-01-01", "2020-01-02", "2020-01-03"], [10.0, 11.0, 12.0]).to_parquet(
            scratch / f"{symbol}.parquet"
        )
        _frame(["2020-01-02", "2020-01-03"], [11.0, 12.0]).to_parquet(raw / f"{symbol}.parquet")


def test_pinned_symbols_and_paths() -> None:
    assert mod.SYMBOLS == ("DBC", "BNO", "UNG", "GLD")
    assert mod.RAW_DIR == REPO_ROOT / "data" / "raw"
    assert mod.DEFAULT_SCRATCH.name == "commodity_fetch"
    assert issubclass(mod.CommitError, RuntimeError)


def test_fail_is_fail_closed() -> None:
    with pytest.raises(mod.CommitError, match="synthetic failure"):
        mod.fail("synthetic failure")


def test_sha256_file_roundtrip(tmp_path: Path) -> None:
    payload = b"synthetic-panel\n"
    path = tmp_path / "DBC.parquet"
    path.write_bytes(payload)
    assert mod.sha256_file(path) == hashlib.sha256(payload).hexdigest()
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert mod.sha256_file(empty) == hashlib.sha256(b"").hexdigest()


def test_ensure_fetcher_convention_titles_fills_dedups_and_sorts() -> None:
    idx = pd.DatetimeIndex(["2020-01-02", "2020-01-01", "2020-01-01"])
    frame = pd.DataFrame(
        {"open": [1.0, 2.0, 3.0], "close": [10.0, 20.0, 30.0], "volume": [5.0, 6.0, 7.0]},
        index=idx,
    )
    out = mod.ensure_fetcher_convention(frame)
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert out.index.tz is not None and str(out.index.tz) == "UTC"
    assert out.index.is_monotonic_increasing
    assert len(out) == 2
    # Dedup keeps the last duplicate (Close=30.0), missing High/Low are NaN.
    assert out.loc["2020-01-01", "Close"] == 30.0
    assert np.isnan(out.loc["2020-01-01", "High"])
    assert np.isnan(out.loc["2020-01-01", "Low"])


def test_ensure_fetcher_convention_converts_nonutc_index_to_utc() -> None:
    idx = pd.DatetimeIndex(["2020-01-01 10:00"]).tz_localize("America/New_York")
    frame = pd.DataFrame({"Close": [1.0]}, index=idx)
    out = mod.ensure_fetcher_convention(frame)
    assert str(out.index.tz) == "UTC"
    assert out.index[0] == pd.Timestamp("2020-01-01 15:00", tz="UTC")


def test_load_price_frame_converts_naive_index_to_utc(tmp_path: Path) -> None:
    path = tmp_path / "X.parquet"
    _frame(["2020-01-02", "2020-01-01"], [2.0, 1.0], tz=None).to_parquet(path)
    loaded = mod.load_price_frame(path)
    assert str(loaded.index.tz) == "UTC"
    assert loaded.index.is_monotonic_increasing
    assert loaded["Close"].tolist() == [1.0, 2.0]


def test_load_price_frame_missing_close_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "Y.parquet"
    pd.DataFrame({"Open": [1.0]}, index=pd.to_datetime(["2020-01-01"])).to_parquet(path)
    with pytest.raises(mod.CommitError, match="no Close column"):
        mod.load_price_frame(path)


def test_commit_extends_cache_when_overlap_identical(tmp_path: Path) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    result = mod.commit(scratch, raw)
    assert result["status"] == "OK"
    assert [r["symbol"] for r in result["results"]] == list(mod.SYMBOLS)
    for entry in result["results"]:
        assert entry["committed_first"] == "2020-01-01"
        assert entry["overlap_identical"] is True
        assert entry["max_abs_diff"] == 0.0
    committed = pd.read_parquet(raw / "DBC.parquet")
    assert str(committed.index[0].date()) == "2020-01-01"
    assert committed["Close"].tolist() == [10.0, 11.0, 12.0]


def test_commit_overlap_mismatch_fails_closed_without_writing(tmp_path: Path) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    _frame(["2020-01-02", "2020-01-03"], [99.0, 12.0]).to_parquet(raw / "DBC.parquet")
    before = (raw / "DBC.parquet").read_bytes()
    with pytest.raises(mod.CommitError, match="overlap not identical"):
        mod.commit(scratch, raw)
    assert (raw / "DBC.parquet").read_bytes() == before


def test_commit_no_overlap_fails_closed(tmp_path: Path) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    _frame(["2021-01-01"], [5.0]).to_parquet(raw / "DBC.parquet")
    with pytest.raises(mod.CommitError, match="no overlap"):
        mod.commit(scratch, raw)


def test_commit_missing_scratch_fails_closed(tmp_path: Path) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    (scratch / "DBC.parquet").unlink()
    with pytest.raises(mod.CommitError, match="missing scratch file"):
        mod.commit(scratch, raw)


def test_commit_missing_cache_fails_closed(tmp_path: Path) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    (raw / "DBC.parquet").unlink()
    with pytest.raises(mod.CommitError, match="missing committed cache"):
        mod.commit(scratch, raw)


def test_main_success_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    rc = mod.main(["--scratch-dir", str(scratch), "--raw-dir", str(raw)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "OVERALL: PASS" in out
    assert "DBC: extended to 2020-01-01" in out


def test_main_failure_returns_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scratch, raw = _dirs(tmp_path)
    _populate(scratch, raw)
    (scratch / "DBC.parquet").unlink()
    rc = mod.main(["--scratch-dir", str(scratch), "--raw-dir", str(raw)])
    assert rc == 1
    assert "missing scratch file" in capsys.readouterr().err
