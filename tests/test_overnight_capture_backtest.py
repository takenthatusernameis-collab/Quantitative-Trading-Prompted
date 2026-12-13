"""Offline tests for the Cycle 880 overnight-session capture candidate.

No network access, no writes to data/ or config/: the tests only exercise the
pure helpers of research/overnight_capture_backtest.py plus the shared
walk-forward generator and a read-only check of the committed price cache.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "research"))

from research import overnight_capture_backtest as tool
from research.overnight_capture_backtest import (
    UNIVERSE,
    apply_costs,
    common_calendar,
    leg_metrics,
    load_cached_ohlc,
    session_returns,
    turnover_units,
)
from src.evaluation.sharpe import sharpe_ratio
from src.evaluation.walkforward import generate_walkforward_splits


def _frame(rows: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A tiny synthetic OHLC frame with a known overnight/intraday split."""
    idx = pd.date_range("2020-01-01", periods=rows, freq="B", tz="UTC")
    close = pd.DataFrame(
        {s: np.linspace(100.0, 100.0 + rows, rows) for s in UNIVERSE}, index=idx
    )
    open_ = close * 1.01
    return open_, close


def test_session_returns_overnight_uses_previous_close() -> None:
    open_, close = _frame()
    legs = session_returns(open_, close)
    on = legs["overnight"].iloc[1]
    expected = open_.iloc[1] / close.iloc[0] - 1.0
    pd.testing.assert_series_equal(on, expected, check_names=False)
    assert legs["overnight"].iloc[0].eq(0.0).all()


def test_session_legs_decompose_exactly_into_close_to_close() -> None:
    open_, close = _frame()
    legs = session_returns(open_, close)
    recombined = (1.0 + legs["overnight"]) * (1.0 + legs["intraday"]) - 1.0
    assert float((recombined.iloc[1:] - legs["close_to_close"].iloc[1:]).abs().max().max()) < 1e-12


def test_turnover_units_per_session_and_one_off() -> None:
    per = turnover_units(4, 2.0)
    assert list(per) == [2.0, 2.0, 2.0, 2.0]
    one = turnover_units(4, 0.0, one_off=True)
    assert list(one) == [1.0, 0.0, 0.0, 0.0]


def test_apply_costs_subtracts_turnover_times_bps() -> None:
    gross = pd.Series([0.01, -0.02, 0.0], index=pd.RangeIndex(3))
    turn = pd.Series([2.0, 2.0, 2.0], index=pd.RangeIndex(3))
    net = apply_costs(gross, turn, 3.0)
    expected = gross - 2.0 * 3.0 / 10000.0
    pd.testing.assert_series_equal(net, expected, check_names=False)


def test_leg_metrics_reports_explicit_turnover_and_trade_count() -> None:
    idx = pd.date_range("2020-01-01", periods=5, freq="B", tz="UTC")
    ret = pd.Series(np.linspace(-0.01, 0.01, 5), index=idx)
    w = pd.DataFrame(1.0 / 3.0, index=idx, columns=UNIVERSE)
    turn = pd.Series(2.0, index=idx)
    m = leg_metrics(ret, w, turn)
    assert m["annualized_turnover"] == pytest.approx(2.0 * 252)
    assert m["trade_count"] == 5
    assert "canonical_sharpe" in m


def test_walkforward_fold_count_is_33() -> None:
    splits = generate_walkforward_splits(
        "2000-05-26", "2026-10-16", 10.0, 12.0, 6.0, 21, 21
    )
    assert len(splits) == 33
    assert splits[0]["test_start"] == "2010-02-22"
    assert splits[-1]["test_end"] == "2026-07-23"


def test_cached_ohlc_is_readable_and_clean() -> None:
    frames = {s: load_cached_ohlc(s) for s in UNIVERSE}
    for s, df in frames.items():
        assert df[["Open", "Close"]].notna().all().all(), s
        assert df.index.duplicated().sum() == 0, s
    cal = common_calendar(frames)
    assert str(cal.min().date()) == "2000-05-26"
    assert len(cal) == 6637


# ----------------------------------------------------------------------
# Synthetic seam coverage (session 6, run 49096899894): originals above
# retained verbatim; below only tmp_path / monkeypatched seams are used.
# ----------------------------------------------------------------------
def test_frozen_config_constants_are_pinned() -> None:
    assert tool.UNIVERSE == ["SPY", "QQQ", "IWM"]
    assert tool.START_DATE == "2000-05-26"
    assert tool.END_DATE == "2026-10-16"
    assert tool.COST_ROWS_BPS == [3.0, 5.0, 10.0]
    assert tool.DECISION_BPS == 3.0
    assert tool.N_TRIALS == 3
    assert tool.GATE_SHARPE == 0.9
    assert tool.GATE_FOLD_RATE == 0.5
    assert tool.GATE_TRADES == 100
    assert tool.N_BOOTSTRAP == 1000
    assert tool.BLOCK_SIZE == 22
    assert tool.SEED == 42
    assert tool.COMMISSION_BPS == pytest.approx(0.0001)
    assert tool.SLIPPAGE_BPS == pytest.approx(0.0002)
    assert tool.REPO_COST_BPS == pytest.approx(3.0)
    assert tool.RF_ANNUAL == pytest.approx(0.02)
    assert tool.CONFIG_PATH == REPO_ROOT / "config" / "overnight_capture_001.yaml"
    assert tool.RAW_DIR == REPO_ROOT / "data" / "raw"


