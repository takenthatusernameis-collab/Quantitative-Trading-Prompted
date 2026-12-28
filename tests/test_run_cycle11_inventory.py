"""Offline regression tests for the Cycle 11 opportunity inventory / shortlist.

``research/run_cycle11.py`` builds the data inventory and the evidence-based
candidate shortlist that guides the next cycle. Its ``main()`` writes two report
files, but the decision logic is pure and argument-driven:

- ``load_yaml`` / ``git_revision`` — small IO/process wrappers;
- ``inventory_raw_files`` / ``inventory_processed_files`` — cache inventories
  (raw parquet metrics and processed-artifact statistics);
- ``load_cost_model`` — parses the four config YAMLs into the cost/execution dict;
- ``check_availability`` — derives data-availability flags from inventory records
  (and, when the full CORE_UNIVERSE is present, the common inception from
  ``data/raw`` parquet files);
- ``candidate_definitions`` — builds the ten curated candidate records from
  synthetic availability/processed/costs dicts;
- ``build_data_inventory`` — renders the data-inventory markdown from synthetic
  records;
- ``build_opportunity_shortlist`` — renders those records into the ranked
  markdown shortlist.

These tests exercise that logic with synthetic dicts and ``tmp_path`` files
only. No network access, no reads of the real ``data/``/``config/`` caches, and
no writes to the repository. ``main()`` is never invoked.
"""

from __future__ import annotations

import copy
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.run_cycle11 as r11

CORE = r11.CORE_UNIVERSE


def _raw_record(
    symbol: str,
    *,
    rows: int = 100,
    start: str = "2020-01-01",
    end: str = "2020-03-31",
    frequency: str = "Daily",
) -> dict:
    return {
        "symbol": symbol,
        "rows": rows,
        "start": start,
        "end": end,
        "frequency": frequency,
    }


def _avail(**overrides) -> dict:
    base = {
        "spy_rows": 12345,
        "vix_rows": 9876,
        "vix_start": "1990-01-01",
        "vix_end": "2026-12-24",
        "has_crypto_cached": True,
        "has_futures_cached": True,
        "has_forex_cached": False,
        "has_intraday_cached": False,
    }
    base.update(overrides)
    return base


def _costs(**overrides) -> dict:
    base = {
        "commission_bps": 1.0,
        "slippage_bps": 2.0,
        "round_trip_bps": 3.0,
        "go_no_go_min_days": 63,
    }
    base.update(overrides)
    return base


def _processed(track_days: int = 120) -> dict:
    return {"paper_trading_state.yaml": {"track_record_days": track_days}}


def _write_parquet(path: Path, index: pd.DatetimeIndex) -> None:
    pd.DataFrame({"Close": 100.0}, index=index).to_parquet(path)


def test_load_yaml_parses_mapping_and_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "cfg.yaml"
    path.write_text("a: 1\nb: [1, 2]\nc: {d: 3}\n")
    assert r11.load_yaml(path) == {"a": 1, "b": [1, 2], "c": {"d": 3}}

    empty = tmp_path / "empty.yaml"
    empty.write_text("")
    assert r11.load_yaml(empty) == {}


def test_git_revision_returns_short_hash(monkeypatch) -> None:
    calls = {}

    def fake_run(args, **kwargs):
        calls["args"] = args
        calls["kwargs"] = kwargs
        return subprocess.CompletedProcess(
            args=args, returncode=0, stdout="abc1234\n", stderr=""
        )

    monkeypatch.setattr(r11.subprocess, "run", fake_run)
    assert r11.git_revision() == "abc1234"
    assert calls["args"] == ["git", "rev-parse", "--short", "HEAD"]
    assert calls["kwargs"].get("check") is False


def test_git_revision_unknown_on_empty_stdout(monkeypatch) -> None:
    monkeypatch.setattr(
        r11.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""),
    )
    assert r11.git_revision() == "unknown"


def test_git_revision_unknown_on_oserror(monkeypatch) -> None:
    def boom(*a, **k):
        raise OSError("git not available")

    monkeypatch.setattr(r11.subprocess, "run", boom)
    assert r11.git_revision() == "unknown"


