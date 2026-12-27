"""Regression tests for research/collect_binance_crypto_funding.py pure functions.

Tests only the pure, deterministic logic (parsing, validation, construction).
No network, no cache I/O, no data/raw, no state writes.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.collect_binance_crypto_funding import (
    FUNDING_INTERVAL_HOURS,
    GAP_TOLERANCE_SECONDS,
    _daily_close,
    _epoch_ms,
    _month_keys,
    build_carry_path,
    carry_path_stats,
    parse_funding_csv,
    parse_klines_csv,
    validate_funding,
    validate_klines,
)


# ----------------------------------------------------------------------
# _epoch_ms
# ----------------------------------------------------------------------
def test_epoch_ms_milliseconds():
    """Values already in milliseconds stay unchanged."""
    s = pd.Series([1700000000000, 1700000001000])
    out = _epoch_ms(s)
    assert out.tolist() == [1700000000000, 1700000001000]


def test_epoch_ms_microseconds():
    """Microsecond values (2025+ spot klines) are divided by 1000."""
    s = pd.Series([1700000000000000, 1700000001000000])  # > 1e17
    out = _epoch_ms(s)
    assert out.tolist() == [1700000000000, 1700000001000]


def test_epoch_ms_seconds():
    """Second values are multiplied by 1000."""
    s = pd.Series([1700000000, 1700000001])  # > 1e11, < 1e14
    out = _epoch_ms(s)
    assert out.tolist() == [1700000000000, 1700000001000]


def test_epoch_ms_empty():
    """Empty series returns empty series."""
    s = pd.Series([], dtype="int64")
    out = _epoch_ms(s)
    assert len(out) == 0


# ----------------------------------------------------------------------
# parse_funding_csv
# ----------------------------------------------------------------------
def test_parse_funding_csv_basic():
    """Parse a minimal valid funding CSV."""
    csv = """calc_time,funding_interval_hours,last_funding_rate
1700000000000,8,0.0001
1700000008000,8,0.0002
"""
    df = parse_funding_csv(csv, "BTC/USDT:USDT")
    assert len(df) == 2
    assert list(df.columns) == ["timestamp", "datetime", "fundingRate", "symbol", "funding_interval_hours"]
    assert df["symbol"].iloc[0] == "BTC/USDT:USDT"
    assert df["fundingRate"].iloc[0] == 0.0001


def test_parse_funding_csv_missing_columns():
    """Missing required columns raises RuntimeError."""
    csv = """calc_time,funding_interval_hours
1700000000000,8
"""
    with pytest.raises(RuntimeError, match="missing columns"):
        parse_funding_csv(csv, "BTCUSDT")


# ----------------------------------------------------------------------
# parse_klines_csv
# ----------------------------------------------------------------------
def test_parse_klines_csv_basic():
    """Parse a minimal valid klines CSV (no header)."""
    csv = """1700000000000,100,101,99,100.5,1000,100500,50,0
17000086400000,101,102,100,101.5,1100,111650,55,0
"""
    df = parse_klines_csv(csv, "BTC/USDT", "spot")
    assert len(df) == 2
    assert list(df.columns) == [
        "timestamp", "datetime", "open", "high", "low", "close",
        "volume", "quote_volume", "trades", "symbol", "market"
    ]
    assert df["symbol"].iloc[0] == "BTC/USDT"
    assert df["market"].iloc[0] == "spot"


def test_parse_klines_csv_with_header():
    """Parse klines CSV with header row."""
    csv = """open_time,open,high,low,close,volume,close_time,quote_volume,trades,taker_buy_base,taker_buy_quote,ignore
1700000000000,100,101,99,100.5,1000,100500,50,0,0,0,0
17000086400000,101,102,100,101.5,1100,111650,55,0,0,0,0
"""
    df = parse_klines_csv(csv, "BTCUSDT", "perp")
    assert len(df) == 2
    assert df["market"].iloc[0] == "perp"


def test_parse_klines_csv_too_few_columns():
    """Less than 9 columns raises RuntimeError."""
    csv = """1,2,3,4,5,6,7,8
