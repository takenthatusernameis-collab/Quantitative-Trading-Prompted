import sys
from pathlib import Path

import pandas as pd
import pytest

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


def _write_frame(raw_dir, filename, dates):
    idx = pd.to_datetime(dates)
    pd.DataFrame({"x": [1] * len(dates)}, index=idx).to_parquet(raw_dir / filename)


def test_safe_symbol_additional_cases():
    assert mod._safe_symbol("") == ""
    assert mod._safe_symbol("A/B=C/D") == "A-B-C-D"
    assert mod._safe_symbol("SPY") == "SPY"
    assert mod._safe_symbol("//==") == "----"


def test_symbol_frontier_corrupt_file_returns_none(tmp_path):
    (tmp_path / "BAD.parquet").write_bytes(b"not parquet")
    assert mod.symbol_frontier(tmp_path, "BAD") is None


def test_symbol_frontier_unsorted_tz_aware_and_string_indexes(tmp_path):
    tz_idx = pd.to_datetime(["2024-01-05", "2024-01-02"]).tz_localize("UTC")
    pd.DataFrame({"x": [1, 2]}, index=tz_idx).to_parquet(tmp_path / "TZ.parquet")
    assert mod.symbol_frontier(tmp_path, "TZ") == "2024-01-05"
    str_idx = ["2024-01-03", "2024-01-07"]
    pd.DataFrame({"x": [1, 2]}, index=str_idx).to_parquet(tmp_path / "S.parquet")
    assert mod.symbol_frontier(tmp_path, "S") == "2024-01-07"


def test_symbol_frontier_uses_safe_symbol_filename(tmp_path):
    _write_frame(tmp_path, "BTC-USDT.parquet", ["2024-02-01"])
    assert mod.symbol_frontier(tmp_path, "BTC/USDT") == "2024-02-01"
    assert mod.symbol_frontier(tmp_path, "BTC-USDT") == "2024-02-01"


def test_cache_frontier_explicit_raw_dir_overrides_module_default(tmp_path, monkeypatch):
    _write_frame(tmp_path, "A.parquet", ["2024-01-10"])
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path / "empty")
    assert mod.cache_frontier(tmp_path, ["A"]) == "2024-01-10"
    assert mod.cache_frontier(symbols=["A"]) is None


def test_cache_frontier_default_raw_dir_is_call_time_binding(tmp_path, monkeypatch):
    _write_frame(tmp_path, "A.parquet", ["2024-01-03"])
    _write_frame(tmp_path, "B.parquet", ["2024-01-08"])
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    assert mod.cache_frontier(symbols=["A", "B"]) == "2024-01-03"


def test_cache_frontier_empty_symbols_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        mod.cache_frontier(tmp_path, [])


def test_cache_frontier_none_symbols_delegates_to_universe(tmp_path, monkeypatch):
    _write_frame(tmp_path, "A.parquet", ["2024-01-10"])
    _write_frame(tmp_path, "B.parquet", ["2024-01-06"])
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    monkeypatch.setattr(mod, "universe_symbols", lambda: ["A", "B"])
    assert mod.cache_frontier() == "2024-01-06"


def test_state_frontier_unsorted_coercion_and_missing():
    import datetime

    state = {
        "cumulative_dates": [
            datetime.date(2024, 1, 2),
            "2024-01-09",
            "2024-01-05",
        ]
    }
    assert mod.state_frontier(state) == "2024-01-09"
    assert mod.state_frontier({}) is None
    assert mod.state_frontier({"cumulative_dates": None}) is None


def test_missing_sessions_frontier_boundary_order_and_empty(tmp_path, monkeypatch):
    _write_frame(tmp_path, "A.parquet", ["2024-01-05"])
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    state = {
        "cumulative_dates": [
            "2024-01-06",
            "2024-01-05",
            "2024-01-04",
            "2024-01-07",
            "2024-01-06",
        ]
    }
    # strict > frontier: the equal date is excluded; input order/dups preserved
    assert mod.missing_sessions(state, symbols=["A"]) == [
        "2024-01-06",
        "2024-01-07",
        "2024-01-06",
    ]
    # frontier None (missing symbol) -> no missing sessions by contract
    assert mod.missing_sessions(state, symbols=["ZZZ"]) == []
    assert mod.missing_sessions({"cumulative_dates": []}, symbols=["A"]) == []


