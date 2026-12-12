"""Regression tests for the regime-filter same-session look-ahead audit.

``research/tsmomentum_regime_lookahead_audit_001.py`` quantifies one specific
measurement defect: the SPY 200-session SMA regime factor for session *t* is
built from session *t*'s own close and then gates the position that earns
session *t*'s close-to-close return.  These tests pin the invariants that make
the audit's evidence trustworthy:

* the "committed" exposure rule is reproduced bit-for-bit from a synthetic
  price panel (cash when the close is below its own trailing mean, including
  the current session),
* the point-in-time variant is exactly a one-session shift of that rule, so the
  only difference between the two audit arms is the regime factor,
* the audit's read-only guard digests a tree deterministically and detects any
  content change,
* the published walk-forward anchor the audit fails closed on is unchanged.
"""

from __future__ import annotations

import hashlib
import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.tsmomentum_regime_lookahead_audit_001 as audit


def _panel(close_values: list[float]) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=len(close_values), freq="B", tz="UTC")
    return pd.DataFrame({"SPY": close_values}, index=index)


def test_committed_exposure_uses_the_current_session_close():
    # Session 3 closes below the trailing 3-session mean of sessions 1..3,
    # so the committed rule must hold cash on session 3 itself.
    panel = _panel([100.0, 101.0, 102.0, 90.0, 105.0])
    exposure = audit.exposure_committed(panel, window=3)
    assert exposure.iloc[3] == 0.0
    # Sessions with insufficient history are cash by construction.
    assert list(exposure.iloc[:2]) == [0.0, 0.0]
    # Session 4 closes above its trailing mean -> full exposure.
    assert exposure.iloc[4] == 1.0


def test_point_in_time_exposure_is_exactly_a_one_session_shift():
    values = [100.0 + 5.0 * np.sin(i / 3.0) for i in range(60)]
    values[40] = 10.0  # a crash session the same-session rule can dodge
    panel = _panel(values)

    committed = audit.exposure_committed(panel, window=5)
    pit = audit.exposure_point_in_time(panel, window=5)

    pd.testing.assert_series_equal(pit, committed.shift(1).fillna(0.0))
    # The crash session is cash under the same-session rule but only becomes
    # cash one session later under the point-in-time rule.
    assert committed.iloc[40] == 0.0
    assert pit.iloc[40] == committed.iloc[39]
    assert pit.iloc[41] == 0.0


def test_point_in_time_exposure_never_uses_the_current_session_close():
    values = [100.0 + 4.0 * np.cos(i / 2.0) for i in range(40)]
    panel = _panel(values)
    baseline = audit.exposure_point_in_time(panel, window=5)

    # Replacing the last close with an extreme value must not change the
    # exposure applied on that session.
    mutated = panel.copy()
    mutated.iloc[-1, 0] = 1.0
    changed = audit.exposure_point_in_time(mutated, window=5)

    assert baseline.iloc[-1] == changed.iloc[-1]


def test_tree_digest_is_deterministic_and_content_sensitive(tmp_path):
    (tmp_path / "a.txt").write_text("alpha")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "b.bin").write_bytes(b"\x00\x01")

    first = audit.tree_digest(tmp_path)
    assert first == audit.tree_digest(tmp_path)

    (tmp_path / "nested" / "b.bin").write_bytes(b"\x00\x02")
    assert audit.tree_digest(tmp_path) != first


def test_published_anchor_constant_is_unchanged():
    assert audit.ANCHOR_WF_SHARPE == pytest.approx(0.947307)


def test_frozen_constants_and_default_windows():
    assert audit.ANCHOR_TOLERANCE == pytest.approx(5e-7)
    assert audit.REPORT_PATH == (
        audit.REPORT_DIR
        / "tsmomentum_regime_lookahead_audit_001.md"
    )
    assert audit.REPORT_DIR == audit.REPO_ROOT / "research" / "reports"
    # Both exposure helpers default to the run_cycle6 SMA window (200).
    assert audit.rc.SPY_SMA_WINDOW == 200
    for fn in (audit.exposure_committed, audit.exposure_point_in_time):
        default = inspect.signature(fn).parameters["window"].default
        assert default == audit.rc.SPY_SMA_WINDOW


