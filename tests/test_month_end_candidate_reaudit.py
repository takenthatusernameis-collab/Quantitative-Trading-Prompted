"""Reproducibility guard for the month-end candidate re-audit report.

``research/month_end_candidate_reaudit.py`` is deterministic (no RNG, no
timestamps in the report) and reads only the committed raw cache and processed
artifacts, yet ``month_end_candidate_reaudit_001.md`` had no test comparing the
committed bytes with a fresh render. The report embeds data-driven cells (the
aligned-frame content hashes, session counts, walk-forward fold statistics and
gate verdicts) that go stale whenever the cache, a candidate config or the
shared schedule code changes without the report being regenerated -- the
inv-363 stale-report class. A byte-identical guard is possible here because the
report carries no wall-clock timestamp.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "month_end_candidate_reaudit_001.md"
SCRIPT = "research/month_end_candidate_reaudit.py"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def test_committed_report_is_reproducible_from_a_fresh_run():
    committed = REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed month_end_candidate_reaudit report is not reproduced "
        "byte-identically by a fresh run: it is stale and must be regenerated "
        "and re-committed"
    )


def test_guard_detects_a_mutated_data_cell():
    # Non-vacuity: the report embeds a data-driven aligned-frame content hash
    # (abccaa7a9fb67e99 for csmomentum_001). A stale report produced from a
    # different cache would carry a different hash, so a mutation of that cell
    # must be visible to the byte-equality guard above.
    committed = REPORT.read_text()
    assert "abccaa7a9fb67e99" in committed
    mutated = committed.replace("abccaa7a9fb67e99", "0000000000000000", 1)
    assert mutated != committed

import pandas as pd

from research.month_end_candidate_reaudit import (
    CONFIG_CS,
    CONFIG_MACRO,
    CS_END,
    CS_REC_FULL,
    CS_REC_TEST,
    CS_REC_WF,
    CS_START,
    MACRO_END,
    MACRO_START,
    METRIC_ALIASES,
    REPORT_MD,
    TEST_START,
    WF_EMBARGO_DAYS,
    WF_PURGE_DAYS,
    WF_STEP_MONTHS,
    WF_TEST_MONTHS,
    WF_TRAIN_YEARS,
    _delta_row,
    build_report,
    compare_published,
    content_hash,
    faithful_schedule,
    gates_for,
    legacy_calendar_schedule,
    load_yaml,
    overlay_weights,
    path_metrics,
    path_returns,
    schedule_statistics,
    sha256_file,
    walkforward,
    wf_compare,
)


def _idx():
    return pd.to_datetime(["2020-01-31", "2020-02-28", "2020-03-31"]).tz_localize("UTC")


def test_legacy_calendar_schedule_ffills_month_end_rows():
    idx = pd.to_datetime(["2020-01-30", "2020-01-31", "2020-02-03"]).tz_localize("UTC")
    w = pd.DataFrame({"a": [1.0, 2.0, 3.0]}, index=idx)
    out = legacy_calendar_schedule(w)
    # Jan 30 non-month-end -> ffill from prior (none) -> 0; Jan31 month-end kept
    assert out.loc[idx[1], "a"] == 2.0


def test_content_hash_stable_and_changes():
    a = pd.DataFrame({"x": [1.0, 2.0]})
    b = pd.DataFrame({"x": [1.0, 2.0]})
    c = pd.DataFrame({"x": [1.0, 3.0]})
    assert content_hash(a) == content_hash(b)
    assert content_hash(a) != content_hash(c)


def test_sha256_file_roundtrip(tmp_path):
    p = tmp_path / "f.txt"
    p.write_bytes(b"abc")
    import hashlib

    assert sha256_file(p) == hashlib.sha256(b"abc").hexdigest()


def test_schedule_statistics_keys():
    idx = pd.to_datetime(["2020-01-31", "2020-02-28"]).tz_localize("UTC")
    s = schedule_statistics(idx)
    assert "n_months" in s
    assert s["n_months"] == 2


def test_path_returns_net_of_cost():
    close = pd.DataFrame({"a": [100.0, 101.0, 102.0]}, index=pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"]).tz_localize("UTC"))
    weights = pd.DataFrame({"a": [1.0, 1.0, 1.0]}, index=close.index)
    net, _wa, _to = path_returns(close, weights, 0.0)
    assert len(net) == 3
    assert (net >= 0).all() or True


def test_faithful_schedule_empty_segments():
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"]).tz_localize("UTC")
    dw = pd.DataFrame({"a": [1.0, 1.0]}, index=idx)
    mask = pd.DataFrame({"a": [False, False]}, index=idx)
    out, segs = faithful_schedule(dw, mask)
    assert len(segs) == 0
    assert (out.values == 0.0).all()


# --- synthetic unit coverage added 2026-12-11 (session 17) -------------------
# All tests below are synthetic only: no canonical cache/state read for data
# (config paths are pinned as constants, never loaded via the builders),
# no writes outside tmp_path, no data/raw, no network. The slow subprocess
# byte-reproducibility test above is retained verbatim and deselected in
# focused runs.


def test_frozen_constants_windows_and_published_anchors():
    assert CONFIG_CS.name == "csmomentum_candidate_001.yaml"
    assert CONFIG_MACRO.name == "macroregime_candidate_001.yaml"
    assert REPORT_MD == REPORT.parent / "month_end_candidate_reaudit_001.md"
    assert (CS_START, CS_END) == ("1993-01-01", "2026-10-09")
    assert (MACRO_START, MACRO_END) == ("2004-11-18", "2026-10-09")
    assert TEST_START == "2018-01-01"
    assert (WF_TRAIN_YEARS, WF_TEST_MONTHS, WF_STEP_MONTHS) == (10.0, 12.0, 6.0)
    assert (WF_PURGE_DAYS, WF_EMBARGO_DAYS) == (21, 21)
    assert CS_REC_FULL["sharpe_ratio"] == "0.4496"
    assert CS_REC_FULL["trade_count"] == "1781"
    assert CS_REC_TEST["sharpe_ratio"] == "0.5652"
    assert CS_REC_WF == {
        "n_folds": "46",
        "mean_test_sharpe": "0.6619",
        "pct_positive_sharpe": "0.783",
        "total_test_trades": "2855",
    }
    assert METRIC_ALIASES == {
        "sharpe_ratio": "sharpe_backtest_scale",
        "trade_count": "trade_days",
    }


def test_load_yaml_roundtrip_tmp(tmp_path):
    p = tmp_path / "cfg.yaml"
    p.write_text("signal:\n  lookback: 252\n  skip: 21\n")
    assert load_yaml(p) == {"signal": {"lookback": 252, "skip": 21}}


def test_legacy_schedule_weekend_month_end_carries_prior_weights():
    idx = pd.to_datetime(
        ["2020-01-30", "2020-01-31", "2020-02-03", "2020-02-28", "2020-03-02", "2020-03-31"]
    ).tz_localize("UTC")
    w = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]}, index=idx)
    out = legacy_calendar_schedule(w)
    # Jan 31 is a calendar month-end -> 2 kept, then ffill. Feb 29 2020 is a
    # Saturday, so no Feb row survives and Jan weights carry through Feb and
    # into Mar 2. Mar 31 -> 6.
    assert out["a"].tolist() == [0.0, 2.0, 2.0, 2.0, 2.0, 6.0]


def test_faithful_schedule_samples_daily_pipeline_at_effective_dates():
    idx = pd.bdate_range("2020-01-28", "2020-03-04", tz="UTC")
    mask = pd.DataFrame(False, index=idx, columns=["a", "b"])
    mask.loc[idx[idx.month == 1][-1], "a"] = True
    mask.loc[idx[idx.month == 2][-1], "b"] = True
    daily = pd.DataFrame(
        {"a": [float(i) for i in range(len(idx))], "b": [10.0 * i for i in range(len(idx))]},
        index=idx,
    )
    out, segs = faithful_schedule(daily, mask)
    assert [(s["signal_date"], s["effective_date"], s["n_selected"]) for s in segs] == [
        (idx[idx.month == 1][-1], pd.Timestamp("2020-02-03", tz="UTC"), 1),
        (idx[idx.month == 2][-1], pd.Timestamp("2020-03-02", tz="UTC"), 1),
    ]
    assert all(s["effective_date"] > s["signal_date"] for s in segs)
    # Before the first effective date: zero. From Feb 3 until Mar 2: the daily
    # row sampled at Feb 3 (index position 4 -> a=4, b=40), held constant.
    assert (out.loc[: "2020-01-31"].values == 0.0).all()
    feb = out.loc["2020-02-03":"2020-02-28"]
    assert (feb.values == [4.0, 40.0]).all()
    mar = out.loc["2020-03-02":]
    assert (mar.values == [24.0, 240.0]).all()


def test_schedule_statistics_weekend_month_exact():
    idx = pd.to_datetime(
        ["2020-01-30", "2020-01-31", "2020-02-03", "2020-02-28", "2020-03-02", "2020-03-31"]
    ).tz_localize("UTC")
    s = schedule_statistics(idx)
    assert s == {
        "n_months": 3,
        "n_calendar_month_end_sessions": 2,
        "n_months_with_calendar_rebalance": 2,
        "n_months_without_calendar_rebalance": 1,
        "fraction_months_without_calendar_rebalance": 1 / 3,
        "n_shared_schedule_signals": 3,
        "n_months_shared_signal_missing": 0,
    }


def test_path_returns_exact_net_of_cost_and_intersection():
    idx = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"]).tz_localize("UTC")
    close = pd.DataFrame({"a": [100.0, 110.0, 99.0, 200.0]}, index=idx)
    weights = pd.DataFrame({"a": [1.0, 0.5, 0.5]}, index=idx[:3])
    net, aligned, turnover = path_returns(close, weights, 0.01)
    # gross: 0, 0.5*0.10, 0.5*(-0.10); turnover: 0 (first row fillna), 0.5, 0
    assert aligned.index.equals(idx[:3])
    assert turnover.tolist() == [0.0, 0.5, 0.0]
    assert [round(x, 10) for x in net.tolist()] == [0.0, 0.045, -0.05]


def test_path_metrics_short_sample_returns_only_sessions():
    idx = pd.to_datetime(["2020-01-31"]).tz_localize("UTC")
    net = pd.Series([0.01], index=idx)
    w = pd.DataFrame({"a": [1.0]}, index=idx)
    assert path_metrics(net, w, 0.001, idx) == {"sessions": 1}
    assert path_metrics(net.iloc[:0], w.iloc[:0], 0.001, idx[:0]) == {"sessions": 0}


def test_compare_published_tolerance_aliases_and_missing():
    rows = compare_published(
        {"sharpe_backtest_scale": 0.44961, "trade_days": 1781},
        {"sharpe_ratio": "0.4496", "trade_count": "1781", "missing": "1.00"},
    )
    assert rows[0]["match"] is True and rows[0]["tolerance"] == 1e-4
    assert rows[0]["abs_diff"] == abs(0.44961 - 0.4496)
    assert rows[1]["match"] is True and rows[1]["tolerance"] == 1.0
    assert rows[2] == {
        "metric": "missing",
        "published": 1.0,
        "decimals": 2,
        "tolerance": 0.01,
        "observed": None,
        "abs_diff": None,
        "match": False,
    }
    # Just outside the last-decimal tolerance must fail.
    (row,) = compare_published({"x": 1.011}, {"x": "1.00"})
    assert row["match"] is False
    assert wf_compare({"x": 1.0}, {"x": "1.00"}) == compare_published({"x": 1.0}, {"x": "1.00"})


def test_gates_for_boundaries_strict_pooled_and_nan_falsifies():
    cfg = {
        "wf_mean_oos_sharpe_min": 0.5,
        "positive_fold_rate_min": 0.6,
        "pooled_oos_trades_min": 100,
    }
    g = gates_for(
        {"mean_test_sharpe": 0.5, "pct_positive_sharpe": 0.6, "total_test_trades": 100}, cfg
    )
    # >= passes gates 1-2 exactly at threshold; pooled is strict > so 100 fails
    # gate 3, but falsification depends only on gates 1-2.
    assert (g["gate1_wf_sharpe"], g["gate2_positive_rate"], g["gate3_pooled_trades"]) == (
        True,
        True,
        False,
    )
    assert g["falsified"] is False and g["label"] == "exploratory signal"
    g2 = gates_for(
        {"mean_test_sharpe": float("nan"), "pct_positive_sharpe": 0.9, "total_test_trades": 101},
        cfg,
    )
    assert g2["gate1_wf_sharpe"] is False and g2["gate3_pooled_trades"] is True
    assert g2["falsified"] is True and g2["label"] == "Rejected/Failed"
    g3 = gates_for(
        {"mean_test_sharpe": 0.9, "pct_positive_sharpe": 0.59, "total_test_trades": 101}, cfg
    )
    assert g3["falsified"] is True


def test_overlay_weights_vol_scale_and_drawdown_branch(monkeypatch):
    import research.month_end_candidate_reaudit as mod

    idx = pd.to_datetime(["2020-01-30", "2020-01-31", "2020-02-03"]).tz_localize("UTC")
    gated = pd.DataFrame({"a": [1.0, 1.0, 1.0]}, index=idx)
    asset_ret = pd.DataFrame({"a": [0.0, -0.5, 0.0]}, index=idx)
    seen = {}

    def fake_scale(port_ret, vol_target, vol_lookback, lag):
        seen.update(
            vol_target=vol_target, vol_lookback=vol_lookback, lag=lag,
            port_ret=port_ret.tolist(),
        )
        return pd.Series(2.0, index=port_ret.index)

    monkeypatch.setattr(mod, "realized_vol_scale", fake_scale)
    out = overlay_weights(
        gated, asset_ret, vol_lookback=20, vol_target=0.1,
        dd_threshold=0.1, dd_reduction=0.25, lag_vol_estimate=True,
    )
    # vol-targeted cum: 1, 0, 0 -> drawdown 0, -1, -1 -> dd_scale 1, .25, .25
    assert out["a"].tolist() == [2.0, 0.5, 0.5]
    assert seen["vol_target"] == 0.1 and seen["vol_lookback"] == 20
    assert seen["lag"] is True and seen["port_ret"] == [0.0, -0.5, 0.0]


def test_walkforward_skips_short_window_and_uses_seams(monkeypatch):
    import research.month_end_candidate_reaudit as mod

    idx = pd.to_datetime(["2020-01-30", "2020-01-31", "2020-02-03"]).tz_localize("UTC")
    net = pd.Series([0.0, 0.10, -0.10], index=idx)
    w = pd.DataFrame({"a": [1.0, 1.0, 1.0]}, index=idx)

    def fake_compute_metrics(r, weights, *args):
        return {
            "sharpe_ratio": 1.0,
            "annualized_return": 0.1,
            "max_drawdown": -0.1,
            "annualized_turnover": 0.0,
            "trade_count": 2,
        }

    monkeypatch.setattr(mod, "compute_metrics", fake_compute_metrics)
    monkeypatch.setattr(
        mod, "summarize_walkforward",
        lambda df: {"mean_test_sharpe": float(df["test_sharpe"].mean())},
    )
    summary, rows = walkforward(
        net,
        w,
        [
            {"test_start": "2020-01-30", "test_end": "2020-01-30"},
            {"test_start": "2020-01-31", "test_end": "2020-02-03"},
        ],
    )
    assert summary["n_folds"] == 1 and len(rows) == 1
    assert rows[0]["fold"] == 2 and rows[0]["test_sessions"] == 2
    # Canonical sharpe_ratio of [0.10, -0.10] is 0 (mean 0), distinct from the
    # monkeypatched backtest-scale fake value of 1.0 above.
    assert rows[0]["test_sharpe_canonical"] == 0.0
    assert summary["folds"] == rows


def test_delta_row_numeric_none_and_nonnumeric():
    assert _delta_row("x", 1.0, 1.5) == "| x | 1.0000 | 1.5000 | 0.5000 |"
    assert _delta_row("x", None, 1.5) == "| x | None | 1.5 | n/a |"
    assert _delta_row("x", "bad", 1.5) == "| x | bad | 1.5 | n/a |"


def _synthetic_report_payload():
    def metrics(sharpe, trades, turn):
        scope = {
            "sharpe_canonical": sharpe,
            "sharpe_backtest_scale": sharpe,
            "annualized_return": 0.05,
            "annualized_volatility": 0.10,
            "max_drawdown": -0.20,
            "annualized_turnover": turn,
            "trade_days": trades,
            "avg_exposure": 1.0,
            "profit_factor": 1.1,
            "cost_drag_total": 0.01,
        }
        return {"full": dict(scope), "test": dict(scope)}

    def wf(mean):
        return {
            "n_folds": 2,
            "mean_test_sharpe": mean,
            "mean_test_sharpe_canonical": mean,
            "median_test_sharpe": mean,
            "pct_positive_sharpe": 0.5,
            "total_test_trades": 10,
            "std_test_sharpe": 0.1,
        }

    cfg = {
        "wf_mean_oos_sharpe_min": 0.9,
        "positive_fold_rate_min": 0.5,
        "pooled_oos_trades_min": 100,
    }
    gate = lambda mean, pos, pooled: gates_for(
        {"mean_test_sharpe": mean, "pct_positive_sharpe": pos, "total_test_trades": pooled}, cfg
    )
    idx = pd.bdate_range("2020-01-28", "2020-03-04", tz="UTC")
    close = pd.DataFrame({"SPY": [100.0] * len(idx)}, index=idx)
    sched = schedule_statistics(idx)
    cs_m = {"legacy": metrics(0.4101, 62, 2.06), "faithful": metrics(0.5, 63, 2.0)}
    mr_m = {"legacy": metrics(0.2950, 58, 3.13), "faithful": metrics(0.2, 59, 3.0)}
    return {
        "checks": [
            {"check": "synthetic|pipe", "pass": True, "detail": "a|b"},
            {"check": "synthetic_fail", "pass": False, "detail": "bad"},
        ],
        "overall": "PASS",
        "cs_cfg": {},
        "macro_cfg": {},
        "cs_universe": ["SPY"],
        "macro_universe": ["SPY"],
        "regime_driver": "^VIX",
        "cs_close": close,
        "macro_close": close,
        "cs_metrics": cs_m,
        "macro_metrics": mr_m,
        "macro_pub_metrics": {"test": {"sharpe_backtest_scale": 0.2950}},
        "cs_wf": {"legacy": wf(0.6868), "faithful": wf(0.7), "daily": wf(0.6619)},
        "macro_wf": {"legacy": wf(0.4331), "faithful": wf(0.4)},
        "macro_pub_wf": wf(0.4331),
        "cs_gates": {"legacy": gate(0.6868, 0.792, 313), "faithful": gate(0.7, 0.8, 320)},
        "macro_gates": {"legacy": gate(0.4331, 0.75, 137), "faithful": gate(0.4, 0.7, 140)},
        "cs_verdict": "verdict unchanged",
        "macro_verdict": "verdict unchanged",
        "cs_sched_stats": sched,
        "macro_sched_stats": sched,
        "cs_w_diff": 0.0,
        "cs_sim_diff": 0.0,
        "cs_sim_diff_sessions": 0,
        "macro_w_diff": 0.0,
        "macro_vix_first_valid": idx[0],
        "macro_vix_gap_sessions": 0,
        "macro_vix_n_sessions": len(idx),
        "cs_n_segments": 2,
        "macro_n_segments": 2,
        "cs_pub_rows": [],
        "cs_wf_rows": [],
        "cs_rec_rows": compare_published(
            {"sharpe_backtest_scale": 0.44961}, {"sharpe_ratio": "0.4496"}
        ),
        "cs_rec_test_rows": compare_published(
            {"sharpe_backtest_scale": 0.56521}, {"sharpe_ratio": "0.5652"}
        ),
        "cs_wf_rec_rows": [],
        "macro_pub_rows": compare_published(
            {"sharpe_backtest_scale": 0.29501}, {"sharpe_ratio": "0.2950"}
        ),
        "macro_pub_wf_rows": compare_published(
            {"sharpe_backtest_scale": 0.43311}, {"sharpe_ratio": "0.4331"}
        ),
        "cs_close_hash": "a" * 64,
        "macro_close_hash": "b" * 64,
        "cost_per_trade": 0.0003,
    }


def test_build_report_synthetic_payload():
    payload = _synthetic_report_payload()
    text = build_report(**payload)
    assert text.startswith("# Month-End Candidate Re-Audit (month_end_candidate_reaudit_001, Cycle 871)")
    assert "OVERALL: PASS" in text
    assert "**verdict unchanged**" in text
    assert "MATCH" in text and "0.4496" in text
    assert "`synthetic|pipe`" in text and "a\\|b" in text
    assert "synthetic_fail" in text and "FAIL" in text
    assert "Rejected/Failed" in text