def test_check_availability_flags_and_metadata_without_core_universe() -> None:
    records = [
        _raw_record("BTC-USD", rows=500),
        _raw_record("CL=F", rows=200),
        _raw_record("EUR=X", rows=300),
        _raw_record("SPY", rows=12345, start="1993-01-01", end="2026-12-24"),
        _raw_record("^VIX", rows=9876, start="1990-01-01", end="2026-12-24"),
        _raw_record("ABC", rows=10, frequency="Intraday (~0.04d)"),
    ]
    # Omit the rest of CORE_UNIVERSE so the data/raw parquet branch is skipped.
    avail = r11.check_availability(records)
    assert avail["n_raw_files"] == 6
    assert avail["has_crypto_cached"] is True
    assert avail["has_futures_cached"] is True
    assert avail["has_forex_cached"] is True
    assert avail["has_intraday_cached"] is True
    assert avail["all_daily"] is False
    assert avail["has_vix_index"] is True
    assert avail["has_vix_futures"] is False
    assert avail["has_options_history"] is False
    assert avail["has_funding_history"] is False
    assert avail["has_basis_series"] is False
    assert avail["has_borrow_rates"] is False
    assert avail["spy_rows"] == 12345
    assert avail["spy_start"] == "1993-01-01"
    assert avail["spy_end"] == "2026-12-24"
    assert avail["vix_rows"] == 9876
    assert avail["vix_start"] == "1990-01-01"
    assert avail["vix_end"] == "2026-12-24"
    assert avail["core_universe_common_days"] is None


def test_check_availability_all_daily_and_absent_instruments() -> None:
    records = [
        _raw_record("SPY", rows=100, start="2020-01-01", end="2020-01-10"),
        _raw_record("QQQ", rows=100, start="2020-01-01", end="2020-01-10"),
    ]
    # Omit the rest of CORE_UNIVERSE so the data/raw parquet branch is skipped.
    avail = r11.check_availability(records)
    assert avail["has_crypto_cached"] is False
    assert avail["has_futures_cached"] is False
    assert avail["has_forex_cached"] is False
    assert avail["has_intraday_cached"] is False
    assert avail["all_daily"] is True
    assert avail["has_vix_index"] is False
    assert avail["has_vix_futures"] is False
    assert avail["spy_rows"] == 100
    assert avail["vix_rows"] == 0
    assert avail["vix_start"] == "n/a"
    assert avail["vix_end"] == "n/a"
    assert avail["core_universe_common_days"] is None


def test_check_availability_core_common_days_from_tmp_raw(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "RAW_DIR", tmp_path)
    # Overlapping ranges; the common intersection is 2020-01-03..2020-01-07 (5 days).
    ranges = {
        "SPY": ("2020-01-01", "2020-01-10"),
        "QQQ": ("2020-01-01", "2020-01-07"),
        "IWM": ("2020-01-01", "2020-01-10"),
        "TLT": ("2020-01-03", "2020-01-10"),
        "GLD": ("2020-01-01", "2020-01-10"),
        "EFA": ("2020-01-01", "2020-01-10"),
        "EEM": ("2020-01-01", "2020-01-10"),
    }
    for symbol, (start, end) in ranges.items():
        _write_parquet(tmp_path / f"{symbol}.parquet", pd.date_range(start, end, freq="D"))

    records = [_raw_record(symbol, rows=10) for symbol in CORE]
    avail = r11.check_availability(records)
    assert avail["core_universe_common_days"] == 5


def test_candidate_definitions_structure_and_verdicts() -> None:
    avail, costs, processed = _avail(), _costs(), _processed(120)
    before = (copy.deepcopy(avail), copy.deepcopy(costs), copy.deepcopy(processed))

    candidates = r11.candidate_definitions(avail, processed, costs)
    assert [c["id"] for c in candidates] == [f"C{i}" for i in range(1, 11)]

    verdicts = {c["id"]: c["verdict"] for c in candidates}
    assert verdicts["C1"] == "Credible candidate"
    assert verdicts["C2"] == "Rejected"
    assert verdicts["C3"] == "Exploratory signal"
    assert verdicts["C4"] == "Exploratory signal"
    assert verdicts["C5"] == "Exploratory signal"
    assert verdicts["C6"] == "Exploratory signal"
    assert verdicts["C7"] == "Blocked by data"
    assert verdicts["C8"] == "Blocked by data"
    assert verdicts["C9"] == "Blocked by data"
    assert verdicts["C10"] == "Rejected"

    for candidate in candidates:
        assert set(candidate["scores"]) == set("abcdefg")
        assert all(1 <= value <= 5 for value in candidate["scores"].values())
        assert set(candidate["rationale"]) == set("abcdefg")
        assert isinstance(candidate["evidence"], list) and candidate["evidence"]
        assert candidate["verdict_reason"]

    by_id = {c["id"]: c for c in candidates}
    assert sum(by_id["C1"]["scores"].values()) == 32
    assert sum(by_id["C2"]["scores"].values()) == 25
    assert sum(by_id["C3"]["scores"].values()) == 29
    assert "120-day track record" in by_id["C1"]["evidence"][-1]
    assert "63 days" in by_id["C1"]["evidence"][-1]
    assert "12,345" in by_id["C1"]["rationale"]["a"]
    assert (avail, costs, processed) == before