def test_session_returns_intraday_first_row_not_zeroed_and_inputs_unmutated() -> None:
    open_, close = _frame()
    open_before, close_before = open_.copy(), close.copy()
    legs = session_returns(open_, close)
    assert list(legs) == ["overnight", "intraday", "close_to_close"]
    expected_intra_first = close_before.iloc[0] / open_before.iloc[0] - 1.0
    pd.testing.assert_series_equal(
        legs["intraday"].iloc[0], expected_intra_first, check_names=False
    )
    assert not legs["intraday"].iloc[0].eq(0.0).all()
    pd.testing.assert_frame_equal(open_, open_before)
    pd.testing.assert_frame_equal(close, close_before)


def test_session_returns_single_row_degenerate() -> None:
    idx = pd.date_range("2020-01-01", periods=1, freq="B", tz="UTC")
    open_ = pd.DataFrame({"SPY": [110.0]}, index=idx)
    close = pd.DataFrame({"SPY": [100.0]}, index=idx)
    legs = session_returns(open_, close)
    assert legs["overnight"].iloc[0, 0] == 0.0
    assert legs["close_to_close"].iloc[0, 0] == 0.0
    assert legs["intraday"].iloc[0, 0] == pytest.approx(100.0 / 110.0 - 1.0)


def test_turnover_units_edges() -> None:
    assert list(turnover_units(0, 2.0)) == []
    # one_off with n=0 still emits the single entry-unit (quirk pin).
    assert list(turnover_units(0, 2.0, one_off=True)) == [1.0]
    assert list(turnover_units(1, 9.0, one_off=True)) == [1.0]
    assert list(turnover_units(3, -1.5)) == [-1.5, -1.5, -1.5]
    assert list(turnover_units(3, 2.0).index) == [0, 1, 2]


def test_apply_costs_missing_extra_and_zero_bps() -> None:
    idx = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    gross = pd.Series([0.01, -0.02, 0.0], index=idx)
    gross_before = gross.copy()
    partial = pd.Series([2.0], index=[idx[0]])
    net = apply_costs(gross, partial, 3.0)
    assert net.iloc[0] == pytest.approx(0.01 - 2.0 * 3.0 / 10000.0)
    assert net.iloc[1] == pytest.approx(-0.02)
    assert net.iloc[2] == pytest.approx(0.0)
    assert list(net.index) == list(idx)
    pd.testing.assert_series_equal(gross, gross_before)
    pd.testing.assert_series_equal(apply_costs(gross, partial, 0.0), gross, check_names=False)
    extra = pd.Series([2.0, 2.0, 2.0, 99.0], index=[*idx, idx[0] + pd.Timedelta(days=30)])
    assert apply_costs(gross, extra, 3.0).iloc[1] == pytest.approx(-0.02 - 2.0 * 3.0 / 10000.0)


def test_leg_metrics_trade_count_threshold_boundary() -> None:
    idx = pd.date_range("2020-01-01", periods=5, freq="B", tz="UTC")
    ret = pd.Series([0.01, -0.01, 0.01, 0.02, -0.01], index=idx)
    w = pd.DataFrame(1.0 / 3.0, index=idx, columns=UNIVERSE)
    turn = pd.Series([0.0, 1e-11, 1e-10, 1.1e-10, 2.0], index=idx)
    m = leg_metrics(ret, w, turn)
    assert m["trade_count"] == 2
    assert m["avg_daily_turnover"] == pytest.approx(float(turn.mean()))
    assert m["annualized_turnover"] == pytest.approx(float(turn.mean()) * 252)
    assert m["canonical_sharpe"] == pytest.approx(float(sharpe_ratio(ret)))


def test_leg_metrics_missing_and_zero_turnover() -> None:
    idx = pd.date_range("2020-01-01", periods=5, freq="B", tz="UTC")
    ret = pd.Series([0.01, -0.01, 0.01, 0.02, -0.01], index=idx)
    w = pd.DataFrame(1.0 / 3.0, index=idx, columns=UNIVERSE)
    zero = leg_metrics(ret, w, pd.Series(0.0, index=idx))
    assert zero["avg_daily_turnover"] == 0.0
    assert zero["annualized_turnover"] == 0.0
    assert zero["trade_count"] == 0
    partial = leg_metrics(ret, w, pd.Series([2.0], index=[idx[0]]))
    assert partial["avg_daily_turnover"] == pytest.approx(2.0 / 5)
    assert partial["trade_count"] == 1


