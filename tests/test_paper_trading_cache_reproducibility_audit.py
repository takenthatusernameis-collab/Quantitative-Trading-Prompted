import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "research"))

import paper_trading_cache_reproducibility_audit as mod


def test_safe_symbol():
    assert mod._safe_symbol("BTC/USDT") == "BTC-USDT"
    assert mod._safe_symbol("a=b") == "a-b"


def test_symbol_frontier_missing_returns_none(tmp_path):
    assert mod.symbol_frontier(tmp_path, "FOO") is None


def test_symbol_frontier_reads_max_date(tmp_path):
    idx = pd.to_datetime(["2024-01-02", "2024-01-05"])
    df = pd.DataFrame({"x": [1, 2]}, index=idx)
    df.to_parquet(tmp_path / "FOO.parquet")
    assert mod.symbol_frontier(tmp_path, "FOO") == "2024-01-05"


def test_symbol_frontier_empty_returns_none(tmp_path):
    df = pd.DataFrame({"x": []}, index=pd.DatetimeIndex([]))
    df.to_parquet(tmp_path / "FOO.parquet")
    assert mod.symbol_frontier(tmp_path, "FOO") is None


def test_cache_frontier_min_across_symbols(tmp_path):
    for sym, d in [("A", "2024-01-10"), ("B", "2024-01-05")]:
        idx = pd.to_datetime([d])
        pd.DataFrame({"x": [1]}, index=idx).to_parquet(tmp_path / f"{sym}.parquet")
    assert mod.cache_frontier(tmp_path, ["A", "B"]) == "2024-01-05"


def test_cache_frontier_none_if_missing_symbol(tmp_path):
    idx = pd.to_datetime(["2024-01-10"])
    pd.DataFrame({"x": [1]}, index=idx).to_parquet(tmp_path / "A.parquet")
    assert mod.cache_frontier(tmp_path, ["A", "B"]) is None


def test_state_frontier(tmp_path):
    state = {"cumulative_dates": ["2024-01-02", "2024-01-05"]}
    assert mod.state_frontier(state) == "2024-01-05"
    assert mod.state_frontier({"cumulative_dates": []}) is None


def test_missing_sessions_filters_after_frontier(tmp_path):
    for sym, d in [("A", "2024-01-05"), ("B", "2024-01-05")]:
        idx = pd.to_datetime([d])
        pd.DataFrame({"x": [1]}, index=idx).to_parquet(tmp_path / f"{sym}.parquet")
    state = {"cumulative_dates": ["2024-01-03", "2024-01-04", "2024-01-06"]}
    # cache_frontier uses default RAW_DIR; override via monkeypatch not needed: pass symbols only
    # missing_sessions calls cache_frontier(symbols=symbols) which uses default raw_dir=RAW_DIR.
    # Instead test build with raw_dir not supported; monkeypatch RAW_DIR.
    mod.RAW_DIR = tmp_path
    assert mod.missing_sessions(state, symbols=["A", "B"]) == ["2024-01-06"]


def test_build_audit_reproducible_flag(tmp_path):
    for sym in ["A", "B"]:
        idx = pd.to_datetime(["2024-01-10"])
        pd.DataFrame({"x": [1]}, index=idx).to_parquet(tmp_path / f"{sym}.parquet")
    mod.RAW_DIR = tmp_path
    state = {"cumulative_dates": ["2024-01-09", "2024-01-10"]}
    audit = mod.build_audit(state=state, symbols=["A", "B"])
    assert audit["state_frontier"] == "2024-01-10"
    assert audit["cache_frontier"] == "2024-01-10"
    assert audit["missing_count"] == 0
    assert audit["reproducible_from_committed_cache"] is True


def test_build_audit_gap(tmp_path):
    for sym in ["A", "B"]:
        idx = pd.to_datetime(["2024-01-05"])
        pd.DataFrame({"x": [1]}, index=idx).to_parquet(tmp_path / f"{sym}.parquet")
    mod.RAW_DIR = tmp_path
    state = {"cumulative_dates": ["2024-01-04", "2024-01-06"]}
    audit = mod.build_audit(state=state, symbols=["A", "B"])
    assert audit["missing_count"] == 1
    assert audit["reproducible_from_committed_cache"] is False
    assert audit["missing_sessions"] == ["2024-01-06"]