def test_build_audit_missing_cache_is_reproducible_and_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    monkeypatch.setattr(mod, "universe_symbols", lambda: ["A", "B"])
    audit = mod.build_audit(
        state={"cumulative_dates": ["2024-01-01"]}, symbols=["ZZZ"]
    )
    assert list(audit) == [
        "state_frontier",
        "cache_frontier",
        "state_sessions",
        "missing_sessions",
        "missing_count",
        "reproducible_from_committed_cache",
        "universe",
    ]
    assert audit["state_frontier"] == "2024-01-01"
    assert audit["cache_frontier"] is None
    assert audit["state_sessions"] == 1
    assert audit["missing_sessions"] == []
    assert audit["missing_count"] == 0
    # pinned quirk: a wholly missing cache frontier yields no missing sessions
    assert audit["reproducible_from_committed_cache"] is True
    assert audit["universe"] == ["A", "B"]


def test_build_audit_empty_state(tmp_path, monkeypatch):
    _write_frame(tmp_path, "A.parquet", ["2024-01-10"])
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    monkeypatch.setattr(mod, "universe_symbols", lambda: ["A"])
    audit = mod.build_audit(state={}, symbols=["A"])
    assert audit["state_frontier"] is None
    assert audit["cache_frontier"] == "2024-01-10"
    assert audit["state_sessions"] == 0
    assert audit["reproducible_from_committed_cache"] is True


def test_print_audit_branches(capsys):
    base = {
        "state_frontier": "2024-01-10",
        "cache_frontier": "2024-01-05",
        "state_sessions": 3,
        "missing_count": 1,
        "missing_sessions": ["2024-01-10"],
        "reproducible_from_committed_cache": False,
    }
    mod.print_audit(base)
    out = capsys.readouterr().out
    assert "missing sessions:        2024-01-10" in out
    assert "reproducible from committed cache: NO" in out
    mod.print_audit({**base, "missing_count": 0, "missing_sessions": [],
                     "reproducible_from_committed_cache": True})
    out = capsys.readouterr().out
    assert "missing sessions:" not in out
    assert "reproducible from committed cache: yes" in out


def _fake_audit(reproducible):
    return {
        "state_frontier": "2024-01-10",
        "cache_frontier": "2024-01-10",
        "state_sessions": 1,
        "missing_count": 0 if reproducible else 1,
        "missing_sessions": [] if reproducible else ["2024-01-10"],
        "reproducible_from_committed_cache": reproducible,
    }


def test_main_strict_branches_and_symbols_passthrough(monkeypatch, capsys):
    captured = {}

    def fake_build_audit(state=None, symbols=None):
        captured["symbols"] = symbols
        return _fake_audit(captured["reproducible"])

    monkeypatch.setattr(mod, "build_audit", fake_build_audit)
    captured["reproducible"] = False
    monkeypatch.setattr(sys, "argv", ["prog", "--strict", "--symbols", "A", "B"])
    assert mod.main() == 1
    assert "BLOCKER:" in capsys.readouterr().out
    assert captured["symbols"] == ["A", "B"]

    captured["reproducible"] = True
    assert mod.main() == 0
    capsys.readouterr()

    captured["reproducible"] = False
    monkeypatch.setattr(sys, "argv", ["prog"])
    assert mod.main() == 0
    assert captured["symbols"] is None
    capsys.readouterr()


def test_universe_symbols_via_tmp_config(tmp_path, monkeypatch):
    import yaml

    sim_path = tmp_path / "sim.yaml"
    sim_path.write_text(yaml.safe_dump({"universe": ["A", "B"]}))
    cfg_path = tmp_path / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump({"simulation_config": str(sim_path)}))
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    assert mod.universe_symbols() == ["A", "B"]


def test_universe_symbols_default_sim_path_and_empty_config(tmp_path, monkeypatch):
    import yaml

    default_sim = tmp_path / "config" / "simulation_candidate_001.yaml"
    default_sim.parent.mkdir(parents=True)
    default_sim.write_text(yaml.safe_dump({"universe": ["SPY"]}))
    cfg_path = tmp_path / "cfg.yaml"
    cfg_path.write_text("")
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    assert mod.universe_symbols() == ["SPY"]
