"""Offline tests for the Cycle 889 Binance public-archive crypto data.

No network access and no writes to ``data/`` or ``config/``: the tests
exercise the pure helpers of ``research/collect_binance_crypto_funding.py``
and one integration path that reads the committed Binance caches and checks
that the multi-year funding history is internally consistent, matches the
independently collected OKX series on the overlap window, and reproduces the
documented spot-long / perp-short construction path.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.collect_binance_crypto_funding as cbf

RAW_CRYPTO = REPO_ROOT / "data" / "raw" / "crypto"
PROCESSED_CRYPTO = REPO_ROOT / "data" / "processed" / "crypto"
MANIFEST = REPO_ROOT / "research" / "reports" / "binance_crypto_manifest.json"

MIN_HISTORY_DAYS = 365


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ======================================================================
# Pure helpers
# ======================================================================
def test_epoch_ms_detects_millisecond_columns() -> None:
    values = pd.Series([1609459200000, 1609462800000])
    assert list(cbf._epoch_ms(values)) == [1609459200000, 1609462800000]


def test_epoch_ms_detects_microsecond_columns() -> None:
    """Spot klines from 2025 onwards ship microsecond timestamps."""
    values = pd.Series([1735689600000000, 1735776000000000])
    assert list(cbf._epoch_ms(values)) == [1735689600000000 // 1000, 1735776000000000 // 1000]


def test_parse_funding_csv_uses_repository_schema() -> None:
    text = "calc_time,funding_interval_hours,last_funding_rate\n1609459200002,8,0.00022753\n"
    frame = cbf.parse_funding_csv(text, "BTC/USDT:USDT")
    assert list(frame.columns) == [
        "timestamp",
        "datetime",
        "fundingRate",
        "symbol",
        "funding_interval_hours",
    ]
    assert frame["fundingRate"].iloc[0] == pytest.approx(0.00022753)
    assert frame["datetime"].iloc[0] == pd.Timestamp("2021-01-01 00:00:00.002+00:00")


def test_parse_klines_csv_handles_header_and_microseconds() -> None:
    header = "open_time,open,high,low,close,volume,close_time,quote_volume,count,x,y,z\n"
    row = "1735689600000000,93576.0,95151.15,92888.0,93000.0,123.4,0,1.0,7,0,0,0\n"
    frame = cbf.parse_klines_csv(header + row, "BTC/USDT", "spot")
    assert len(frame) == 1
    assert frame["datetime"].iloc[0] == pd.Timestamp("2025-01-01 00:00:00+00:00")
    assert frame["close"].iloc[0] == pytest.approx(93000.0)


def test_validate_funding_ignores_sub_second_jitter() -> None:
    stamps = pd.DatetimeIndex(
        [
            pd.Timestamp("2021-01-01 00:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 08:00:00.002", tz="UTC"),
            pd.Timestamp("2021-01-01 16:00:00.001", tz="UTC"),
        ]
    )
    frame = pd.DataFrame(
        {
            "datetime": stamps,
            "fundingRate": [0.0001, 0.0002, -0.0003],
            "funding_interval_hours": [8, 8, 8],
        }
    )
    stats = cbf.validate_funding(frame)
    assert stats["gap_count"] == 0
    assert stats["missing_periods_at_8h"] == 0
    assert stats["duplicate_timestamps"] == 0


def test_validate_funding_reports_real_gaps() -> None:
    stamps = pd.DatetimeIndex(
        [
            pd.Timestamp("2021-01-01 00:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 08:00:00", tz="UTC"),
            pd.Timestamp("2021-01-02 00:00:00", tz="UTC"),  # one 8h period missing
            pd.Timestamp("2021-01-02 08:00:00", tz="UTC"),
        ]
    )
    frame = pd.DataFrame(
        {
            "datetime": stamps,
            "fundingRate": [0.0001] * 4,
            "funding_interval_hours": [8] * 4,
        }
    )
    stats = cbf.validate_funding(frame)
    assert stats["gap_count"] == 1
    assert stats["largest_gaps"][0]["missing_periods"] == 1
    assert stats["missing_periods_at_8h"] == 1


def test_build_carry_path_components() -> None:
    """funding + (spot return - perp return) must equal the gross carry."""
    funding = pd.DataFrame(
        {
            "datetime": pd.to_datetime(
                [
                    "2021-01-01 00:00:00",
                    "2021-01-01 08:00:00",
                    "2021-01-01 16:00:00",
                    "2021-01-02 00:00:00",
                ],
                utc=True,
            ),
            "fundingRate": [0.0001, 0.0002, -0.0001, 0.0004],
            "funding_interval_hours": [8, 8, 8, 8],
        }
    )
    spot = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-02"], utc=True),
            "close": [100.0, 110.0],
        }
    )
    perp = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-02"], utc=True),
            "close": [100.0, 111.0],
        }
    )
    path = cbf.build_carry_path(funding, spot, perp)
    assert len(path) == 1
    row = path.iloc[0]
    assert row["funding_cashflow"] == pytest.approx(0.0004)  # 2021-01-02 settlement
    assert row["spot_return"] == pytest.approx(0.10)
    assert row["perp_return"] == pytest.approx(0.11)
    assert row["basis_convergence"] == pytest.approx(-0.01)
    assert row["gross_carry"] == pytest.approx(0.0004 - 0.01)
    assert row["basis_close"] == pytest.approx(111.0 / 110.0 - 1.0)


# ======================================================================
# Committed-cache integration
# ======================================================================
@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_committed_funding_history_is_multi_year_and_complete(symbol: str) -> None:
    path = RAW_CRYPTO / f"{symbol[:3]}_USDT_USDT_funding_binance.parquet"
    assert path.exists(), f"missing committed funding cache {path}"
    frame = pd.read_parquet(path)
    assert list(frame.columns[:4]) == ["timestamp", "datetime", "fundingRate", "symbol"]
    stats = cbf.validate_funding(frame)
    assert stats["span_days"] >= MIN_HISTORY_DAYS
    assert stats["missing_periods_at_8h"] == 0, "funding history must have no missing 8h period"
    assert stats["duplicate_timestamps"] == 0
    assert stats["distinct_funding_intervals_hours"] == [8]
    assert stats["gap_count"] == 0


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_committed_price_legs_align(symbol: str) -> None:
    spot = pd.read_parquet(RAW_CRYPTO / f"{symbol}_spot_1d_binance.parquet")
    perp = pd.read_parquet(RAW_CRYPTO / f"{symbol}_perp_1d_binance.parquet")
    spot_stats = cbf.validate_klines(spot)
    perp_stats = cbf.validate_klines(perp)
    assert spot_stats["rows"] >= MIN_HISTORY_DAYS
    assert spot_stats["non_positive_close_rows"] == 0
    assert perp_stats["non_positive_close_rows"] == 0
    assert spot_stats["start_utc"] == perp_stats["start_utc"]
    assert spot_stats["end_utc"] == perp_stats["end_utc"]


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_committed_carry_path_reconciles_with_funding(symbol: str) -> None:
    path = PROCESSED_CRYPTO / f"{symbol}_carry_path.parquet"
    assert path.exists(), f"missing committed carry path {path}"
    path_frame = pd.read_parquet(path)
    funding = pd.read_parquet(
        RAW_CRYPTO / f"{symbol[:3]}_USDT_USDT_funding_binance.parquet"
    )
    daily = (
        funding.assign(day=funding["datetime"].dt.floor("D"))
        .groupby("day")["fundingRate"]
        .sum()
    )
    # The first calendar day has no prior close, so the path starts one day later.
    aligned = path_frame["funding_cashflow"].reindex(daily.index)
    comparable = aligned.notna()
    assert comparable.sum() >= MIN_HISTORY_DAYS
    assert (aligned[comparable] - daily[comparable]).abs().max() == pytest.approx(0.0, abs=1e-12)


def test_manifest_hashes_match_committed_files() -> None:
    assert MANIFEST.exists(), "missing Binance archive manifest"
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["checksum_verified"] is True
    for name, stats in manifest["datasets"].items():
        path = REPO_ROOT / stats["path"]
        assert path.exists(), f"{name}: missing {path}"
        assert _sha256(path) == stats["sha256"], f"{name}: manifest hash mismatch"


def test_binance_matches_independent_okx_series_on_overlap() -> None:
    """The Binance archive series must agree with the independently sourced OKX one."""
    binance = pd.read_parquet(RAW_CRYPTO / "BTC_USDT_USDT_funding_binance.parquet")
    okx = pd.read_parquet(RAW_CRYPTO / "BTC_USDT_USDT_funding.parquet")
    def grid(series: pd.Series) -> pd.DatetimeIndex:
        # Settlements differ between venues by a few milliseconds.
        return series.dt.round("h")
    left = pd.Series(
        binance["fundingRate"].to_numpy(),
        index=grid(binance["datetime"]),
    )
    right = pd.Series(
        okx["fundingRate"].to_numpy(),
        index=grid(okx["datetime"]),
    )
    joined = pd.concat([left.rename("binance"), right.rename("okx")], axis=1, join="inner")
    assert len(joined) >= 100, "expected a substantial cross-exchange overlap"
    same_sign = float(((joined["binance"] > 0) == (joined["okx"] > 0)).mean())
    median_abs_diff_bp = float((joined["binance"] - joined["okx"]).abs().median() * 1e4)
    assert same_sign >= 0.75, f"cross-exchange sign agreement too low: {same_sign}"
    assert median_abs_diff_bp <= 2.0, f"cross-exchange gap too wide: {median_abs_diff_bp} bp"


# ======================================================================
# Additional synthetic tests for pure helpers (no network, no I/O)
# ======================================================================

def test_epoch_ms_detects_second_columns() -> None:
    """Values in plain seconds (peak 1e9..1e11) are multiplied by 1000."""
    values = pd.Series([1609459200, 1609462800])  # 2021-01-01 in seconds
    assert list(cbf._epoch_ms(values)) == [1609459200000, 1609462800000]


def test_epoch_ms_detects_millisecond_boundary() -> None:
    """Peak at 1e14-1 is treated as milliseconds (no scaling); peak > 1e14 divides by 1000."""
    # Peak just below 1e14 -> no scaling
    values = pd.Series([10**14 - 1, 10**14 - 2])
    assert list(cbf._epoch_ms(values)) == [10**14 - 1, 10**14 - 2]
    # Peak just above 1e14 -> divides by 1000
    values2 = pd.Series([10**14 + 1, 10**14 + 2])
    assert list(cbf._epoch_ms(values2)) == [(10**14 + 1) // 1000, (10**14 + 2) // 1000]


def test_epoch_ms_empty_series() -> None:
    """Empty series returns empty series with int64 dtype."""
    values = pd.Series([], dtype="int64")
    result = cbf._epoch_ms(values)
    assert len(result) == 0
    assert result.dtype == "int64"


def test_parse_funding_csv_missing_columns_raises() -> None:
    text = "calc_time,last_funding_rate\n1609459200002,0.00022753\n"
    with pytest.raises(RuntimeError, match="funding CSV missing columns"):
        cbf.parse_funding_csv(text, "BTC/USDT:USDT")


def test_parse_funding_csv_empty_after_header() -> None:
    text = "calc_time,funding_interval_hours,last_funding_rate\n"
    frame = cbf.parse_funding_csv(text, "BTC/USDT:USDT")
    assert len(frame) == 0
    assert list(frame.columns) == [
        "timestamp",
        "datetime",
        "fundingRate",
        "symbol",
        "funding_interval_hours",
    ]


def test_parse_klines_csv_no_header_row() -> None:
    """Older monthly files have no header; all rows are numeric."""
    row = "1609459200000,93576.0,95151.15,92888.0,93000.0,123.4,0,1.0,7,0,0,0\n"
    frame = cbf.parse_klines_csv(row, "BTC/USDT", "spot")
    assert len(frame) == 1
    assert frame["datetime"].iloc[0] == pd.Timestamp("2021-01-01 00:00:00+00:00")
    assert frame["close"].iloc[0] == pytest.approx(93000.0)


def test_parse_klines_csv_insufficient_columns_raises() -> None:
    text = "open_time,open,high,low,close\n1609459200000,1,2,3,4\n"
    with pytest.raises(RuntimeError, match="klines CSV has 5 columns, expected >= 9"):
        cbf.parse_klines_csv(text, "BTC/USDT", "spot")


def test_validate_funding_empty_frame() -> None:
    frame = pd.DataFrame(columns=["datetime", "fundingRate", "funding_interval_hours"])
    stats = cbf.validate_funding(frame)
    assert stats == {"rows": 0}


def test_validate_funding_single_row() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.DatetimeIndex([pd.Timestamp("2021-01-01 00:00:00", tz="UTC")]),
            "fundingRate": [0.0001],
            "funding_interval_hours": [8],
        }
    )
    stats = cbf.validate_funding(frame)
    assert stats["rows"] == 1
    assert stats["gap_count"] == 0
    assert stats["missing_periods_at_8h"] == 0
    assert stats["duplicate_timestamps"] == 0
    assert stats["monotonic_after_sort"] is True


def test_validate_funding_duplicate_timestamps() -> None:
    stamps = pd.DatetimeIndex(
        [
            pd.Timestamp("2021-01-01 00:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 00:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 08:00:00", tz="UTC"),
        ]
    )
    frame = pd.DataFrame(
        {
            "datetime": stamps,
            "fundingRate": [0.0001, 0.0002, 0.0003],
            "funding_interval_hours": [8, 8, 8],
        }
    )
    stats = cbf.validate_funding(frame)
    assert stats["duplicate_timestamps"] == 1
    assert stats["monotonic_after_sort"] is True


def test_validate_funding_non_monotonic_input_sorted() -> None:
    """Input order is arbitrary; validator sorts before gap analysis."""
    stamps = pd.DatetimeIndex(
        [
            pd.Timestamp("2021-01-01 16:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 00:00:00", tz="UTC"),
            pd.Timestamp("2021-01-01 08:00:00", tz="UTC"),
        ]
    )
    frame = pd.DataFrame(
        {
            "datetime": stamps,
            "fundingRate": [0.0001, 0.0002, 0.0003],
            "funding_interval_hours": [8, 8, 8],
        }
    )
    stats = cbf.validate_funding(frame)
    assert stats["monotonic_after_sort"] is True
    assert stats["gap_count"] == 0


def test_validate_klines_empty_frame() -> None:
    frame = pd.DataFrame(columns=["datetime", "close"])
    stats = cbf.validate_klines(frame)
    assert stats == {"rows": 0}


def test_validate_klines_single_row() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.DatetimeIndex([pd.Timestamp("2021-01-01", tz="UTC")]),
            "close": [100.0],
        }
    )
    stats = cbf.validate_klines(frame)
    assert stats["rows"] == 1
    assert stats["non_positive_close_rows"] == 0
    assert stats["distinct_calendar_days"] == 1


def test_validate_klines_non_positive_close() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-02", "2021-01-03"], utc=True),
            "close": [100.0, 0.0, -1.0],
        }
    )
    stats = cbf.validate_klines(frame)
    assert stats["non_positive_close_rows"] == 2


def test_validate_klines_duplicate_timestamps() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-01", "2021-01-02"], utc=True),
            "close": [100.0, 101.0, 102.0],
        }
    )
    stats = cbf.validate_klines(frame)
    assert stats["duplicate_timestamps"] == 1


def test_sha256_file_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert cbf.sha256_file(path) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_sha256_file_multichunk(tmp_path: Path) -> None:
    path = tmp_path / "large.bin"
    # Write >1 MiB to exercise the chunked read loop
    path.write_bytes(b"x" * (2 << 20))
    digest = cbf.sha256_file(path)
    assert len(digest) == 64
    # Verify determinism
    assert cbf.sha256_file(path) == digest


def test_month_keys_filters_by_window() -> None:
    keys = [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2020-01.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2022-12.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2023-01.zip",
    ]
    result = cbf._month_keys(keys, "2021-01", "2022-12")
    assert result == [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2022-12.zip",
    ]


def test_month_keys_excludes_checksum_files() -> None:
    keys = [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip.CHECKSUM",
    ]
    result = cbf._month_keys(keys, "2021-01", "2021-12")
    assert result == ["data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip"]


def test_month_keys_handles_malformed_names() -> None:
    keys = [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/not-a-month.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-07.zip",
    ]
    result = cbf._month_keys(keys, "2021-01", "2021-12")
    assert result == [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-07.zip",
    ]


def test_daily_close_empty_frame() -> None:
    frame = pd.DataFrame({"datetime": pd.to_datetime([], utc=True), "close": pd.Series([], dtype="float64")})
    series = cbf._daily_close(frame)
    assert len(series) == 0


def test_daily_close_duplicates_keeps_last() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.to_datetime(
                ["2021-01-01 10:00", "2021-01-01 14:00", "2021-01-02 10:00"], utc=True
            ),
            "close": [100.0, 101.0, 102.0],
        }
    )
    series = cbf._daily_close(frame)
    assert len(series) == 2
    assert series.iloc[0] == pytest.approx(101.0)  # last of 2021-01-01
    assert series.iloc[1] == pytest.approx(102.0)


def test_daily_close_unsorted_input() -> None:
    frame = pd.DataFrame(
        {
            "datetime": pd.to_datetime(
                ["2021-01-02 10:00", "2021-01-01 10:00"], utc=True
            ),
            "close": [102.0, 100.0],
        }
    )
    series = cbf._daily_close(frame)
    assert len(series) == 2
    assert series.iloc[0] == pytest.approx(100.0)  # 2021-01-01 first after sort
    assert series.iloc[1] == pytest.approx(102.0)


def test_build_carry_path_mismatched_dates() -> None:
    """Funding, spot, and perp can have different date coverage; path aligns on union."""
    funding = pd.DataFrame(
        {
            "datetime": pd.to_datetime(
                ["2021-01-01 00:00:00", "2021-01-02 00:00:00"], utc=True
            ),
            "fundingRate": [0.0001, 0.0002],
            "funding_interval_hours": [8, 8],
        }
    )
    spot = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-03"], utc=True),
            "close": [100.0, 102.0],
        }
    )
    perp = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2021-01-01", "2021-01-02"], utc=True),
            "close": [100.0, 101.0],
        }
    )
    path = cbf.build_carry_path(funding, spot, perp)
    # Union of dates is 2021-01-01, 2021-01-02, 2021-01-03
    # But first day has no prior close for pct_change -> dropped
    # 2021-01-02 has spot missing -> dropped
    # Only 2021-01-03 remains if it has both spot and perp returns
    # Actually: 2021-01-02 has perp but no spot; 2021-01-03 has spot but no perp
    # So no complete rows -> empty path
    assert len(path) == 0


def test_build_carry_path_empty_inputs() -> None:
    funding = pd.DataFrame(
        {
            "datetime": pd.to_datetime([], utc=True),
            "fundingRate": pd.Series([], dtype="float64"),
            "funding_interval_hours": pd.Series([], dtype="int64"),
        }
    )
    spot = pd.DataFrame(
        {"datetime": pd.to_datetime([], utc=True), "close": pd.Series([], dtype="float64")}
    )
    perp = pd.DataFrame(
        {"datetime": pd.to_datetime([], utc=True), "close": pd.Series([], dtype="float64")}
    )
    path = cbf.build_carry_path(funding, spot, perp)
    assert len(path) == 0


def test_carry_path_stats_empty() -> None:
    path = pd.DataFrame(columns=["gross_carry", "funding_cashflow", "basis_convergence"])
    stats = cbf.carry_path_stats(path)
    assert stats == {"rows": 0}


def test_carry_path_stats_single_year() -> None:
    path = pd.DataFrame(
        {
            "gross_carry": [0.001, 0.002, -0.001],
            "funding_cashflow": [0.0005, 0.001, 0.0],
            "basis_convergence": [0.0005, 0.001, -0.001],
        },
        index=pd.to_datetime(["2021-01-01", "2021-01-02", "2021-01-03"], utc=True),
    )
    stats = cbf.carry_path_stats(path)
    assert stats["rows"] == 3
    assert stats["start"] == "2021-01-01"
    assert stats["end"] == "2021-01-03"
    assert "2021" in stats["per_year"]


def test_carry_path_stats_multiple_years() -> None:
    path = pd.DataFrame(
        {
            "gross_carry": [0.001, 0.002, 0.001, 0.003],
            "funding_cashflow": [0.0005] * 4,
            "basis_convergence": [0.0005, 0.0015, 0.0005, 0.0025],
        },
        index=pd.to_datetime(
            ["2021-12-30", "2021-12-31", "2022-01-01", "2022-01-02"], utc=True
        ),
    )
    stats = cbf.carry_path_stats(path)
    assert stats["rows"] == 4
    assert "2021" in stats["per_year"]
    assert "2022" in stats["per_year"]


def test_funding_path_various_symbols() -> None:
    assert cbf.funding_path(Path("/tmp"), "BTCUSDT") == Path("/tmp/BTC_USDT_USDT_funding_binance.parquet")
    assert cbf.funding_path(Path("/tmp"), "ETHUSDT") == Path("/tmp/ETH_USDT_USDT_funding_binance.parquet")
    assert cbf.funding_path(Path("/tmp"), "SOLUSDT") == Path("/tmp/SOL_USDT_USDT_funding_binance.parquet")


def test_klines_path_spot_and_perp() -> None:
    assert cbf.klines_path(Path("/tmp"), "BTCUSDT", "spot") == Path("/tmp/BTCUSDT_spot_1d_binance.parquet")
    assert cbf.klines_path(Path("/tmp"), "BTCUSDT", "perp") == Path("/tmp/BTCUSDT_perp_1d_binance.parquet")


def test_print_summary_no_crash(capsys: pytest.CaptureFixture[str]) -> None:
    manifest = {
        "source": "test",
        "window": {"start_month": "2021-01", "end_month": "2021-12"},
        "datasets": {
            "funding_BTCUSDT": {
                "rows": 1000,
                "start_utc": "2021-01-01T00:00:00Z",
                "end_utc": "2021-12-31T23:59:59Z",
                "span_days": 364.9,
                "gap_count": 0,
                "missing_periods_at_8h": 0,
                "mean_annualized_simple": 0.05,
            }
        },
    }
    cbf.print_summary(manifest)
    out = capsys.readouterr().out
    assert "source: test" in out
    assert "funding_BTCUSDT" in out
