"""Reproducibility guard for the market-opportunity search artifacts.

The committed ``research/reports/market_opportunity_search_001.md`` and
``research/experiments/market_opportunity_search_001.md`` embed a data-driven
cell -- the ``data/`` file count rendered from ``len(fingerprint(data))`` --
that goes stale whenever the controller appends cache files without a cycle
regenerating this report. The module has no other test comparing the committed
bytes with a fresh render, so a stale count would survive every check (the same
latent class as the candidate_shortlist_934, common_inception and tsmomentum
sibling guards).

This guard is read-only on ``data/`` and ``config/``: the default run rewrites
both artifacts, which are snapshotted and restored so the tree is left
byte-identical.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import market_opportunity_search_001 as mod
from research.market_opportunity_search_001 import (
    OUT_EXP,
    OUT_REPORT,
)


def test_artifacts_exist():
    assert OUT_REPORT.is_file(), OUT_REPORT
    assert OUT_EXP.is_file(), OUT_EXP


def test_committed_artifacts_are_reproducible_from_a_fresh_run():
    """Committed report/experiment must equal what a fresh run renders."""
    committed_exp = OUT_EXP.read_bytes()
    committed_report = OUT_REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, "research/market_opportunity_search_001.py"],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh_exp = OUT_EXP.read_bytes()
        fresh_report = OUT_REPORT.read_bytes()
    finally:
        OUT_EXP.write_bytes(committed_exp)
        OUT_REPORT.write_bytes(committed_report)
    assert fresh_exp == committed_exp, (
        "the committed market_opportunity_search experiment record is not "
        "reproduced byte-identically by a fresh run: it is stale (e.g. the "
        "data/ file count moved) and must be regenerated and re-committed"
    )
    assert fresh_report == committed_report, (
        "the committed market_opportunity_search report is not reproduced "
        "byte-identically by a fresh run: it is stale (e.g. the data/ file "
        "count moved) and must be regenerated and re-committed"
    )


# ---------------------------------------------------------------------------
# Synthetic unit tests (no canonical cache/state read, no committed writes,
# no data/raw access, no network; loaders/fingerprint seams monkeypatched
# or pointed at tmp_path where needed)
# ---------------------------------------------------------------------------


def _measured(**over):
    base = {
        "id": "synthetic_segment",
        "title": "Synthetic",
        "instruments": ["AAA", "BBB"],
        "is_reference_only": False,
        "panel_rows": 5000,
        "union_rows": 5000,
        "first": "2006-01-03",
        "last": "2026-01-02",
        "churn": 0.0,
        "folds": 21,
        "first_test": "2016-01-04",
        "last_test": "2026-01-02",
        "bets": 1.8,
        "annual_vol": 0.15,
        "representative_dollar_volume": 2_000_000_000.0,
        "cost_drag_pct_per_year": 0.72,
        "hurdle_fraction": 0.048,
    }
    base.update(over)
    return base


def _segment(**over):
    base = {
        "id": "synthetic_segment",
        "eligibility": "open",
        "eligibility_reason": "synthetic open",
        "title": "Synthetic",
        "instruments": ["AAA", "BBB"],
        "prior_b": 3,
        "prior_b_text": "synthetic b",
        "prior_f": 4,
        "prior_f_text": "synthetic f",
        "gross_prior": 2,
        "gross_prior_text": "synthetic gross",
    }
    base.update(over)
    return base


def _scored(**meas_over):
    return mod.score_segment(_segment(), _measured(**meas_over), {})


def _screen_payload_screen(**over):
    base = {
        "spec": dict(mod.PRE_DECLARED_SCREEN),
        "panel_rows": 5000,
        "first": "2006-01-03",
        "last": "2026-01-02",
        "rebalances": 240,
        "held_set_changes": 100,
        "turnover_sessions": 120,
        "turnover_units_per_year": 1.5,
        "gross_annual": 0.05,
        "net_annual": 0.04,
        "gross_vol": 0.12,
        "gross_sharpe": 0.4,
        "net_sharpe": 0.33,
        "cost_drag_annual": 0.001,
        "benchmark_net_annual": 0.06,
        "benchmark_net_sharpe": 0.5,
        "excess_gross_annual": -0.01,
        "excess_net_annual": -0.02,
        "excess_net_sharpe": -0.2,
        "excess_pre_2015_annual": -0.01,
        "excess_post_2015_annual": -0.03,
        "excess_pre_2015_sharpe": -0.1,
        "excess_post_2015_sharpe": -0.3,
        "single": {
            "DBC": {
                "gross_annual": 0.03,
                "net_annual": 0.02,
                "net_sharpe": 0.2,
                "excess_net_annual": -0.01,
                "turnover_units_per_year": 1.0,
            }
        },
    }
    base.update(over)
    return base


def _synthetic_payload(**over):
    measured = _measured()
    scored = mod.score_segment(_segment(), measured, {})
    files = [
        {
            "kind": "daily_ohlcv",
            "file": "README.md",
            "rows": 10,
            "first": "2020-01-02",
            "last": "2020-01-15",
            "timezone": "UTC",
            "columns": "Close,Volume",
            "modal_spacing": "1 days",
            "missing_close": 0,
            "duplicate_timestamps": 0,
            "non_positive_close": 0,
            "zero_volume_rows": 0,
            "median_dollar_volume": 1e9,
        }
    ] * 30
    payload = {
        "cycle": mod.CYCLE,
        "cost_model": {
            "commission_bps": 1.0,
            "slippage_bps": 2.0,
            "round_trip_bps": 3.0,
            "risk_free_annual": 0.02,
            "absent_frictions": ["borrow", "impact", "spread"],
            "max_monthly_long_only_drag_pct": 0.72,
        },
        "files": files,
        "scored": [dict(scored, id=s["id"]) for s in mod.SEGMENTS],
        "ranked": [scored],
        "selected_id": "commodity_complex",
        "eligible_ids": ["commodity_complex"],
        "prior_lines": [{"id": "reversal_001", "verified": True}],
        "prior_books": [{"id": "book", "verified": True}],
        "screen": _screen_payload_screen(),
        "preregistration": {
            "id": "commoditytrend_001",
            "config": "config/commoditytrend_001.yaml",
            "hypothesis": "research/hypotheses/commoditytrend_001.md",
            "config_sha256": "a" * 64,
            "hypothesis_sha256": "b" * 64,
            "universe": ["DBC", "BNO", "UNG", "GLD"],
            "min_folds": 10,
            "measured_common_inception": "2015-01-02",
            "measured_folds_at_freeze": 3,
            "status_at_freeze": "FAILED",
        },
        "conditional_candidate": dict(mod.CONDITIONAL_CANDIDATE),
        "data_unchanged": True,
        "config_unchanged": True,
        "artifacts_unchanged": True,
        "data_file_count": 40,
        "config_file_count": 10,
    }
    payload.update(over)
    return payload


def test_frozen_constants_and_preregistered_pins():
    assert mod.CYCLE == "947"
    assert (mod.WF_TRAIN_YEARS, mod.WF_TEST_MONTHS, mod.WF_STEP_MONTHS) == (10.0, 12.0, 6.0)
    assert (mod.WF_PURGE_DAYS, mod.WF_EMBARGO_DAYS) == (21, 21)
    assert mod.MIN_FOLDS == 15
    assert mod.BUSINESS_DAYS_FOR_MIN_FOLDS == 2520 + 252 + 14 * 126 == 4536
    assert mod.MAX_MONTHLY_LONG_ONLY_TURNOVER == 24.0
    assert mod.PRE_REGISTERED["id"] == "commoditytrend_001"
    assert mod.PRE_REGISTERED["universe"] == ["DBC", "BNO", "UNG", "GLD"]
    assert mod.PRE_REGISTERED["lookback_sessions"] == 252
    assert mod.PRE_REGISTERED["skip_sessions"] == 21
    assert mod.PRE_REGISTERED["round_trip_bps"] == 3.0
    assert mod.PRE_REGISTERED["risk_free_annual"] == 0.02
    assert mod.PRE_REGISTERED["min_folds"] == 10
    assert mod.PRE_DECLARED_SCREEN["universe"] == ["DBC", "GLD"]
    assert mod.PRE_DECLARED_SCREEN["lookback_sessions"] == 252
    assert mod.PRE_DECLARED_SCREEN["skip_sessions"] == 21
    assert mod.PRE_DECLARED_SCREEN["signal_lag_sessions"] == 1
    assert mod.CONDITIONAL_CANDIDATE["id"] == "commoditytrend_001"
    assert mod.CONDITIONAL_CANDIDATE["universe"] == ["DBC", "BNO", "UNG", "GLD"]


def test_segments_priors_and_books_shape():
    ids = [s["id"] for s in mod.SEGMENTS]
    assert ids == [
        "equity_broad_index",
        "equity_gics_sectors",
        "real_assets_reit",
        "rates_duration",
        "commodity_complex",
        "crypto_funding",
        "equity_volatility",
        "single_name_equities",
        "short_leg_relative_value",
        "session_timing",
        "vol_scaled_overlays",
    ]
    assert [s["id"] for s in mod.SEGMENTS if s["eligibility"] == "open"] == ["commodity_complex"]
    assert len(set(ids)) == 11
    for seg in mod.SEGMENTS:
        assert 1 <= seg["prior_b"] <= 5
        assert 1 <= seg["prior_f"] <= 5
        assert 1 <= seg["gross_prior"] <= 5
        assert seg["prior_b_text"] and seg["prior_f_text"] and seg["gross_prior_text"]
        assert seg["eligibility_reason"]
    assert len(mod.PRIOR_LINES) == 10
    assert all(line["status_quote"] for line in mod.PRIOR_LINES)
    assert len(mod.PRIOR_BOOKS) == 3
    assert mod.PRIOR_BOOKS[0]["symbols"] == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert "DBC" in mod.PRIOR_BOOKS[1]["symbols"]


def test_fail_sha256_and_formatters(tmp_path):
    with pytest.raises(mod.SearchError, match="boom"):
        mod.fail("boom")
    target = tmp_path / "x.bin"
    target.write_bytes(b"abc")
    import hashlib

    assert mod.sha256_file(target) == hashlib.sha256(b"abc").hexdigest()
    assert mod._fmt(1234.5) == "1,234.500000"
    assert mod._fmt(1.5, digits=2) == "1.50"
    assert mod._pct(0.1234) == "12.3400%"
    assert mod._pct(0.0, digits=2) == "0.00%"


def test_score_hurdle_boundaries():
    assert mod.score_hurdle(0.0) == 5
    assert mod.score_hurdle(0.05) == 5
    assert mod.score_hurdle(0.050001) == 4
    assert mod.score_hurdle(0.10) == 4
    assert mod.score_hurdle(0.20) == 3
    assert mod.score_hurdle(0.40) == 2
    assert mod.score_hurdle(0.400001) == 1
    assert mod.score_hurdle(float("inf")) == 1


def test_score_data_quality_thresholds_and_notes():
    assert mod.score_data_quality(_measured(is_reference_only=True))[0] == 1
    assert mod.score_data_quality(_measured(folds=20))[0] == 5
    assert mod.score_data_quality(_measured(folds=19))[0] == 4
    assert mod.score_data_quality(_measured(folds=15))[0] == 4
    assert mod.score_data_quality(_measured(folds=8))[0] == 3
    assert mod.score_data_quality(_measured(folds=3))[0] == 2
    assert mod.score_data_quality(_measured(folds=2))[0] == 1
    score, text = mod.score_data_quality(_measured(folds=5, churn=0.02, panel_rows=100))
    assert score == 2
    assert "calendar churn 2.00%" in text
    assert "only 100 common sessions" in text


def test_score_robustness_thresholds():
    assert mod.score_robustness(_measured(is_reference_only=True))[0] == 1
    assert mod.score_robustness(_measured(folds=20, bets=5.0))[0] == 5
    assert mod.score_robustness(_measured(folds=20, bets=4.9))[0] == 4
    assert mod.score_robustness(_measured(folds=15, bets=3.0))[0] == 4
    assert mod.score_robustness(_measured(folds=15, bets=2.9))[0] == 3
    assert mod.score_robustness(_measured(folds=8, bets=0.5))[0] == 3
    assert mod.score_robustness(_measured(folds=3, bets=0.5))[0] == 2
    assert mod.score_robustness(_measured(folds=2, bets=9.0))[0] == 1


def test_score_liquidity_thresholds():
    assert mod.score_liquidity(_measured(is_reference_only=True))[0] == 1
    assert mod.score_liquidity(_measured(representative_dollar_volume=1e9))[0] == 5
    assert mod.score_liquidity(_measured(representative_dollar_volume=250e6))[0] == 4
    assert mod.score_liquidity(_measured(representative_dollar_volume=50e6))[0] == 3
    assert mod.score_liquidity(_measured(representative_dollar_volume=10e6))[0] == 2
    score, text = mod.score_liquidity(_measured(representative_dollar_volume=9e6))
    assert score == 1
    assert "$9,000,000/day" in text


def test_score_diversification_overlap_counts():
    untouched = _measured(instruments=["NEW1", "NEW2"])
    assert mod.score_diversification(_segment(), untouched)[0] == 5
    one_book = _measured(instruments=["SPY", "NEW1"])  # incumbent + csmomentum both hold SPY: 2 books
    score, text = mod.score_diversification(_segment(), one_book)
    assert score == 3  # SPY sits in incumbent and csmomentum books
    assert "1 of 2 instruments" in text
    only_sector = _measured(instruments=["XLB"])
    assert mod.score_diversification(_segment(), only_sector)[0] == 3  # csmomentum + sectorrotation
    none_overlap = _measured(instruments=["ZZZ"])
    assert mod.score_diversification(_segment(), none_overlap)[0] == 5


def test_score_segment_c_is_min_and_reference_only():
    scored = _scored()
    assert scored["hurdle_score"] == 5  # 0.048 <= 0.05
    assert scored["gross_prior_score"] == 2
    assert scored["scores"]["c"] == 2
    assert scored["total"] == sum(scored["scores"].values())
    assert set(scored["scores"]) == set("abcdefg")
    assert all(scored["notes"][k] for k in "abcdefg")
    ref = mod.score_segment(
        _segment(), _measured(is_reference_only=True, hurdle_fraction=0.01), {}
    )
    assert ref["hurdle_score"] == 1
    assert ref["scores"]["c"] == 1
    assert "NOT measurable" in ref["notes"]["c"]


def test_effective_independent_bets_closed_forms():
    identical = pd.DataFrame({"a": [0.01, -0.01, 0.02, 0.0], "b": [0.01, -0.01, 0.02, 0.0]})
    assert mod.effective_independent_bets(identical) == pytest.approx(1.0)
    single = pd.DataFrame({"a": [0.01, -0.01, 0.02]})
    assert mod.effective_independent_bets(single) == pytest.approx(1.0)
    flat = pd.DataFrame({"a": [0.0, 0.0, 0.0], "b": [0.0, 0.0, 0.0]})
    assert mod.effective_independent_bets(flat) == 0.0
    mixed = pd.DataFrame(
        {"a": [0.01, -0.01, 0.02, 0.0], "b": [0.02, 0.01, -0.01, 0.03]}
    )
    assert 1.0 < mod.effective_independent_bets(mixed) <= 2.0


def test_month_end_sessions():
    index = pd.DatetimeIndex(["2024-01-02", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-15"])
    assert [str(d.date()) for d in mod.month_end_sessions(index)] == [
        "2024-01-31",
        "2024-02-29",
        "2024-03-15",
    ]
    assert mod.month_end_sessions(pd.DatetimeIndex([])) == []


def test_load_close_and_dollar_volume_tmp_daily_and_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    index = pd.bdate_range("2024-01-02", periods=3, tz="UTC")
    frame = pd.DataFrame(
        {"Close": [100.0, 110.0, 99.0], "Volume": [10.0, 20.0, 30.0]}, index=index
    )
    frame.to_parquet(tmp_path / "AAA.parquet")
    close = mod.load_close("AAA")
    assert list(close) == [100.0, 110.0, 99.0]
    assert list(mod.load_dollar_volume("AAA")) == [1000.0, 2200.0, 2970.0]
    with pytest.raises(mod.SearchError, match="missing cached series"):
        mod.load_close("MISSING")
    with pytest.raises(mod.SearchError, match="missing cached series"):
        mod.load_close("BTCUSDT")


def test_load_close_crypto_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    crypto_dir = tmp_path / "crypto"
    crypto_dir.mkdir()
    frame = pd.DataFrame(
        {
            "datetime": pd.to_datetime(["2024-01-01", "2024-01-02"]).tz_localize("UTC"),
            "close": [10.0, 20.0],
            "quote_volume": [100.0, 200.0],
        }
    )
    frame.to_parquet(crypto_dir / "BTCUSDT_spot_1d_binance.parquet")
    close = mod.load_close("BTCUSDT")
    assert list(close) == [10.0, 20.0]
    assert str(close.index.tz) == "UTC"
    assert list(mod.load_dollar_volume("BTCUSDT")) == [1000.0, 4000.0]


def test_daily_and_crypto_facts_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    index = pd.bdate_range("2024-01-02", periods=4, tz="UTC")
    frame = pd.DataFrame(
        {
            "Close": [100.0, 0.0, np.nan, 110.0],
            "Volume": [10.0, 0.0, 5.0, 10.0],
        },
        index=index,
    )
    path = tmp_path / "AAA.parquet"
    frame.to_parquet(path)
    facts = mod._daily_facts(path)
    assert facts["kind"] == "daily_ohlcv"
    assert facts["rows"] == 4
    assert facts["missing_close"] == 1
    assert facts["non_positive_close"] == 1
    assert facts["zero_volume_rows"] == 1
    assert facts["duplicate_timestamps"] == 0
    bad = tmp_path / "BAD.parquet"
    pd.DataFrame({"Close": [1.0]}, index=index[:1]).to_parquet(bad)
    with pytest.raises(mod.SearchError, match="no Volume column"):
        mod._daily_facts(bad)
    funding = pd.DataFrame(
        {
            "datetime": pd.date_range("2024-01-01", periods=3, freq="8h", tz="UTC"),
            "fundingRate": [0.0001, 0.0002, 0.0003],
        }
    )
    fpath = tmp_path / "funding.parquet"
    funding.to_parquet(fpath)
    ffacts = mod._crypto_facts(fpath)
    assert ffacts["kind"] == "funding_8h"
    assert ffacts["modal_spacing"] == "8h"
    assert ffacts["funding_mean"] == pytest.approx(0.0002)


def test_inventory_tmp_tree(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path / "data" / "raw")
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "notes.txt").write_text("hello")
    index = pd.bdate_range("2024-01-02", periods=2, tz="UTC")
    pd.DataFrame({"Close": [1.0, 2.0], "Volume": [3.0, 4.0]}, index=index).to_parquet(
        raw / "AAA.parquet"
    )
    rows = mod.inventory()
    kinds = {row["file"].split("/")[-1]: row["kind"] for row in rows}
    assert kinds["notes.txt"] == "non_parquet"
    assert kinds["AAA.parquet"] == "daily_ohlcv"


def test_verify_preregistration_tmp_success_and_drift(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    config_dir = tmp_path / "config"
    hyp_dir = tmp_path / "research" / "hypotheses"
    config_dir.mkdir(parents=True)
    hyp_dir.mkdir(parents=True)
    config = {
        "candidate_id": "commoditytrend_001",
        "universe": ["DBC", "BNO", "UNG", "GLD"],
        "signal": {
            "lookback_sessions": 252,
            "skip_sessions": 21,
            "rebalance_schedule": "month_end",
            "signal_lag_days": 1,
        },
        "cost_model": {"total_round_trip_bps": 3.0, "risk_free_rate_annual": 0.02},
        "data_gate": {
            "min_folds": 10,
            "measured_common_inception_at_freeze": "2015-01-02",
            "measured_folds_at_freeze": 3,
            "status_at_freeze": "FAILED",
        },
    }
    import yaml

    (config_dir / "commoditytrend_001.yaml").write_text(yaml.safe_dump(config))
    needles = [
        "## Mechanism Description",
        "## Expected direction and magnitude",
        "## Holding horizon",
        "## Asset universe",
        "## Features and data sources",
        "## Entry / exit rules",
        "## Benchmark",
        "## Known confounders",
        "## Falsification condition (pre-registered)",
        "## Cost model assumptions",
        "## Data gate (pre-registered, measured at the freeze, currently FAILED)",
    ]
    (hyp_dir / "commoditytrend_001.md").write_text("\n".join(needles))
    result = mod.verify_preregistration()
    assert result["id"] == "commoditytrend_001"
    assert result["universe"] == ["DBC", "BNO", "UNG", "GLD"]
    assert result["measured_folds_at_freeze"] == 3
    assert len(result["config_sha256"]) == 64
    config["universe"] = ["SPY"]
    (config_dir / "commoditytrend_001.yaml").write_text(yaml.safe_dump(config))
    with pytest.raises(mod.SearchError, match="universe is not the frozen universe"):
        mod.verify_preregistration()


def test_measure_segment_synthetic(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "RAW_DIR", tmp_path)
    index = pd.bdate_range("2020-01-02", periods=6, tz="UTC")
    aaa = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=index)
    bbb = pd.Series([200.0, 198.0, 196.0, np.nan, 192.0, 190.0], index=index)
    closes = {"AAA": aaa, "BBB": bbb}
    monkeypatch.setattr(mod, "load_close", lambda s: closes[s])
    monkeypatch.setattr(mod, "load_dollar_volume", lambda s: closes[s] * 1000.0)
    monkeypatch.setattr(
        mod,
        "generate_walkforward_splits",
        lambda *a, **k: [{"test_start": "2020-06-01", "test_end": "2020-07-01"}] * 3,
    )
    measured = mod.measure_segment(
        _segment(), {"max_monthly_long_only_drag_pct": 0.72}
    )
    assert measured["panel_rows"] == 5
    assert measured["union_rows"] == 6
    assert measured["churn"] == pytest.approx(1 - 5 / 6)
    assert measured["folds"] == 3
    assert measured["first_test"] == "2020-06-01"
    assert measured["representative_dollar_volume"] > 0
    with pytest.raises(mod.SearchError, match="names neither"):
        mod.measure_segment(_segment(instruments=[], reference=[]), {})


def test_feasibility_screen_synthetic(monkeypatch):
    index = pd.bdate_range("2020-01-02", periods=400, tz="UTC")
    up = pd.Series(100.0 * (1.001 ** np.arange(400)), index=index, name="DBC")
    down = pd.Series(100.0 * (0.999 ** np.arange(400)), index=index, name="GLD")
    closes = {"DBC": up, "GLD": down}
    monkeypatch.setattr(mod, "load_close", lambda s: closes[s])
    screen = mod.feasibility_screen(0.0003)
    assert screen["panel_rows"] == 400
    assert screen["rebalances"] == len(mod.month_end_sessions(index))
    assert set(screen["single"]) == {"DBC", "GLD"}
    for key in (
        "gross_annual",
        "net_annual",
        "net_sharpe",
        "excess_net_annual",
        "cost_drag_annual",
        "benchmark_net_annual",
        "turnover_units_per_year",
    ):
        assert key in screen
    assert screen["cost_drag_annual"] >= 0.0
    flat = pd.Series(100.0, index=index, name="DBC")
    monkeypatch.setattr(mod, "load_close", lambda s: flat)
    flat_screen = mod.feasibility_screen(0.0003)
    assert flat_screen["gross_annual"] == 0.0
    assert flat_screen["net_sharpe"] == 0.0


def test_render_tables_synthetic():
    inventory_text = mod.render_inventory_table(
        [
            {
                "kind": "daily_ohlcv",
                "file": "data/raw/AAA.parquet",
                "rows": 10,
                "first": "2020-01-02",
                "last": "2020-01-15",
                "modal_spacing": "1 days",
                "missing_close": 0,
                "duplicate_timestamps": 0,
                "non_positive_close": 0,
                "zero_volume_rows": 0,
                "median_dollar_volume": 1_000_000.0,
            },
            {
                "kind": "funding_8h",
                "file": "data/raw/crypto/f.parquet",
                "rows": 9,
                "first": "2020-01-01",
                "last": "2020-01-03",
                "modal_spacing": "8h",
                "missing_close": 0,
                "duplicate_timestamps": 0,
                "non_positive_close": 0,
                "zero_volume_rows": 0,
            },
        ]
    )
    assert "$1,000,000" in inventory_text
    assert "| 9 |" in inventory_text
    scored = _scored()
    score_text = mod.render_score_table([scored])
    assert "**" in score_text and "/35**" in score_text
    assert "synthetic_segment" in score_text
    measured_text = mod.render_measured_table([scored])
    assert "2006-01-03" in measured_text
    assert "$2,000,000,000" in measured_text


def test_rejection_reasons_cover_all_segments_with_measured_numbers():
    payload = _synthetic_payload(screen=_screen_payload_screen(excess_net_annual=-0.0123))
    reasons = mod.rejection_reasons(payload)
    assert set(reasons) == {s["id"] for s in mod.SEGMENTS}
    assert all(len(text) > 80 for text in reasons.values())
    assert "-1.2300%" in reasons["commodity_complex"]
    assert "120 turnover" in reasons["commodity_complex"]


def test_run_checks_synthetic_payload_pass_and_defect():
    payload = _synthetic_payload()
    checks = mod.run_checks(payload)
    by_name = {c["name"]: c["pass"] for c in checks}
    assert by_name["inventory_covers_data_raw"] is True
    assert by_name["cost_model_measured"] is True
    assert by_name["seven_dimensions_scored"] is True
    assert by_name["totals_consistent"] is True
    assert by_name["exactly_one_open_segment"] is True
    assert by_name["committed_artifacts_unchanged"] is True
    assert all(by_name.values()), by_name
    payload["artifacts_unchanged"] = False
    by_name2 = {c["name"]: c["pass"] for c in mod.run_checks(payload)}
    assert by_name2["committed_artifacts_unchanged"] is False


def test_render_report_and_experiment_synthetic():
    payload = _synthetic_payload()
    # render_* iterate ranked rows; give them segment ids covering reasons keys lookup
    payload["ranked"] = [dict(payload["ranked"][0], id=sid) for sid in
                         [s["id"] for s in mod.SEGMENTS]]
    report = mod.render_report(payload)
    experiment = mod.render_experiment(payload)
    assert "market_opportunity_search_001" in report
    assert "Cycle 947" in report
    assert "commoditytrend_001" in report
    assert "Number of trials" in experiment
    assert "OVERALL" not in experiment


def test_main_exit_codes_tmp_paths(monkeypatch, tmp_path, capsys):
    payload = _synthetic_payload()
    payload["ranked"] = [dict(payload["ranked"][0], id="commodity_complex")]
    monkeypatch.setattr(mod, "build_payload", lambda: payload)
    monkeypatch.setattr(
        mod, "run_checks", lambda p: [{"name": "x", "pass": True, "detail": "ok"}]
    )
    out_report = tmp_path / "report.md"
    out_exp = tmp_path / "exp.md"
    monkeypatch.setattr(mod, "OUT_REPORT", out_report)
    monkeypatch.setattr(mod, "OUT_EXP", out_exp)
    assert mod.main(["--no-report"]) == 0
    captured = capsys.readouterr()
    assert "OVERALL: PASS" in captured.out
    assert not out_report.exists()
    assert mod.main([]) == 0
    assert out_report.exists() and out_exp.exists()
    monkeypatch.setattr(
        mod, "run_checks", lambda p: [{"name": "x", "pass": False, "detail": "bad"}]
    )
    assert mod.main(["--no-report"]) == 1

    def _boom():
        raise mod.SearchError("synthetic failure")

    monkeypatch.setattr(mod, "build_payload", _boom)
    assert mod.main(["--no-report"]) == 2