"""
    with pytest.raises(RuntimeError, match="columns, expected >="):
        parse_klines_csv(csv, "BTCUSDT", "spot")


# ----------------------------------------------------------------------
# _month_keys
# ----------------------------------------------------------------------
def test_month_keys_filters_window():
    """Only keys within the inclusive YYYY-MM window are kept."""
    keys = [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2020-01.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2020-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-01.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-06.zip",
    ]
    out = _month_keys(keys, "2020-03", "2021-03")
    assert out == [
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2020-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2021-01.zip",
    ]


def test_month_keys_empty_result():
    """No keys in window returns empty list."""
    keys = ["data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-2020-01.zip"]
    out = _month_keys(keys, "2021-01", "2021-12")
    assert out == []


# ----------------------------------------------------------------------
# validate_funding
# ----------------------------------------------------------------------
def test_validate_funding_empty():
    """Empty frame returns minimal dict."""
    df = pd.DataFrame(columns=["datetime", "fundingRate", "funding_interval_hours"])
    out = validate_funding(df)
    assert out == {"rows": 0}


def test_validate_funding_basic():
    """Basic validation on a regular 8h series."""
    ts = pd.date_range("2024-01-01", periods=10, freq="8h", tz="UTC")
    df = pd.DataFrame({
        "datetime": ts,
        "fundingRate": [0.0001] * 10,
        "funding_interval_hours": [8] * 10,
    })
    out = validate_funding(df)
    assert out["rows"] == 10
    assert out["gap_count"] == 0
    assert out["funding_rate_mean"] == 0.0001
    assert out["distinct_funding_intervals_hours"] == [8]


def test_validate_funding_detects_gap():
    """A gap larger than tolerance is detected."""
    ts = pd.to_datetime([
        "2024-01-01T00:00:00Z",
        "2024-01-01T08:00:00Z",
        "2024-01-02T00:00:00Z",  # 16h gap (missing one 8h period)
    ], utc=True)
    df = pd.DataFrame({
        "datetime": ts,
        "fundingRate": [0.0001, 0.0001, 0.0001],
        "funding_interval_hours": [8, 8, 8],
    })
    out = validate_funding(df)
    assert out["gap_count"] == 1
    assert out["missing_periods_at_8h"] == 1


# ----------------------------------------------------------------------
# validate_klines
# ----------------------------------------------------------------------
def test_validate_klines_empty():
    """Empty frame returns minimal dict."""
    df = pd.DataFrame(columns=["datetime", "close"])
    out = validate_klines(df)
    assert out == {"rows": 0}


def test_validate_klines_basic():
    """Basic validation on daily klines."""
    ts = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
    df = pd.DataFrame({
        "datetime": ts,
        "close": [100, 101, 102, 103, 104],
    })
    out = validate_klines(df)
    assert out["rows"] == 5
    assert out["distinct_calendar_days"] == 5
    assert out["non_positive_close_rows"] == 0


def test_validate_klines_non_positive_close():
    """Non-positive close prices are counted."""
    ts = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    df = pd.DataFrame({
        "datetime": ts,
        "close": [100, 0, -1],
    })
    out = validate_klines(df)
    assert out["non_positive_close_rows"] == 2


# ----------------------------------------------------------------------
# _daily_close
# ----------------------------------------------------------------------
def test_daily_close_last_per_day():
    """Returns the last close of each UTC calendar day."""
    ts = pd.to_datetime([
        "2024-01-01T10:00:00Z",
        "2024-01-01T15:00:00Z",
        "2024-01-02T10:00:00Z",
    ], utc=True)
    df = pd.DataFrame({"datetime": ts, "close": [100, 101, 102]})
    out = _daily_close(df)
    assert len(out) == 2
    assert out.iloc[0] == 101  # last of 2024-01-01
    assert out.iloc[1] == 102  # last of 2024-01-02


def test_daily_close_deduplicates_same_timestamp():
    """Duplicate timestamps keep the last."""
    ts = pd.to_datetime([
        "2024-01-01T10:00:00Z",
        "2024-01-01T10:00:00Z",  # duplicate
        "2024-01-02T10:00:00Z",
    ], utc=True)
    df = pd.DataFrame({"datetime": ts, "close": [100, 101, 102]})
    out = _daily_close(df)
    assert len(out) == 2
    assert out.iloc[0] == 101  # last of duplicates kept


# ----------------------------------------------------------------------
# build_carry_path
# ----------------------------------------------------------------------
def test_build_carry_path_basic():
    """Constructs carry path from funding, spot, perp."""
    dates = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
    funding = pd.DataFrame({
        "datetime": dates,
        "fundingRate": [0.0001] * 5,
    })
    spot = pd.DataFrame({
        "datetime": dates,
        "close": [100, 101, 102, 103, 104],
    })
    perp = pd.DataFrame({
        "datetime": dates,
        "close": [100.5, 101.5, 102.5, 103.5, 104.5],
    })
    path = build_carry_path(funding, spot, perp)
    assert len(path) == 4  # first row dropped due to pct_change NaN
    assert "funding_cashflow" in path.columns
    assert "spot_return" in path.columns
    assert "perp_return" in path.columns
    assert "basis_convergence" in path.columns
    assert "gross_carry" in path.columns
    assert "basis_close" in path.columns


def test_build_carry_path_funding_summed_per_day():
    """Multiple funding periods per day are summed."""
    dates = pd.to_datetime([
        "2024-01-01T00:00:00Z",
        "2024-01-01T08:00:00Z",
        "2024-01-01T16:00:00Z",
        "2024-01-02T00:00:00Z",
        "2024-01-02T08:00:00Z",
        "2024-01-02T16:00:00Z",
    ], utc=True)
    funding = pd.DataFrame({
        "datetime": dates,
        "fundingRate": [0.0001] * 6,
    })
    spot = pd.DataFrame({
        "datetime": pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC"),
        "close": [100, 101, 102],
    })
    perp = pd.DataFrame({
        "datetime": pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC"),
        "close": [100.5, 101.5, 102.5],
    })
    path = build_carry_path(funding, spot, perp)
    # First output row is for 2024-01-02 (2024-01-01 dropped due to NaN returns)
    # 2024-01-02 has 3 funding periods -> funding_cashflow = 0.0003
    assert abs(path["funding_cashflow"].iloc[0] - 0.0003) < 1e-10
    # Path has at least 2 rows (2024-01-02 and 2024-01-03)
    assert len(path) >= 2


# ----------------------------------------------------------------------
# carry_path_stats
# ----------------------------------------------------------------------
def test_carry_path_stats_empty():
    """Empty path returns rows=0."""
    df = pd.DataFrame(columns=["gross_carry", "funding_cashflow", "basis_convergence"])
    df.index = pd.DatetimeIndex([], tz="UTC")
    out = carry_path_stats(df)
    assert out == {"rows": 0}


def test_carry_path_stats_basic():
    """Computes annualized stats correctly."""
    dates = pd.date_range("2024-01-01", periods=252, freq="D", tz="UTC")
    df = pd.DataFrame({
        "gross_carry": [0.001] * 252,
        "funding_cashflow": [0.0005] * 252,
        "basis_convergence": [0.0005] * 252,
    }, index=dates)
    out = carry_path_stats(df)
    assert out["rows"] == 252
    assert abs(out["gross_carry_annualized"] - 0.001 * 365) < 1e-10
    assert abs(out["funding_annualized"] - 0.0005 * 365) < 1e-10
    assert abs(out["basis_annualized"] - 0.0005 * 365) < 1e-10
    assert out["positive_day_fraction"] == 1.0
    assert "per_year" in out
    assert "2024" in out["per_year"]


# ----------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------
def test_constants():
    """Constants have expected values."""
    assert FUNDING_INTERVAL_HOURS == 8
    assert GAP_TOLERANCE_SECONDS == 60