def test_candidate_definitions_defaults_missing_track_record() -> None:
    candidates = r11.candidate_definitions(_avail(), {}, _costs())
    by_id = {c["id"]: c for c in candidates}
    assert "0-day track record" in by_id["C1"]["evidence"][-1]


def test_build_opportunity_shortlist_ranks_and_recommends(monkeypatch) -> None:
    monkeypatch.setattr(r11, "git_revision", lambda: "deadbeef")
    avail, costs, processed = _avail(), _costs(), _processed(120)
    candidates = r11.candidate_definitions(avail, processed, costs)

    markdown = r11.build_opportunity_shortlist(candidates, avail, costs, processed)
    assert markdown.startswith("# Opportunity Shortlist")
    assert "**Code revision:** deadbeef" in markdown
    assert "## Candidate C1:" in markdown
    assert markdown.index("## Candidate C1:") < markdown.index("## Candidate C3:")
    assert markdown.index("## Candidate C1:") < markdown.index("## Candidate C2:")
    assert "**32/35**" in markdown
    assert "**29/35**" in markdown
    assert "Recommendation for Cycle 12" in markdown
    assert "C3 (long-only cross-sectional momentum" in markdown

    verdicts = {c["id"]: c["verdict"] for c in candidates}
    counts = {
        "credible": sum(v == "Credible candidate" for v in verdicts.values()),
        "exploratory": sum(v == "Exploratory signal" for v in verdicts.values()),
        "blocked": sum(v == "Blocked by data" for v in verdicts.values()),
        "rejected": sum(v == "Rejected" for v in verdicts.values()),
    }
    expected_counts = (
        f"**Counts:** {counts['credible']} credible candidate, "
        f"{counts['exploratory']} exploratory signals, "
        f"{counts['blocked']} blocked by data, "
        f"{counts['rejected']} rejected (10 total)."
    )
    assert expected_counts in markdown