def test_committed_window_one_exposes_except_on_nan():
    # window=1 -> sma == spy, so spy < sma is never true; NaN still cash.
    panel = _panel([100.0, 90.0, float("nan"), 110.0])
    exposure = audit.exposure_committed(panel, window=1)
    assert list(exposure) == [1.0, 1.0, 0.0, 1.0]


def test_committed_flat_spy_equals_sma_is_exposed():
    # Equality is not "<": a flat series is fully exposed once the SMA warms
    # up; the warmup rows (NaN SMA) are cash.
    panel = _panel([100.0] * 6)
    exposure = audit.exposure_committed(panel, window=3)
    assert list(exposure) == [0.0, 0.0, 1.0, 1.0, 1.0, 1.0]


def test_committed_nan_spy_poisons_rolling_sma_until_it_leaves_window():
    panel = _panel([100.0, 100.0, 100.0, float("nan"), 100.0, 100.0, 100.0])
    exposure = audit.exposure_committed(panel, window=3)
    # Rows 3..5 have a NaN inside their 3-session window; row 6's window
    # (rows 4..6) is clean again.
    assert list(exposure) == [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]


def test_committed_missing_spy_column_fails_closed():
    panel = pd.DataFrame(
        {"QQQ": [100.0, 100.0]},
        index=pd.date_range("2024-01-01", periods=2, freq="B", tz="UTC"),
    )
    with pytest.raises(KeyError):
        audit.exposure_committed(panel, window=2)


def test_committed_input_unmutated_index_preserved_values_binary():
    panel = _panel([100.0, 99.0, 101.0, 90.0, 120.0])
    before = panel.copy(deep=True)
    exposure = audit.exposure_committed(panel, window=2)
    pd.testing.assert_frame_equal(panel, before)
    assert exposure.index.equals(panel.index)
    assert set(exposure.unique()).issubset({0.0, 1.0})
    # Row 1: 99 < mean(100, 99) -> cash; row 4: 120 > mean(90, 120) -> in.
    assert exposure.iloc[1] == 0.0
    assert exposure.iloc[4] == 1.0


def test_committed_and_pit_empty_frame():
    panel = _panel([])
    assert len(audit.exposure_committed(panel, window=3)) == 0
    assert len(audit.exposure_point_in_time(panel, window=3)) == 0


def test_pit_first_row_always_cash():
    # window=1 committed exposes row 0, but the shifted PIT arm cannot know
    # any exposure before the first close, so row 0 is cash.
    panel = _panel([100.0, 100.0, 100.0])
    pit = audit.exposure_point_in_time(panel, window=1)
    assert list(pit) == [0.0, 1.0, 1.0]


def test_fmt_digit_variants():
    assert audit.fmt(0.0) == "0.000000"
    assert audit.fmt(1.23456789) == "1.234568"
    assert audit.fmt(1.23456789, digits=2) == "1.23"
    assert audit.fmt(-0.5, digits=3) == "-0.500"
    assert audit.fmt(2.5, digits=0) == "2"
    assert audit.fmt(3.5, digits=0) == "4"


def test_tree_digest_empty_dir_and_path_sensitivity(tmp_path):
    empty_digest = hashlib.sha256(b"").hexdigest()
    assert audit.tree_digest(tmp_path) == empty_digest

    (tmp_path / "a.txt").write_text("same-bytes")
    digest_a = audit.tree_digest(tmp_path)
    assert digest_a != empty_digest

    # Identical content under a different relative path digests differently:
    # the path itself is part of the digest input.
    (tmp_path / "a.txt").unlink()
    (tmp_path / "b.txt").write_text("same-bytes")
    assert audit.tree_digest(tmp_path) != digest_a

    # An added empty file also changes the digest (path is hashed).
    (tmp_path / "empty.txt").write_bytes(b"")
    assert audit.tree_digest(tmp_path) != digest_a


def _fake_weights(index):
    return pd.DataFrame({"SPY": 1.0}, index=index)


