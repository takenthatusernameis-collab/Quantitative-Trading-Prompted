"""Tests for the state-vs-cache reproducibility audit.

Pure and read-only: synthetic states and synthetic cache frames only, so the
tests never touch the canonical state or the canonical raw cache.
"""
import datetime
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.paper_trading_cache_reproducibility_audit as audit


def _write_cache(tmp_path: Path, frames: dict[str, list[str]]) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    for symbol, dates in frames.items():
        idx = pd.DatetimeIndex(
            [pd.Timestamp(d, tz="UTC") for d in dates], name="Date"
        )
        df = pd.DataFrame(
            {
                "Open": [100.0] * len(idx),
                "High": [101.0] * len(idx),
                "Low": [99.0] * len(idx),
                "Close": [100.5] * len(idx),
                "Volume": [1_000_000.0] * len(idx),
            },
            index=idx,
        )
        df.to_parquet(raw / f"{symbol}.parquet")
    return raw


def test_state_fully_reproducible_when_frontiers_match(tmp_path, monkeypatch):
    raw = _write_cache(
        tmp_path,
        {"SPY": ["2026-10-18", "2026-10-19"], "QQQ": ["2026-10-19"]},
    )
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    state = {"cumulative_dates": ["2026-10-18", "2026-10-19"]}
    assert audit.build_audit(state, symbols=["SPY", "QQQ"])[
        "reproducible_from_committed_cache"
    ] is True
    assert audit.missing_sessions(state, symbols=["SPY", "QQQ"]) == []


def test_state_not_reproducible_when_ahead_of_cache(tmp_path, monkeypatch):
    raw = _write_cache(
        tmp_path,
        {"SPY": ["2026-10-19"], "QQQ": ["2026-10-19"]},
    )
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    state = {
        "cumulative_dates": [
            "2026-10-18",
            "2026-10-19",
            "2026-10-20",
            "2026-11-04",
        ]
    }
    missing = audit.missing_sessions(state, symbols=["SPY", "QQQ"])
    assert missing == ["2026-10-20", "2026-11-04"]
    assert (
        audit.build_audit(state, symbols=["SPY", "QQQ"])[
            "reproducible_from_committed_cache"
        ]
        is False
    )


def test_cache_frontier_is_minimum_across_universe(tmp_path, monkeypatch):
    raw = _write_cache(
        tmp_path,
        {"SPY": ["2026-10-19"], "QQQ": ["2026-10-16"]},
    )
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    # The simulation needs every symbol, so the binding frontier is the
    # shortest one (QQQ at 2026-10-16), not the longest (SPY at 2026-10-19).
    assert audit.cache_frontier(raw, symbols=["SPY", "QQQ"]) == "2026-10-16"


def test_cache_frontier_none_when_symbol_missing(tmp_path, monkeypatch):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    assert audit.cache_frontier(raw, symbols=["SPY", "QQQ"]) is None


def test_audit_main_strict_fails_when_not_reproducible(
    tmp_path, monkeypatch, capsys
):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    monkeypatch.setattr(audit, "STATE_PATH", tmp_path / "state.yaml")
    (tmp_path / "state.yaml").write_text(
        yaml.safe_dump({"cumulative_dates": ["2026-10-20"]})
    )
    monkeypatch.setattr(sys, "argv", ["audit.py", "--strict", "--symbols", "SPY"])
    assert audit.main() == 1
    out = capsys.readouterr().out
    assert "state frontier:          2026-10-20" in out
    assert "cache frontier:          2026-10-19" in out
    assert "BLOCKER" in out


def test_audit_main_strict_passes_when_reproducible(
    tmp_path, monkeypatch, capsys
):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    monkeypatch.setattr(audit, "STATE_PATH", tmp_path / "state.yaml")
    (tmp_path / "state.yaml").write_text(
        yaml.safe_dump({"cumulative_dates": ["2026-10-19"]})
    )
    monkeypatch.setattr(sys, "argv", ["audit.py", "--strict", "--symbols", "SPY"])
    assert audit.main() == 0
    out = capsys.readouterr().out
    assert "reproducible from committed cache: yes" in out


