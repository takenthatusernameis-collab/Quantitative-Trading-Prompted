"""Offline regression tests for the Cycle 11 opportunity inventory / shortlist.

``research/run_cycle11.py`` builds the data inventory and the evidence-based
candidate shortlist that guides the next cycle. Its ``main()`` writes two report
files, but the decision logic is pure and argument-driven:

- ``load_yaml`` / ``git_revision`` — small IO/process wrappers;
- ``check_availability`` — derives data-availability flags from inventory records
  (and, when the full CORE_UNIVERSE is present, the common inception from
  ``data/raw`` parquet files);
- ``candidate_definitions`` — builds the ten curated candidate records from
  synthetic availability/processed/costs dicts;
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