def test_period_returns_inclusive_mask_and_call_contract(monkeypatch):
    panel = _panel([100.0, 101.0, 102.0, 103.0, 104.0, 105.0])
    captured = {}

    def fake_build_weights(close, lookback, skip, top_fraction):
        captured["build"] = (close, lookback, skip, top_fraction)
        return _fake_weights(close.index[1:])  # drop the first session

    def fake_apply_overlay(daily_ret, weights_a, exposure_factor=None):
        captured["daily_index"] = list(daily_ret.index)
        captured["weights_index"] = list(weights_a.index)
        captured["exposure_index"] = list(exposure_factor.index)
        captured["exposure_values"] = list(exposure_factor)
        net = pd.Series(0.01, index=weights_a.index)
        return weights_a, net, {"sharpe_ratio": 1.0}

    monkeypatch.setattr(audit.rc, "build_weights", fake_build_weights)
    monkeypatch.setattr(audit.rc, "_apply_overlay", fake_apply_overlay)

    exposure = pd.Series(
        [9.0, 1.0, 0.0, 1.0, 0.0, 1.0], index=panel.index
    )
    start = str(panel.index[2].date())
    end = str(panel.index[4].date())
    net_ret, cw = audit._period_returns(panel, start, end, exposure)

    # Frozen run_cycle6 momentum parameters are passed through unchanged.
    _close, lookback, skip, top_fraction = captured["build"]
    assert (lookback, skip, top_fraction) == (
        audit.rc.LOOKBACK,
        audit.rc.SKIP,
        audit.rc.TOP_FRACTION,
    )
    # Exposure is reindexed onto the weights index (first session dropped).
    assert captured["exposure_index"] == list(panel.index[1:])
    assert captured["exposure_values"] == [1.0, 0.0, 1.0, 0.0, 1.0]
    # Inclusive [start, end] mask on the combined-weights index.
    assert list(net_ret.index) == list(panel.index[2:5])
    assert list(cw.index) == list(panel.index[2:5])
    assert list(net_ret) == [0.01, 0.01, 0.01]


def test_walkforward_delegates_with_fixed_exposure(monkeypatch):
    panel = _panel([100.0] * 10)
    exposure = audit.exposure_committed(panel, window=3)
    captured = {}
    sentinel_df = pd.DataFrame({"test_sharpe": [0.5]})

    def fake_evaluate(symbols, start, end, config_fn, **kwargs):
        captured["evaluate_args"] = (symbols, start, end)
        captured["evaluate_kwargs"] = kwargs
        captured["config_fn"] = config_fn
        return sentinel_df

    def fake_summarize(wf):
        captured["summarized"] = wf
        return {"mean_test_sharpe": 0.947307}

    period_calls = []

    def fake_period(close, start, end, exp):
        period_calls.append((close, start, end, exp))
        return pd.Series(dtype=float), pd.DataFrame()

    monkeypatch.setattr(audit.rc, "evaluate_walkforward", fake_evaluate)
    monkeypatch.setattr(audit.rc, "summarize_walkforward", fake_summarize)
    monkeypatch.setattr(audit, "_period_returns", fake_period)

    result = audit.walkforward(panel, exposure)

    assert captured["evaluate_args"] == (
        audit.rc.SYMBOLS,
        audit.rc.START_DATE,
        audit.rc.END_DATE,
    )
    assert captured["evaluate_kwargs"] == {
        "train_years": audit.rc.WF_TRAIN_YEARS,
        "test_months": audit.rc.WF_TEST_MONTHS,
        "step_months": audit.rc.WF_STEP_MONTHS,
        "purge_days": audit.rc.WF_PURGE_DAYS,
        "embargo_days": audit.rc.WF_EMBARGO_DAYS,
    }
    # The config_fn handed to the evaluator always replays the SAME fixed
    # exposure series, regardless of fold symbols/dates.
    captured["config_fn"](["SPY"], "2000-01-01", "2001-01-01")
    assert len(period_calls) == 1
    assert period_calls[0][0] is panel
    assert period_calls[0][3] is exposure
    assert captured["summarized"] is sentinel_df
    assert result == {
        "wf_df": sentinel_df,
        "summary": {"mean_test_sharpe": 0.947307},
    }