def test_inventory_raw_files_describes_cached_parquet(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "REPO_ROOT", tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(r11, "RAW_DIR", raw)
    spy_index = pd.date_range("2020-01-01", periods=120, freq="D")
    pd.DataFrame(
        {"Close": [100.0 + i for i in range(120)]}, index=spy_index
    ).to_parquet(raw / "SPY.parquet")
    pd.DataFrame(
        {"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": 100.5, "Volume": 10},
        index=pd.date_range("2021-01-01", periods=10, freq="D"),
    ).to_parquet(raw / "BTC-USD.parquet")
    (raw / "notes.txt").write_text("ignored")  # non-parquet files must be skipped

    records = r11.inventory_raw_files()
    by_symbol = {record["symbol"]: record for record in records}
    assert set(by_symbol) == {"SPY", "BTC-USD"}

    spy = by_symbol["SPY"]
    assert spy["rows"] == 120
    assert spy["columns"] == ["Close"]
    assert spy["start"] == spy_index.min().strftime("%Y-%m-%d")
    assert spy["end"] == spy_index.max().strftime("%Y-%m-%d")
    assert spy["frequency"] == "Daily"
    assert spy["duplicate_dates"] == 0
    assert spy["size_bytes"] > 0
    assert spy["path"] == "raw/SPY.parquet"
    assert spy["ann_vol"] > 0

    assert by_symbol["BTC-USD"]["rows"] == 10
    assert by_symbol["BTC-USD"]["columns"] == [
        "Open", "High", "Low", "Close", "Volume",
    ]


def test_inventory_raw_files_flags_duplicate_dates(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "REPO_ROOT", tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(r11, "RAW_DIR", raw)
    index = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-02"])
    pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=index).to_parquet(
        raw / "DUP.parquet"
    )

    records = r11.inventory_raw_files()
    assert len(records) == 1
    assert records[0]["rows"] == 3
    assert records[0]["duplicate_dates"] == 1


def test_inventory_raw_files_converts_tz_aware_index_to_utc(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "REPO_ROOT", tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(r11, "RAW_DIR", raw)
    # 20:00 America/New_York is 01:00 UTC the next day (EST, UTC-5).
    index = pd.DatetimeIndex(
        ["2020-01-01 20:00", "2020-01-02 20:00", "2020-01-03 20:00"],
        tz="America/New_York",
    )
    pd.DataFrame({"Close": [100.0, 101.0, 102.0]}, index=index).to_parquet(
        raw / "TZ.parquet"
    )

    records = r11.inventory_raw_files()
    assert len(records) == 1
    record = records[0]
    assert record["rows"] == 3
    # inventory_raw_files must tz-normalize to UTC before reporting start/end.
    assert record["start"] == "2020-01-02"
    assert record["end"] == "2020-01-04"
    assert record["frequency"] == "Daily"


def test_inventory_processed_files_extracts_artifacts(tmp_path: Path, monkeypatch) -> None:
    processed = tmp_path / "processed"
    processed.mkdir()
    monkeypatch.setattr(r11, "PROCESSED_DIR", processed)
    pd.DataFrame(
        {
            "net_return": [0.001, -0.002, 0.003],
            "turnover": [0.1, 0.2, 0.3],
            "exposure": [1.0, 0.5, 1.0],
        },
        index=pd.date_range("2020-01-01", periods=3, freq="D"),
    ).to_parquet(processed / "simulation_candidate_001.parquet")
    pd.DataFrame(
        {"side": ["buy", "sell", "buy"], "cost": [1.0, 2.0, 3.0], "symbol": ["SPY", "QQQ", "SPY"]},
        index=pd.date_range("2020-01-01", periods=3, freq="D"),
    ).to_parquet(processed / "trades_candidate_001.parquet")
    pd.DataFrame(
        {"SPY": [0.5], "QQQ": [0.5]},
        index=pd.date_range("2020-01-01", periods=1, freq="D"),
    ).to_parquet(processed / "weights_full_history.parquet")
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01", "2020-01-02"]),
            "decision": ["go", "no-go"],
        }
    ).to_parquet(processed / "go_no_go_history.parquet")
    (processed / "paper_trading_state.yaml").write_text(
        "last_run_date: 2026-12-24\n"
        "current_nav: 100000.0\n"
        "current_positions:\n"
        "  SPY: 0.5\n"
        "  QQQ: 0.0\n"
        "cumulative_returns: [0.01, 0.02, 0.03]\n"
    )
    paper = processed / "paper_trading"
    paper.mkdir()
    pd.DataFrame(
        {"net_return": [0.0]},
        index=pd.date_range("2026-10-09", periods=1, freq="D"),
    ).to_parquet(paper / "paper_trading_2026-10-09.parquet")

    artifacts = r11.inventory_processed_files()
    assert set(artifacts) == {
        "simulation_candidate_001.parquet",
        "trades_candidate_001.parquet",
        "weights_full_history.parquet",
        "go_no_go_history.parquet",
        "paper_trading_state.yaml",
        "paper_trading/",
    }

    sim = artifacts["simulation_candidate_001.parquet"]
    assert sim["rows"] == 3
    expected_mean_net_return = (0.001 - 0.002 + 0.003) / 3
    assert sim["mean_net_return"] == pytest.approx(expected_mean_net_return)
    assert sim["total_turnover"] == pytest.approx(0.6)
    assert sim["mean_exposure"] == pytest.approx((1.0 + 0.5 + 1.0) / 3)

    trades = artifacts["trades_candidate_001.parquet"]
    assert trades["rows"] == 3
    assert trades["buys"] == 2
    assert trades["sells"] == 1
    assert trades["per_symbol"] == {"SPY": 2, "QQQ": 1}
    assert trades["total_cost"] == pytest.approx(6.0)

    gonogo = artifacts["go_no_go_history.parquet"]
    assert gonogo["rows"] == 2
    assert gonogo["start"] == "2020-01-01"
    assert gonogo["end"] == "2020-01-02"
    assert gonogo["decisions"] == {"go": 1, "no-go": 1}

    state = artifacts["paper_trading_state.yaml"]
    assert state["last_run_date"] == "2026-12-24"
    assert state["track_record_days"] == 3
    assert state["current_nav"] == pytest.approx(100000.0)
    assert state["active_positions"] == 1

    paper_art = artifacts["paper_trading/"]
    assert paper_art["files"] == ["paper_trading_2026-10-09.parquet"]
    assert paper_art["dates"] == ["2026-10-09"]