def _synthetic_frame(dates: list[str]) -> pd.DataFrame:
    idx = pd.DatetimeIndex(pd.to_datetime(dates)).tz_localize("UTC")
    return pd.DataFrame({"Open": [1.0] * len(dates)}, index=idx)


def test_common_calendar_inclusive_bounds_and_intersection() -> None:
    a = _synthetic_frame(["2000-05-25", "2000-05-26", "2026-10-16", "2026-10-17"])
    cal = common_calendar({"A": a})
    assert [str(d.date()) for d in cal] == ["2000-05-26", "2026-10-16"]
    both = common_calendar(
        {
            "A": _synthetic_frame(["2001-01-02", "2001-01-03"]),
            "B": _synthetic_frame(["2001-01-03", "2001-01-04"]),
        }
    )
    assert [str(d.date()) for d in both] == ["2001-01-03"]


def test_common_calendar_disjoint_and_empty_dict() -> None:
    disjoint = common_calendar(
        {"A": _synthetic_frame(["2001-01-02"]), "B": _synthetic_frame(["2001-01-03"])}
    )
    assert len(disjoint) == 0
    assert common_calendar({}) is None


def test_load_cached_ohlc_dedups_sorts_and_subsets_columns(tmp_path, monkeypatch) -> None:
    idx = pd.DatetimeIndex(
        pd.to_datetime(["2020-01-03", "2020-01-02", "2020-01-02"])
    ).tz_localize("UTC")
    df = pd.DataFrame(
        {
            "Open": [3.0, 2.0, 99.0],
            "High": [3.0, 2.0, 99.0],
            "Low": [3.0, 2.0, 99.0],
            "Close": [3.0, 2.0, 99.0],
            "Volume": [1, 1, 1],
        },
        index=idx,
    )
    df.to_parquet(tmp_path / "SPY.parquet")
    monkeypatch.setattr(tool, "RAW_DIR", tmp_path)
    out = load_cached_ohlc("SPY")
    assert list(out.columns) == ["Open", "High", "Low", "Close"]
    assert [str(d.date()) for d in out.index] == ["2020-01-02", "2020-01-03"]
    assert out["Close"].tolist() == [2.0, 3.0]


def test_load_cached_ohlc_naive_index_localized_to_utc(tmp_path, monkeypatch) -> None:
    idx = pd.DatetimeIndex(pd.to_datetime(["2020-01-03", "2020-01-02", "2020-01-02"]))
    df = pd.DataFrame(
        {"Open": [3.0, 2.0, 99.0], "High": [3.0, 2.0, 99.0],
         "Low": [3.0, 2.0, 99.0], "Close": [3.0, 2.0, 99.0]},
        index=idx,
    )
    df.to_parquet(tmp_path / "QQQ.parquet")
    monkeypatch.setattr(tool, "RAW_DIR", tmp_path)
    out = load_cached_ohlc("QQQ")
    assert str(out.index.tz) == "UTC"
    assert out["Close"].tolist() == [2.0, 3.0]


def test_sha_truncates_to_12_and_missing_raises(tmp_path) -> None:
    import hashlib as _hashlib

    p = tmp_path / "blob.bin"
    p.write_bytes(b"overnight")
    assert tool._sha(p) == _hashlib.sha256(b"overnight").hexdigest()[:12]
    assert len(tool._sha(p)) == 12
    with pytest.raises(FileNotFoundError):
        tool._sha(tmp_path / "missing.bin")


def test_git_hash_success_nonzero_and_exception(monkeypatch) -> None:
    calls: list[tuple] = []

    class _Done:
        def __init__(self, returncode: int, stdout: str) -> None:
            self.returncode = returncode
            self.stdout = stdout

    def fake_ok(*args, **kwargs):
        calls.append((args, kwargs))
        return _Done(0, "  abc1234\n")

    monkeypatch.setattr(tool.subprocess, "run", fake_ok)
    assert tool._git_hash() == "abc1234"
    args, kwargs = calls[0]
    assert list(args[0]) == ["git", "rev-parse", "--short", "HEAD"]
    assert kwargs["check"] is False
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["cwd"] == tool.REPO_ROOT

    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **k: _Done(1, "nope"))
    assert tool._git_hash() == "unknown"

    def boom(*args, **kwargs):
        raise OSError("git missing")

    monkeypatch.setattr(tool.subprocess, "run", boom)
    assert tool._git_hash() == "unknown"