def test_test_period_metrics_is_strictly_after_val_end(monkeypatch):
    index = pd.DatetimeIndex(
        ["2017-12-28", "2017-12-29", "2018-01-01", "2018-01-02",
         "2018-01-03"],
        tz="UTC",
    )
    panel = pd.DataFrame({"SPY": [100.0] * 5}, index=index)
    captured = {}

    def fake_build_weights(close, lookback, skip, top_fraction):
        return _fake_weights(close.index)

    def fake_apply_overlay(daily_ret, weights_a, exposure_factor=None):
        captured["daily_index"] = list(daily_ret.index)
        captured["weights_index"] = list(weights_a.index)
        captured["exposure_values"] = list(exposure_factor)
        net = pd.Series(0.02, index=daily_ret.index)
        return weights_a, net, {"trade_count": 3}

    monkeypatch.setattr(audit.rc, "build_weights", fake_build_weights)
    monkeypatch.setattr(audit.rc, "_apply_overlay", fake_apply_overlay)
    exposure = pd.Series([1.0, 0.0, 1.0, 0.0, 1.0], index=index)

    out = audit.test_period_metrics(panel, exposure)

    # VAL_END is 2017-12-31 and the mask is strict ">": only 2018 rows pass.
    assert captured["daily_index"] == list(index[2:])
    assert captured["weights_index"] == list(index[2:])
    assert captured["exposure_values"] == [1.0, 0.0, 1.0]
    assert list(out["net_ret"].index) == list(index[2:])
    assert out["metrics"] == {"trade_count": 3}


def _write_synthetic_state(root: Path, history, sharpe=1.25, nav=2.5):
    state_dir = root / "data" / "processed"
    state_dir.mkdir(parents=True)
    rows = "\n".join(
        f'  - date: "{d}"\n    regime_exposure: {e}'
        for d, e in history
    )
    (state_dir / "paper_trading_state.yaml").write_text(
        "run_history:\n"
        f"{rows}\n"
        'last_run_date: "2024-01-05"\n'
        f"rolling_sharpe_63d: {sharpe}\n"
        f"current_nav: {nav}\n"
    )


def test_live_record_off_days_synthetic(monkeypatch, tmp_path):
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    # Close-to-close base returns: [0, +0.10, -0.10, (108.9/99-1)=+0.10, 0]
    panel = _panel([100.0, 110.0, 99.0, 108.9, 108.9])
    dates = [d.strftime("%Y-%m-%d") for d in panel.index]
    history = [
        (dates[0], 1.0),   # on,  base 0.0
        (dates[1], 0.0),   # off, base +0.10
        (dates[2], 0.0),   # off, base -0.10
        (dates[3], 1.0),   # on,  base +0.10
        (dates[4], 1.0),   # on,  base 0.0
        ("2024-01-08", 0.0),  # off but outside the panel -> dropped
    ]
    _write_synthetic_state(tmp_path, history)

    def fake_build_weights(close, lookback, skip, top_fraction):
        return _fake_weights(close.index)

    monkeypatch.setattr(audit.rc, "build_weights", fake_build_weights)
    out = audit.live_record_off_days(panel)

    assert out["n_record_sessions"] == 6
    assert out["n_off_days"] == 2
    assert out["n_on_days"] == 3
    assert out["off_mean"] == pytest.approx(0.0)
    assert out["off_median"] == pytest.approx(0.0)
    assert out["off_sum"] == pytest.approx(0.0)
    assert out["on_mean"] == pytest.approx(0.10 / 3.0)
    assert out["off_worst"] == pytest.approx(-0.10)
    assert out["off_best"] == pytest.approx(0.10)
    assert out["n_off_negative"] == 1
    assert out["last_run_date"] == "2024-01-05"
    assert out["record_sharpe"] == pytest.approx(1.25)
    assert out["record_nav"] == pytest.approx(2.5)


