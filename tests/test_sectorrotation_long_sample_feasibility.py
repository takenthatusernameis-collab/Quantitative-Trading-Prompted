"""Regression tests for the sectorrotation_001 long-sample feasibility backtest.

The tool (``research/sectorrotation_long_sample_feasibility.py``) publishes the
long-sample feasibility evidence for the frozen ``sectorrotation_001`` candidate
in the pattern of ``research/promotion_feasibility_backtest.py``.  These tests
pin the invariants that make that evidence trustworthy:

* the tool runs standalone from the repository root and never mutates the raw
  cache,
* the headline long-sample number is re-derivable from the cached data alone
  and is the value published in the committed report,
* the aligned price frame is still the one that was frozen in the
  pre-registration (content hash ``5e2d48e6579a53cd``),
* the config-faithful month-end rebalance is point-in-time (a position is only
  ever held from the session after the month-end that produced it), and
* the gate table and its decision mapping are applied as documented in
  ``config/promotion_gates.yaml``.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.sectorrotation_long_sample_feasibility as feas
from src.evaluation.sharpe import sharpe_ratio
from src.evaluation.utils import max_drawdown
from src.features.momentum import compute_momentum, select_top_decile

REPORT = ROOT / "research" / "reports" / "sectorrotation_long_sample_feasibility_001.md"
UNIVERSE = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]

# Published in the committed report (canonical convention, invested sample).
REFERENCE_SHARPE = 0.472367
REFERENCE_PSR_TARGET_09 = 0.006618


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _raw_hashes() -> dict[str, str]:
    return {s: _sha256(ROOT / "data" / "raw" / f"{s}.parquet") for s in UNIVERSE}


def _aligned_close() -> pd.DataFrame:
    data = feas.fetch_universe(UNIVERSE, "1998-12-22", "2026-10-08", force=False)
    close = data.xs("Close", level=0, axis=1)
    return close.ffill().dropna(how="all")


def test_tool_runs_standalone_and_is_read_only():
    before = _raw_hashes()
    proc = subprocess.run(
        [sys.executable, "research/sectorrotation_long_sample_feasibility.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "NO-GO" in proc.stdout
    assert _raw_hashes() == before


def test_aligned_frame_is_the_preregistered_one():
    close = _aligned_close()
    assert close.shape == (6991, 9)
    assert int(close.isna().sum().sum()) == 0
    assert feas.content_hash(close).startswith(feas.ALIGNED_FRAME_HASH_PREFIX)


def test_headline_metrics_are_reproducible_from_the_cached_data():
    close = _aligned_close()
    momentum = compute_momentum(close, lookback=252, skip=21)
    mask = select_top_decile(momentum, top_fraction=0.5)
    weights, segments = feas.build_monthly_weights(
        close, mask, feas.month_end_dates(close.index)
    )
    assert segments, "no rebalance was produced"
    cost_per_trade = feas.get_cost_params()[0] + feas.get_cost_params()[1]
    net_ret, turnover = feas.portfolio_returns(close, weights, cost_per_trade)
    invested = close.index[weights.sum(axis=1) > 0]
    stats = feas.compute_stats(net_ret, weights, turnover, invested, cost_per_trade)
    assert stats["sharpe_canonical"] == pytest.approx(REFERENCE_SHARPE, abs=5e-7)
    assert stats["sharpe_canonical"] == pytest.approx(
        sharpe_ratio(net_ret.loc[invested]), abs=1e-12
    )
    assert stats["max_drawdown"] == pytest.approx(max_drawdown(net_ret.loc[invested]), abs=1e-12)
    report_text = REPORT.read_text()
    assert f"{stats['sharpe_canonical']:.6f}" in report_text
    assert f"{REFERENCE_PSR_TARGET_09:.6f}" in report_text


def test_month_end_dates_are_the_last_trading_day_of_each_month():
    idx = pd.DatetimeIndex(
        ["2020-01-30", "2020-01-31", "2020-02-03", "2020-02-28"], tz="UTC"
    )
    got = feas.month_end_dates(idx)
    assert [d.date().isoformat() for d in got] == ["2020-01-31", "2020-02-28"]


def test_monthly_weights_are_point_in_time():
    idx = pd.DatetimeIndex(
        [
            "2020-01-02", "2020-01-03", "2020-01-31", "2020-02-03", "2020-02-04",
            "2020-02-28", "2020-03-02", "2020-03-31", "2020-04-01",
        ],
        tz="UTC",
    )
    close = pd.DataFrame(
        np.arange(len(idx) * 2, dtype=float).reshape(len(idx), 2) + 100.0,
        index=idx,
        columns=["A", "B"],
    )
    # A is always stronger than B -> the mask selects A only
    mask = pd.DataFrame(
        [[True, False]] * len(idx),
        index=idx,
        columns=["A", "B"],
    )
    weights, segments = feas.build_monthly_weights(close, mask, feas.month_end_dates(idx))
    assert len(segments) == 3  # January, February and March month-ends
    for seg in segments:
        # the position is only held from the session after the signal date
        assert seg["effective_date"] > seg["signal_date"]
        assert weights.loc[seg["effective_date"], "A"] == pytest.approx(1.0)
        assert weights.loc[seg["effective_date"], "B"] == pytest.approx(0.0)
    # a month-end with no signal (all-False mask) carries no position
    empty = pd.DataFrame(False, index=idx, columns=["A", "B"])
    w_empty, seg_empty = feas.build_monthly_weights(close, empty, feas.month_end_dates(idx))
    assert seg_empty == []
    assert float(w_empty.abs().sum(axis=1).max()) == 0.0


def test_gate_decision_mapping_matches_the_documented_policy():
    gates = feas.load_yaml(feas.CONFIG_GATES)
    base = {
        "track_record_length": 1000.0,
        "full_period_sharpe": 1.0,
        "rolling_63d_sharpe": 1.0,
        "max_drawdown": -0.05,
        "rolling_63d_max_dd": -0.05,
    }
    gates_res, failed, decision, zone = feas.evaluate_gates(
        gates, base, psr_value=0.99, regime_flips_applicable=False
    )
    assert failed == []
    assert decision == "GO"
    assert gates_res["regime_flips"]["status"] == "not_applicable"

    # only the PSR gate fails, inside the grey zone -> INCONCLUSIVE
    _, failed, decision, zone = feas.evaluate_gates(
        gates, base, psr_value=0.70, regime_flips_applicable=False
    )
    assert failed == ["psr"]
    assert zone == "grey_zone"
    assert decision == "INCONCLUSIVE"

    # only the PSR gate fails, below the grey zone -> NO-GO
    _, failed, decision, zone = feas.evaluate_gates(
        gates, base, psr_value=0.10, regime_flips_applicable=False
    )
    assert failed == ["psr"]
    assert zone == "below_grey"
    assert decision == "NO-GO"

    # another gate fails -> NO-GO regardless of the PSR
    bad = dict(base)
    bad["full_period_sharpe"] = 0.4
    _, failed, decision, _ = feas.evaluate_gates(
        gates, bad, psr_value=0.99, regime_flips_applicable=False
    )
    assert "full_period_sharpe" in failed
    assert decision == "NO-GO"

    # a short record is inconclusive
    short = dict(base)
    short["track_record_length"] = 10.0
    _, failed, decision, _ = feas.evaluate_gates(
        gates, short, psr_value=0.99, regime_flips_applicable=False
    )
    assert decision == "INCONCLUSIVE"


def test_frozen_candidate_config_is_unchanged():
    cfg = feas.load_yaml(feas.CONFIG_CAND)
    assert cfg["candidate_id"] == "sectorrotation_001"
    assert list(cfg["universe"]) == UNIVERSE
    assert cfg["signal"]["lookback"] == 252
    assert cfg["signal"]["skip"] == 21
    assert cfg["signal"]["top_fraction"] == 0.5
    assert cfg["signal"]["rebalance_freq"] == "monthly"
    assert cfg["cost_model"]["total_round_trip_bps"] == 3.0


def test_frozen_constants_and_paths_are_pinned():
    assert feas.PSR_TARGET_COMPARABLE == 1.4178
    assert feas.PSR_TARGET_CANDIDATE == 0.9
    assert feas.PSR_SEED == 20240101
    assert feas.PSR_N_BOOTSTRAP == 1000
    assert feas.PSR_BLOCK_SIZE == 22
    assert feas.DSR_N_CONFIGS == 18
    assert feas.DSR_SEED == 42
    assert feas.WF_EXPECTED_FOLDS == 36
    assert feas.ALIGNED_FRAME_HASH_PREFIX == "5e2d48e6579a53cd"
    assert feas.PRE_REGISTERED_FIRST_SIGNAL == "2000-01-24"
    assert feas.CONFIG_CAND.name == "sectorrotation_candidate_001.yaml"
    assert feas.CONFIG_GATES.name == "promotion_gates.yaml"
    assert feas.REPORT_MD == feas.REPORTS_DIR / "sectorrotation_long_sample_feasibility_001.md"
    assert feas.get_cost_params() == (0.0001, 0.0002)


def test_sha256_file_and_load_yaml_tmp(tmp_path):
    target = tmp_path / "payload.bin"
    target.write_bytes(b"abc")
    # FIPS 180-4 known vector for b"abc"
    assert feas.sha256_file(target) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    with pytest.raises(FileNotFoundError):
        feas.sha256_file(tmp_path / "missing.bin")
    yml = tmp_path / "cfg.yaml"
    yml.write_text("a: 1\nb:\n  - x\n")
    assert feas.load_yaml(yml) == {"a": 1, "b": ["x"]}
    with pytest.raises(FileNotFoundError):
        feas.load_yaml(tmp_path / "missing.yaml")


def test_content_hash_is_deterministic_and_value_sensitive():
    idx = pd.DatetimeIndex(["2020-01-02", "2020-01-03"], tz="UTC")
    frame = pd.DataFrame({"A": [1.0, 2.0]}, index=idx)
    same = pd.DataFrame({"A": [1.0, 2.0]}, index=idx)
    changed = pd.DataFrame({"A": [1.0, 3.0]}, index=idx)
    assert feas.content_hash(frame) == feas.content_hash(same)
    assert len(feas.content_hash(frame)) == 64
    assert feas.content_hash(frame) != feas.content_hash(changed)


def test_clean_drops_non_finite_and_preserves_order():
    series = pd.Series([3.0, np.inf, 1.0, np.nan, -np.inf, 2.0])
    assert feas.clean(series).tolist() == [3.0, 1.0, 2.0]
    assert feas.clean(pd.Series([np.inf, np.nan])).empty


def test_git_revision_is_sha256_of_own_source():
    assert feas.git_revision() == hashlib.sha256(Path(feas.__file__).read_bytes()).hexdigest()


def test_month_end_dates_edge_cases():
    assert feas.month_end_dates(pd.DatetimeIndex([], tz="UTC")) == []
    single = pd.DatetimeIndex(["2020-01-15"], tz="UTC")
    assert [d.date().isoformat() for d in feas.month_end_dates(single)] == ["2020-01-15"]
    idx = pd.DatetimeIndex(["2020-01-30", "2020-01-31", "2020-02-28", "2020-03-02"], tz="UTC")
    assert [d.date().isoformat() for d in feas.month_end_dates(idx)] == [
        "2020-01-31",
        "2020-02-28",
        "2020-03-02",
    ]


def test_build_monthly_weights_ignores_close_and_trailing_month_end():
    idx = pd.DatetimeIndex(["2020-01-30", "2020-01-31"], tz="UTC")
    close = pd.DataFrame([[1.0, 2.0], [1.0, 2.0]], index=idx, columns=["A", "B"])
    other_close = pd.DataFrame([[9.0, 9.0], [9.0, 9.0]], index=idx, columns=["A", "B"])
    mask = pd.DataFrame([[True, False]] * 2, index=idx, columns=["A", "B"])
    month_ends = feas.month_end_dates(idx)
    weights, segments = feas.build_monthly_weights(close, mask, month_ends)
    weights_other, segments_other = feas.build_monthly_weights(other_close, mask, month_ends)
    pd.testing.assert_frame_equal(weights, weights_other)
    assert segments == segments_other == []  # no session after the final month-end
    assert float(weights.abs().sum(axis=1).max()) == 0.0


def test_portfolio_returns_closed_form_with_cost_drag():
    idx = pd.bdate_range("2020-01-01", periods=4, tz="UTC")
    close = pd.DataFrame(
        {"A": [100.0, 110.0, 110.0, 121.0], "B": [100.0] * 4}, index=idx
    )
    weights = pd.DataFrame(
        {"A": [0.0, 1.0, 1.0, 0.0], "B": [0.0] * 4}, index=idx
    )
    net_ret, turnover = feas.portfolio_returns(close, weights, cost_per_trade=0.01)
    # day0: no prior weight -> no turnover; day1: +10% - 1.0*1% cost; day3: exit cost only
    assert net_ret.tolist() == pytest.approx([0.0, 0.09, 0.0, -0.01])
    assert turnover.tolist() == [0.0, 1.0, 0.0, 1.0]


def test_compute_stats_degenerate_samples_return_sessions_only():
    idx = pd.bdate_range("2020-01-01", periods=2, tz="UTC")
    ret = pd.Series([0.01, 0.02], index=idx)
    weights = pd.DataFrame({"A": [1.0, 1.0]}, index=idx)
    turnover = pd.Series([0.0, 0.0], index=idx)
    assert feas.compute_stats(ret, weights, turnover, idx[:1], 0.0) == {"sessions": 1}
    assert feas.compute_stats(ret, weights, turnover, idx[:0], 0.0) == {"sessions": 0}


def test_compute_stats_constant_series_closed_forms():
    idx = pd.bdate_range("2020-01-01", periods=70, tz="UTC")
    ret = pd.Series([0.01] * 70, index=idx)
    weights = pd.DataFrame({"A": [1.0] * 70}, index=idx)
    turnover = pd.Series([0.0] * 70, index=idx)
    turnover.iloc[0] = 1e-10  # at the >1e-10 threshold: not a trade day
    turnover.iloc[1] = 2e-10  # above it: the only trade day
    stats = feas.compute_stats(ret, weights, turnover, idx, cost_per_trade=0.01)
    assert stats["sessions"] == 70
    assert stats["start_date"] == "2020-01-01"
    assert stats["sharpe_canonical"] == 0.0  # zero dispersion -> delegatee guard
    assert stats["cagr"] == pytest.approx(1.01**252 - 1.0)
    assert stats["total_return"] == pytest.approx(1.01**70 - 1.0)
    assert stats["max_drawdown"] == 0.0
    assert stats["profit_factor"] == float("inf")  # no losing gross day
    assert stats["trade_days"] == 1
    assert stats["turnover_total"] == pytest.approx(3e-10)
    assert stats["cost_drag_total"] == pytest.approx(3e-12)
    assert stats["avg_exposure"] == 1.0
    assert stats["best_day"] == stats["worst_day"] == 0.01


def test_compare_covers_every_operator_and_falls_back_to_equality():
    assert feas._compare(1.0, "gte", 1.0) is True
    assert feas._compare(1.0, "gt", 1.0) is False
    assert feas._compare(1.0, "lte", 1.0) is True
    assert feas._compare(1.0, "lt", 1.0) is False
    assert feas._compare(1.0, "gt", 1.5) is True
    assert feas._compare(1.0, "bogus", 1.0) is True
    assert feas._compare(1.0, "bogus", 1.5) is False


def test_evaluate_gates_synthetic_config_regime_applicable_and_unknown_zone():
    cfg = {
        "gates": [
            {"name": "track_record_length", "threshold": 126, "comparison": "gte"},
            {"name": "regime_flips", "threshold": 5, "comparison": "gte"},
            {"name": "psr", "threshold": 0.95, "comparison": "gt"},
        ],
        "decision_mapping": {
            "insufficient_track_record": "INCONCLUSIVE",
            "all_gates_pass": "GO",
            "psr_grey_zone_and_only_psr_gate_fails": "INCONCLUSIVE",
            "any_other_gate_fails": "NO-GO",
        },
    }
    values = {"track_record_length": 126.0, "regime_flips": 5.0}
    results, failed, decision, zone = feas.evaluate_gates(cfg, values, 0.96, True)
    assert failed == []
    assert decision == "GO"  # exactly 126 sessions is not the insufficient branch
    assert zone == "unknown"  # no psr_grey_zone in the synthetic config
    assert results["regime_flips"] == {
        "value": 5.0,
        "threshold": 5.0,
        "comparison": "gte",
        "pass": True,
        "status": "evaluated",
    }
    values["regime_flips"] = 4.0
    _, failed, decision, _ = feas.evaluate_gates(cfg, values, 0.96, True)
    assert failed == ["regime_flips"]
    assert decision == "NO-GO"


def test_real_gate_table_names_and_grey_zone_are_pinned():
    gates = feas.load_yaml(feas.CONFIG_GATES)
    assert [g["name"] for g in gates["gates"]] == [
        "track_record_length",
        "full_period_sharpe",
        "rolling_63d_sharpe",
        "max_drawdown",
        "rolling_63d_max_dd",
        "regime_flips",
        "psr",
    ]
    assert gates["psr_grey_zone"]["lower"] == 0.5
    assert gates["psr_grey_zone"]["upper"] == 0.95


def test_evaluate_walkforward_skips_short_folds_and_preserves_numbering():
    idx = pd.bdate_range("2020-01-01", periods=5, tz="UTC")  # Jan 1,2,3,6,7
    net_ret = pd.Series([0.01, -0.005, 0.02, 0.0, 0.01], index=idx)
    turnover = pd.Series([0.0, 1.0, 0.0, 0.0, 2.0], index=idx)
    base = {"train_start": "2019-01-01", "train_end": "2019-12-31"}
    splits = [
        {**base, "test_start": "2020-01-01", "test_end": "2020-01-02"},
        {**base, "test_start": "2020-01-03", "test_end": "2020-01-03"},  # 1 session: skipped
        {**base, "test_start": "2020-01-06", "test_end": "2020-01-07"},
    ]
    rows = feas.evaluate_walkforward(net_ret, turnover, splits)
    assert [row["fold"] for row in rows] == [1, 3]
    first, third = rows
    assert first["test_sessions"] == 2
    assert first["test_trades"] == 1
    assert first["test_positive"] is True
    assert first["test_max_dd"] == pytest.approx(-0.005)
    assert third["test_sessions"] == 2
    assert third["test_trades"] == 1
    assert third["test_max_dd"] == 0.0
    assert third["test_cagr"] == pytest.approx(1.01**126 - 1.0)
    assert feas.evaluate_walkforward(net_ret, turnover, []) == []


def test_main_fails_closed_when_raw_cache_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(feas, "RAW_DIR", tmp_path)
    assert feas.main() == 1