def test_frozen_canonical_paths():
    assert audit.REPO_ROOT == ROOT
    assert audit.CONFIG_PATH == ROOT / "config" / "paper_trading_config.yaml"
    assert (
        audit.STATE_PATH
        == ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert audit.RAW_DIR == ROOT / "data" / "raw"


def test_safe_symbol_replaces_slash_and_equals():
    assert audit._safe_symbol("BRK/B") == "BRK-B"
    assert audit._safe_symbol("X=Y/Z") == "X-Y-Z"
    assert audit._safe_symbol("SPY") == "SPY"
    assert audit._safe_symbol("") == ""


def test_state_frontier_empty_variants_and_max():
    assert audit.state_frontier({}) is None
    assert audit.state_frontier({"cumulative_dates": None}) is None
    assert audit.state_frontier({"cumulative_dates": []}) is None
    assert (
        audit.state_frontier(
            {"cumulative_dates": ["2026-01-03", "2026-01-01", "2026-01-02"]}
        )
        == "2026-01-03"
    )
    coerced = audit.state_frontier(
        {"cumulative_dates": [datetime.date(2026, 1, 2)]}
    )
    assert coerced == "2026-01-02"
    assert isinstance(coerced, str)


def test_state_frontier_loads_from_state_path_when_none(tmp_path, monkeypatch):
    state_path = tmp_path / "state.yaml"
    state_path.write_text(
        yaml.safe_dump({"cumulative_dates": ["2026-10-17", "2026-10-19"]})
    )
    monkeypatch.setattr(audit, "STATE_PATH", state_path)
    assert audit.state_frontier() == "2026-10-19"
    assert audit.state_frontier(None) == "2026-10-19"


def test_symbol_frontier_missing_empty_and_corrupt(tmp_path):
    assert audit.symbol_frontier(tmp_path, "SPY") is None
    (tmp_path / "BAD.parquet").write_bytes(b"not parquet")
    assert audit.symbol_frontier(tmp_path, "BAD") is None
    empty_idx = pd.DatetimeIndex([], tz="UTC", name="Date")
    pd.DataFrame({"Close": []}, index=empty_idx).to_parquet(
        tmp_path / "E.parquet"
    )
    assert audit.symbol_frontier(tmp_path, "E") is None


def test_symbol_frontier_safe_symbol_and_max_index(tmp_path):
    idx = pd.DatetimeIndex(
        [pd.Timestamp(d, tz="UTC") for d in ["2026-10-19", "2026-10-17"]],
        name="Date",
    )
    pd.DataFrame({"Close": [1.0, 2.0]}, index=idx).to_parquet(
        tmp_path / "BRK-B.parquet"
    )
    assert audit.symbol_frontier(tmp_path, "BRK/B") == "2026-10-19"


def test_cache_frontier_empty_symbols_raises(tmp_path):
    with pytest.raises(ValueError, match="min"):
        audit.cache_frontier(tmp_path, symbols=[])


def test_cache_frontier_defaults_raw_dir_and_universe(tmp_path, monkeypatch):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-18", "2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    monkeypatch.setattr(audit, "universe_symbols", lambda: ["SPY"])
    assert audit.cache_frontier() == "2026-10-19"


def test_missing_sessions_preserves_order_duplicates_and_frontier_date(
    tmp_path, monkeypatch
):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-18"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    state = {
        "cumulative_dates": [
            "2026-10-20",
            "2026-10-18",
            "2026-10-19",
            "2026-10-20",
        ]
    }
    assert audit.missing_sessions(state, symbols=["SPY"]) == [
        "2026-10-20",
        "2026-10-19",
        "2026-10-20",
    ]


def test_missing_sessions_empty_when_cache_frontier_none(
    tmp_path, monkeypatch
):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    state = {"cumulative_dates": ["2026-10-20"]}
    assert audit.missing_sessions(state, symbols=["ZZZNOPE"]) == []
    result = audit.build_audit(state, symbols=["ZZZNOPE"])
    assert result["cache_frontier"] is None
    assert result["reproducible_from_committed_cache"] is True


def test_universe_symbols_reads_tmp_configs(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "config" / "sim.yaml").write_text(
        yaml.safe_dump({"universe": ["AAA", "BBB"]})
    )
    cfg = root / "cfg.yaml"
    cfg.write_text(yaml.safe_dump({"simulation_config": "config/sim.yaml"}))
    monkeypatch.setattr(audit, "CONFIG_PATH", cfg)
    monkeypatch.setattr(audit, "REPO_ROOT", root)
    assert audit.universe_symbols() == ["AAA", "BBB"]
    (root / "config" / "simulation_candidate_001.yaml").write_text(
        yaml.safe_dump({})
    )
    cfg.write_text(yaml.safe_dump({}))
    assert audit.universe_symbols() == []


def test_build_audit_exact_shape_and_universe_key(tmp_path, monkeypatch):
    raw = _write_cache(
        tmp_path,
        {"SPY": ["2026-10-18", "2026-10-19"], "QQQ": ["2026-10-19"]},
    )
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    monkeypatch.setattr(audit, "universe_symbols", lambda: ["SPY", "QQQ"])
    state = {"cumulative_dates": ["2026-10-18", "2026-10-20"]}
    assert audit.build_audit(state, symbols=["SPY"]) == {
        "state_frontier": "2026-10-20",
        "cache_frontier": "2026-10-19",
        "state_sessions": 2,
        "missing_sessions": ["2026-10-20"],
        "missing_count": 1,
        "reproducible_from_committed_cache": False,
        "universe": ["SPY", "QQQ"],
    }


def test_print_audit_branches(capsys):
    audit.print_audit(
        {
            "state_frontier": "2026-10-20",
            "cache_frontier": "2026-10-19",
            "state_sessions": 3,
            "missing_sessions": ["2026-10-20"],
            "missing_count": 1,
            "reproducible_from_committed_cache": False,
            "universe": ["SPY"],
        }
    )
    out = capsys.readouterr().out
    assert "missing sessions:        2026-10-20" in out
    assert "reproducible from committed cache: NO" in out
    audit.print_audit(
        {
            "state_frontier": "2026-10-19",
            "cache_frontier": "2026-10-19",
            "state_sessions": 2,
            "missing_sessions": [],
            "missing_count": 0,
            "reproducible_from_committed_cache": True,
            "universe": ["SPY"],
        }
    )
    out = capsys.readouterr().out
    assert "missing sessions:" not in out
    assert "reproducible from committed cache: yes" in out


def test_audit_main_non_strict_returns_zero_when_not_reproducible(
    tmp_path, monkeypatch, capsys
):
    raw = _write_cache(tmp_path, {"SPY": ["2026-10-19"]})
    monkeypatch.setattr(audit, "RAW_DIR", raw)
    monkeypatch.setattr(audit, "STATE_PATH", tmp_path / "state.yaml")
    (tmp_path / "state.yaml").write_text(
        yaml.safe_dump({"cumulative_dates": ["2026-10-20"]})
    )
    monkeypatch.setattr(sys, "argv", ["audit.py", "--symbols", "SPY"])
    assert audit.main() == 0
    out = capsys.readouterr().out
    assert "BLOCKER" not in out
    assert "reproducible from committed cache: NO" in out