def test_live_record_off_days_all_on_empty_off_guards(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    panel = _panel([100.0, 110.0, 99.0])
    dates = [d.strftime("%Y-%m-%d") for d in panel.index]
    _write_synthetic_state(tmp_path, [(d, 1.0) for d in dates])

    def fake_build_weights(close, lookback, skip, top_fraction):
        return _fake_weights(close.index)

    monkeypatch.setattr(audit.rc, "build_weights", fake_build_weights)
    out = audit.live_record_off_days(panel)

    assert out["n_off_days"] == 0
    assert out["off_mean"] == 0.0
    assert out["off_median"] == 0.0
    assert out["off_sum"] == 0.0
    assert out["off_worst"] == 0.0
    assert out["off_best"] == 0.0
    assert out["n_off_negative"] == 0
    assert out["on_mean"] == pytest.approx(0.0)


def _fake_metrics_row():
    return {
        "sharpe_ratio": 0.5,
        "annualized_return": 0.1,
        "max_drawdown": -0.2,
        "trade_count": 42,
        "avg_daily_turnover": 0.01,
    }


def _fake_record():
    return {
        "n_record_sessions": 10,
        "n_off_days": 3,
        "n_on_days": 7,
        "off_mean": 0.001,
        "off_median": 0.0,
        "off_sum": 0.003,
        "on_mean": 0.002,
        "off_worst": -0.05,
        "off_best": 0.04,
        "n_off_negative": 1,
    }


def _stub_main_inputs(monkeypatch, tmp_path, digests, anchor):
    panel = _panel([100.0] * 8)
    monkeypatch.setattr(audit.rc, "_load_close", lambda symbols: panel)
    digest_iter = iter(digests)
    monkeypatch.setattr(
        audit, "tree_digest", lambda root: next(digest_iter)
    )
    monkeypatch.setattr(audit, "REPORT_PATH", tmp_path / "report.md")
    monkeypatch.setattr(audit, "REPORT_DIR", tmp_path)
    # main() prints REPORT_PATH.relative_to(REPO_ROOT); keep both in tmp.
    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    calls = {"n": 0}

    def fake_walkforward(close, exposure):
        calls["n"] += 1
        mean = anchor if calls["n"] == 1 else 0.5
        return {
            "wf_df": pd.DataFrame({"test_sharpe": [1.0, 2.0]}),
            "summary": {"mean_test_sharpe": mean},
        }

    monkeypatch.setattr(audit, "walkforward", fake_walkforward)
    # main() computes both arms + the live record before the digest check,
    # so stub them here too (the return-2/3 paths never reach the report).
    monkeypatch.setattr(
        audit,
        "test_period_metrics",
        lambda close, exposure: {
            "net_ret": pd.Series(dtype=float),
            "metrics": _fake_metrics_row(),
        },
    )
    monkeypatch.setattr(
        audit, "live_record_off_days", lambda close: _fake_record()
    )
    return panel


def test_main_anchor_mismatch_returns_2_without_report(
    monkeypatch, tmp_path
):
    _stub_main_inputs(
        monkeypatch, tmp_path, ["x", "x"], anchor=0.0
    )
    assert audit.main() == 2
    assert not (tmp_path / "report.md").exists()


def test_main_mutated_tree_returns_3_without_report(monkeypatch, tmp_path):
    # data/config digests: before=(aa, aa), after=(aa, bb) -> not read-only.
    _stub_main_inputs(
        monkeypatch,
        tmp_path,
        ["aa", "aa", "aa", "bb"],
        anchor=audit.ANCHOR_WF_SHARPE,
    )
    assert audit.main() == 3
    assert not (tmp_path / "report.md").exists()


def test_main_success_writes_report_to_tmp(monkeypatch, tmp_path):
    _stub_main_inputs(
        monkeypatch,
        tmp_path,
        ["same", "same", "same", "same"],
        anchor=audit.ANCHOR_WF_SHARPE,
    )
    monkeypatch.setattr(
        audit,
        "test_period_metrics",
        lambda close, exposure: {
            "net_ret": pd.Series(dtype=float),
            "metrics": _fake_metrics_row(),
        },
    )
    monkeypatch.setattr(
        audit, "live_record_off_days", lambda close: _fake_record()
    )

    assert audit.main() == 0
    report = (tmp_path / "report.md").read_text()
    assert "tsmomentum_regime_lookahead_audit_001" in report
    assert "0.947307" in report  # committed anchor
    assert "0.500000" in report  # lagged walk-forward mean
    assert "True" in report  # read-only verification rows
    assert "| Committed (same-session) | 0.500000 |" in report
