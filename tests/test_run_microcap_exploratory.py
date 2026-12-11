"""First regression tests for ``research/run_microcap_exploratory.py``.

Synthetic only: no canonical cache/state read, no writes, no ``data/raw``
read, no network. The module is an exploratory diagnostic with no alpha
claims; these tests pin mechanics only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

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