def test_inventory_processed_files_empty_when_processed_dir_absent(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(r11, "PROCESSED_DIR", tmp_path / "does_not_exist")
    assert r11.inventory_processed_files() == {}


def test_load_cost_model_parses_config_and_defaults(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "CONFIG_DIR", tmp_path)
    (tmp_path / "settings.yaml").write_text(
        "backtest:\n"
        "  default_commission_bps: 1.5\n"
        "  default_slippage_bps: 2.5\n"
        "  default_funding_rate_annual: 0.05\n"
        "  min_trade_size_usd: 25\n"
        "evaluation:\n"
        "  risk_free_rate_annual: 0.03\n"
    )
    (tmp_path / "simulation_candidate_001.yaml").write_text(
        "cost_model:\n"
        "  commission_bps: 1.0\n"
        "  slippage_bps: 2.0\n"
        "  total_round_trip_bps: 4\n"
        "execution:\n"
        "  signal_lag_days: 2\n"
        "  price_field: Open\n"
        "  rebalance_schedule: weekly\n"
        "signal:\n"
        "  rebalance_freq: monthly\n"
    )
    (tmp_path / "paper_trading_config.yaml").write_text(
        "go_no_go:\n"
        "  min_days: 90\n"
        "  target_sharpe: 1.2\n"
    )

    costs = r11.load_cost_model()
    assert costs["commission_bps"] == 1.5
    assert costs["slippage_bps"] == 2.5
    assert costs["round_trip_bps"] == 4.0
    assert costs["candidate_commission_bps"] == 1.0
    assert costs["candidate_slippage_bps"] == 2.0
    assert costs["funding_rate_annual"] == 0.05
    assert costs["risk_free_rate_annual"] == 0.03
    assert costs["min_trade_size_usd"] == 25.0
    assert costs["signal_lag_days"] == 2
    assert costs["price_field"] == "Open"
    assert costs["rebalance_schedule"] == "weekly"
    assert costs["signal_rebalance_freq"] == "monthly"
    assert costs["go_no_go_min_days"] == 90
    assert costs["go_no_go_target_sharpe"] == 1.2


def test_load_cost_model_defaults_when_keys_absent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(r11, "CONFIG_DIR", tmp_path)
    for name in ("settings.yaml", "simulation_candidate_001.yaml", "paper_trading_config.yaml"):
        (tmp_path / name).write_text("{}\n")

    costs = r11.load_cost_model()
    assert costs["commission_bps"] == 1.0
    assert costs["slippage_bps"] == 2.0
    assert costs["round_trip_bps"] == 3.0
    assert costs["candidate_commission_bps"] == 1.0
    assert costs["candidate_slippage_bps"] == 2.0
    assert costs["funding_rate_annual"] == 0.0
    assert costs["risk_free_rate_annual"] == 0.02
    assert costs["min_trade_size_usd"] == 10.0
    assert costs["signal_lag_days"] == 1
    assert costs["price_field"] == "Close"
    assert costs["rebalance_schedule"] == "daily"
    assert costs["signal_rebalance_freq"] == "monthly"
    assert costs["go_no_go_min_days"] == 63
    assert costs["go_no_go_target_sharpe"] == 0.9


@pytest.mark.parametrize(
    "core_days, core_line",
    [
        (None, None),
        (1234, "Core 7-asset candidate universe has 1,234 common trading days"),
    ],
)
def test_build_data_inventory_renders_sections(
    tmp_path: Path, monkeypatch, core_days, core_line
) -> None:
    monkeypatch.setattr(r11, "git_revision", lambda: "cafebabe")
    monkeypatch.setattr(r11, "CONFIG_DIR", tmp_path)
    (tmp_path / "settings.yaml").write_text(
        "evaluation:\n  benchmark_symbols: [SPY, QQQ]\n"
    )
    raw_records = [
        {
            "symbol": "SPY",
            "rows": 100,
            "columns": ["Open", "Close"],
            "start": "1993-01-01",
            "end": "2026-12-24",
            "years": 33.9,
            "frequency": "Daily",
            "close_completeness": 1.0,
            "duplicate_dates": 0,
            "ann_vol": 0.15,
            "size_bytes": 12345,
        },
        {
            "symbol": "^VIX",
            "rows": 9876,
            "columns": ["Close"],
            "start": "1990-01-01",
            "end": "2026-12-24",
            "years": 36.9,
            "frequency": "Daily",
            "close_completeness": 1.0,
            "duplicate_dates": 0,
            "ann_vol": 0.8,
            "size_bytes": 9999,
        },
    ]
    processed = {
        "simulation_candidate_001.parquet": {
            "rows": 1000,
            "columns": ["net_return"],
            "start": "2010-01-01",
            "end": "2026-12-24",
            "mean_net_return": 0.0001,
            "total_turnover": 1234.5,
            "mean_exposure": 0.7,
        },
        "trades_candidate_001.parquet": {
            "rows": 42,
            "columns": ["side"],
            "buys": 21,
            "sells": 21,
            "per_symbol": {"SPY": 30},
            "total_cost": 12.3,
        },
        "weights_full_history.parquet": {
            "rows": 4000,
            "columns": ["SPY"],
            "start": "1993-01-01",
            "end": "2026-12-24",
        },
        "go_no_go_history.parquet": {
            "rows": 100,
            "columns": ["decision"],
            "start": "2020-01-01",
            "end": "2026-12-24",
            "decisions": {"go": 80, "no-go": 20},
        },
        "paper_trading_state.yaml": {
            "last_run_date": "2026-12-24",
            "track_record_days": 120,
            "current_nav": 131554.08,
            "active_positions": 7,
        },
        "paper_trading/": {
            "files": ["paper_trading_2026-10-09.parquet"],
            "dates": ["2026-10-09"],
        },
    }
    costs = {
        "commission_bps": 1.0,
        "slippage_bps": 2.0,
        "round_trip_bps": 3.0,
        "funding_rate_annual": 0.0,
        "risk_free_rate_annual": 0.02,
        "min_trade_size_usd": 10.0,
        "signal_lag_days": 1,
        "price_field": "Close",
        "rebalance_schedule": "daily",
        "signal_rebalance_freq": "monthly",
        "go_no_go_min_days": 63,
    }
    avail = {
        "symbols": ["SPY", "QQQ", "^VIX"],
        "n_raw_files": 2,
        "has_crypto_cached": False,
        "has_futures_cached": False,
        "has_forex_cached": False,
        "has_intraday_cached": False,
        "has_vix_index": True,
        "has_vix_futures": False,
        "has_options_history": False,
        "has_funding_history": False,
        "has_basis_series": False,
        "has_borrow_rates": False,
        "spy_rows": 100,
        "spy_start": "1993-01-01",
        "spy_end": "2026-12-24",
        "vix_rows": 9876,
        "vix_start": "1990-01-01",
        "vix_end": "2026-12-24",
        "core_universe_common_days": core_days,
    }

    md = r11.build_data_inventory(raw_records, processed, costs, avail)
    assert md.startswith("# Data & Cost Inventory")
    assert "**Code revision:** cafebabe" in md
    assert "Longest history: SPY 100 rows (1993-01-01 to 2026-12-24)." in md
    assert "| Commission | 1.0 bps/trade |" in md
    assert "| Round-trip (candidate) | 3.0 bps |" in md
    assert "| Funding rate | 0.0% annualized" in md
    assert "Core candidate (tsmomentum_spytrend_001)" in md
    assert "SPY, QQQ" in md  # benchmarks from settings.yaml
    assert "## Gaps and Limitations" in md
    assert "Paper track record: 120 days" in md
    assert "(minimum required for GO: 63 days)" in md
    assert "Paper-trading track record is only 120 days" in md
    assert "Daily artifacts: paper_trading_2026-10-09.parquet" in md
    assert "Per-symbol counts: SPY: 30" in md
    assert "Decisions: go: 80, no-go: 20" in md
    if core_line is not None:
        assert core_line in md
    assert "C1" not in md  # this is the inventory, not the candidate shortlist