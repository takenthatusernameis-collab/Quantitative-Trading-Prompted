"""First regression tests for ``research/run_microcap_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read, no network. The module is an exploratory diagnostic with no alpha
claims; these tests pin mechanics only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import run_microcap_exploratory as mod


def _prices(periods: int = 300) -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=periods)
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            sym: 50.0 * np.exp(np.cumsum(rng.normal(0.0004, 0.012, periods)))
            for sym in ["AAA", "BBB", "CCC", "DDD"]
        },
        index=idx,
    )


def test_constants_and_universe():
    assert len(mod.CANDIDATE_TICKERS) == len(set(mod.CANDIDATE_TICKERS))
    assert set(mod.CIK_BY_TICKER).issubset(set(mod.CANDIDATE_TICKERS))
    assert mod.LOOKBACK == 252 and mod.SKIP == 21 and mod.TOP_FRACTION == 0.5


def test_compute_momentum_closed_form():
    p = pd.DataFrame({"a": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]}, index=range(6))
    # lookback=2, skip=1
    m = mod.compute_momentum(p, lookback=2, skip=1)
    # at index 3: price(t-skip=2)=12, price(t-skip-lookback=0)=10 -> 0.2
    assert abs(m.iloc[3, 0] - 0.2) < 1e-12
    assert m.iloc[:3].isna().all().all()


def test_compute_momentum_empty():
    assert mod.compute_momentum(pd.DataFrame()).empty


def test_rank_assets():
    m = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    r = mod.rank_assets(m)
    assert r.shape == m.shape
    assert (r.iloc[0] == pd.Series({"a": 1.0, "b": 2.0})).all()


def test_select_top_empty():
    empty = pd.DataFrame()
    out = mod.select_top(empty)
    assert out.empty


def test_select_top_small_universe_single_best():
    m = pd.DataFrame({"a": [0.1, 0.5], "b": [0.2, 0.1]})
    mask = mod.select_top(m, top_fraction=0.5)
    # n=2 <5 -> single best per row
    assert mask.iloc[0]["b"] is True or mask.iloc[0]["b"] == True
    assert mask.iloc[1]["a"] is True or mask.iloc[1]["a"] == True
    assert int(mask.sum(axis=1).max()) == 1


def test_select_top_large_universe_top_fraction():
    rng = np.random.default_rng(1)
    cols = [f"c{i}" for i in range(10)]
    m = pd.DataFrame(rng.normal(size=(5, 10)), columns=cols)
    mask = mod.select_top(m, top_fraction=0.5)
    assert mask.shape == m.shape
    assert (mask.sum(axis=1) >= 1).all()


def test_build_weights_shape_and_no_nan():
    prices = _prices()
    w = mod.build_weights(prices)
    assert w.shape == prices.shape
    assert not w.isna().any().any()
    # weights sum to <=1
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_build_point_in_time_shares_empty():
    s = mod.build_point_in_time_shares(pd.DataFrame())
    assert s.empty


def test_build_point_in_time_shares_basic():
    sec = pd.DataFrame(
        {
            "end": pd.to_datetime(["2020-03-31", "2020-06-30"]),
            "filed": pd.to_datetime(["2020-04-15", "2020-07-20"]),
            "val": [1000.0, 1100.0],
        }
    )
    s = mod.build_point_in_time_shares(sec)
    assert not s.empty
    # before first filing -> NaN dropped
    assert s.index.min() == pd.Timestamp("2020-04-15")
    assert s.iloc[-1] == 1100.0


def test_align_market_cap():
    idx = pd.bdate_range("2020-01-01", periods=5)
    prices = {"A": pd.Series([10.0, 11.0, 12.0, 13.0, 14.0], index=idx, name="A")}
    shares = {"A": pd.Series([100.0], index=[idx[0]], name="shares")}
    mcap = mod.align_market_cap(prices, shares)
    assert mcap.shape[1] == 1
    assert mcap.iloc[0, 0] == 1000.0


def test_summarize_keys():
    prices = _prices(50)
    mcap = prices * 1e6
    weights = mod.build_weights(prices)
    stats = mod.summarize(prices, mcap, weights)
    assert "price_days" in stats
    assert "mcap_buckets" in stats
    assert stats["price_days"] == len(prices)


def test_fail_closed_bucket():
    prices = _prices(5)
    mcap = pd.DataFrame()
    weights = pd.DataFrame(index=prices.index, columns=prices.columns, dtype=float).fillna(0.0)
    stats = mod.summarize(prices, mcap, weights)
    assert stats["universe_size_max"] == 0


class _FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_fetch_sec_shares_fallback_concept_and_filtering(monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=None):
        seen["url"] = url
        return _FakeResponse(200, {"facts": {"us-gaap": {
            "CommonStockSharesIssued": {"units": {"shares": [
                {"end": "2020-03-31", "filed": "2020-04-15", "val": 100},
                {"end": "2020-03-31", "filed": "2020-04-15", "val": 100},
                {"end": "2020-06-30", "filed": "2020-07-20", "val": None},
                {"end": "2020-06-30", "val": 200},
                {"end": "2020-09-30", "filed": "2020-10-15", "val": 300},
            ]}}}}})

    monkeypatch.setattr(mod.requests, "get", fake_get)
    df = mod.fetch_sec_shares(320193)
    assert seen["url"].endswith("CIK0000320193.json")  # zero-padded CIK
    assert list(df["val"]) == [100.0, 300.0]  # dupes dropped, missing filed/val filtered
    assert list(df["end"]) == sorted(df["end"])


def test_fetch_sec_shares_fail_closed(monkeypatch):
    empty_cols = ["end", "filed", "val"]
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: _FakeResponse(500))
    df = mod.fetch_sec_shares(320193)
    assert df.empty and list(df.columns) == empty_cols

    def boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(mod.requests, "get", boom)
    assert mod.fetch_sec_shares(320193).empty

    monkeypatch.setattr(
        mod.requests, "get",
        lambda *a, **k: _FakeResponse(200, {"facts": {"us-gaap": {}}}),
    )
    assert mod.fetch_sec_shares(320193).empty


def test_fetch_price_close_multindex_and_fail_closed(monkeypatch):
    idx = pd.date_range("2024-01-01", periods=3, tz="America/New_York")
    cols = pd.MultiIndex.from_tuples([("Close", "AAPL"), ("Open", "AAPL")])
    frame = pd.DataFrame([[10.0, 9.0], [11.0, 10.0], [12.0, 11.0]], index=idx, columns=cols)
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: frame)
    s = mod.fetch_price_close("AAPL", "2024-01-01", "2024-01-04")
    assert list(s) == [10.0, 11.0, 12.0]
    assert s.name == "AAPL" and s.index.tz is None

    def boom(*a, **k):
        raise RuntimeError("yfinance down")

    monkeypatch.setattr(mod.yf, "download", boom)
    assert mod.fetch_price_close("AAPL", "2024-01-01", "2024-01-04").empty
    monkeypatch.setattr(mod.yf, "download", lambda *a, **k: pd.DataFrame())
    assert mod.fetch_price_close("AAPL", "2024-01-01", "2024-01-04").empty


def test_pit_shares_revision_dedup_keep_last():
    sec = pd.DataFrame({
        "end": pd.to_datetime(["2020-03-31", "2020-03-31", "2020-06-30"]),
        "filed": pd.to_datetime(["2020-04-15", "2020-04-20", "2020-07-20"]),
        "val": [100.0, 111.0, 200.0],
    })
    s = mod.build_point_in_time_shares(sec)
    # Same period-end: only the later filing (111) survives, from its filed date.
    assert s.index.min() == pd.Timestamp("2020-04-20")
    assert s.loc["2020-06-30"] == 111.0  # forward-filled to period-end max
    assert s.index.max() == pd.Timestamp("2020-07-20")  # enlarged by filed-date assignment
    assert s.loc["2020-07-20"] == 200.0
    assert pd.Timestamp("2020-07-19") not in s.index  # gap: range ends at end.max()


def test_select_top_large_exact_threshold():
    mom = pd.DataFrame({
        "a": [0.0, 6.0], "b": [1.0, 5.0], "c": [2.0, 4.0],
        "d": [3.0, 3.0], "e": [4.0, 2.0], "f": [5.0, 1.0],
    })
    # ranks 1..6; thr = 6 * (1 - 0.5) = 3 -> ranks >= 3 selected.
    mask = mod.select_top(mom, top_fraction=0.5)
    expected = pd.DataFrame({
        "a": [False, True], "b": [False, True], "c": [True, True],
        "d": [True, True], "e": [True, False], "f": [True, False],
    }, index=mom.index)
    pd.testing.assert_frame_equal(mask, expected)


def test_build_weights_shift_and_exact():
    prices = pd.DataFrame(
        {"a": [10.0, 10, 10, 20, 20, 20], "b": [10.0, 10, 10, 10, 10, 10]},
        index=range(6),
    )
    w = mod.build_weights(prices, lookback=2, skip=1)
    # Momentum first non-NaN at row 3 ("a" wins); weights are shifted one day.
    assert w.iloc[:4].sum(axis=1).eq(0).all()
    assert (w.iloc[4:] == pd.DataFrame({"a": [1.0, 1.0], "b": [0.0, 0.0]}, index=[4, 5])).all().all()


def test_summarize_bucket_boundaries_and_turnover():
    idx = pd.bdate_range("2020-01-01", periods=3)
    cols = ["m", "l", "mid", "s", "mic", "nan"]
    prices = pd.DataFrame(1.0, index=idx, columns=cols)
    prices["nan"] = np.nan
    mcap = pd.DataFrame({
        "m": [200e9] * 3, "l": [10e9] * 3, "mid": [2e9] * 3,
        "s": [300e6] * 3, "mic": [1e6] * 3, "nan": [np.nan] * 3,
    }, index=idx)
    weights = pd.DataFrame(0.0, index=idx, columns=cols)
    weights.iloc[1, 0] = 1.0
    weights.iloc[2, 0], weights.iloc[2, 1] = 0.5, 0.5
    stats = mod.summarize(prices, mcap, weights)
    assert stats["mcap_buckets"] == {"Mega": 1, "Large": 1, "Mid": 1, "Small": 1, "Micro": 1, "NaN": 1}
    assert stats["universe_size_max"] == 5
    assert stats["avg_active_positions"] == 1.0
    # daily |diff| sums: row0 NaN->0 (skipna), row1 1.0, row2 1.0
    assert abs(stats["avg_daily_turnover"] - 2 / 3) < 1e-12
    assert stats["p95_daily_turnover"] == 1.0


def test_write_report_tmp_path(monkeypatch, tmp_path):
    target = tmp_path / "report.md"
    monkeypatch.setattr(mod, "REPORT_PATH", target)
    idx = pd.bdate_range("2020-01-01", periods=3)
    prices = pd.DataFrame({"A": [1.0, 1.0, 1.0]}, index=idx)
    mcap = prices * 2e9
    weights = pd.DataFrame({"A": [0.0, 1.0, 1.0]}, index=idx)
    stats = mod.summarize(prices, mcap, weights)
    mod.write_report(stats, mcap, prices, weights, {"A": 3, "ZZZ": 0})
    text = target.read_text()
    assert "NO TRADABLE EDGE CLAIMED" in text
    assert "Mid" in text and "ZZZ" in text  # bucket + uncovered ticker listed


def test_main_empty_and_synthetic(monkeypatch):
    monkeypatch.setattr(mod, "build_universe", lambda start, end: ({}, {}, {}))
    monkeypatch.setattr(mod, "align_market_cap", lambda prices, shares: pd.DataFrame())
    assert mod.main() is None  # fail-closed early return, no report written

    prices = _prices(300)
    captured = {}
    monkeypatch.setattr(mod, "build_universe", lambda start, end: (
        {t: prices[t] for t in prices.columns}, {}, {t: 1 for t in prices.columns}))
    monkeypatch.setattr(mod, "align_market_cap", lambda p, s: prices * 1e6)
    monkeypatch.setattr(mod, "write_report", lambda *a: captured.update(called=True))
    assert mod.main() is None
    assert captured.get("called") is True
