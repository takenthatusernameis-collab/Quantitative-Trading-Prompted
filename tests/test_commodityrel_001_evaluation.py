"""Regression guards for the corrected Cycle 952 commodityrel_001 evaluation.

The committed evaluator previously (a) divided ``get_cost_params()`` decimal
return-unit costs by 10000 a second time, understating the 3.0 bp/unit cost
drag by 10000x, and (b) crashed in the capture helper by calling ``float()``
on a per-asset DataFrame and compared a self-canceling held-minus-benchmark
difference to a return-unit hurdle.  These guards pin the corrected behavior:

* costs are 3.0 bp/unit and the annual cost drag is on the order of 0.087%/yr
  (the old record reported 0.000009%);
* the capture fraction is the held-minus-benchmark 252-session return divided
  by the annualized relative-spread volatility, is finite, and uses more than
  zero observations;
* gate 5 compares the dimensionless capture to the dimensionless cost hurdle
  (cost drag / relative-spread volatility), so it is not an apples-to-oranges
  comparison;
* the verdict remains Rejected/Failed, now on the three substantive gates
  (wf mean Sharpe, benchmark-relative CI including zero, fold/trade gate);
* the committed report/experiment records are reproduced byte-identically by
  a fresh in-memory evaluation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.commodityrel_001_evaluation import (
    _fmt,
    _ret_252,
    annual,
    backtest,
    benchmark_relative,
    cost_hurdle_and_capture,
    evaluate_all,
    load_close,
    metrics,
    month_end_sessions,
    relative_weights,
    render_experiment,
    render_report,
    run_walkforward,
    sha256_file,
    volatility,
)

OUT_REPORT = REPO_ROOT / "research" / "reports" / "commodityrel_001_evaluation.md"
OUT_EXP = REPO_ROOT / "research" / "experiments" / "commodityrel_001_evaluation.md"


def _synthetic_panel(seed: int = 7, rows: int = 1400) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2012-01-02", periods=rows, tz="UTC")
    half = rows // 2
    dbc_drift = np.concatenate([np.full(half, 0.0012), np.full(rows - half, -0.0012)])
    gld_drift = np.concatenate([np.full(half, -0.0012), np.full(rows - half, 0.0012)])
    dbc = 100.0 * np.exp(np.cumsum(rng.normal(dbc_drift, 0.004, rows)))
    gld = 100.0 * np.exp(np.cumsum(rng.normal(gld_drift, 0.004, rows)))
    return pd.DataFrame({"GLD": gld, "DBC": dbc}, index=index)


@pytest.fixture(scope="module")
def synthetic_close() -> pd.DataFrame:
    return _synthetic_panel()


@pytest.fixture(scope="module")
def payload() -> dict:
    return evaluate_all()


def test_cost_hurdle_and_capture_are_finite_and_dimensionally_consistent(
    synthetic_close: pd.DataFrame,
) -> None:
    cap = cost_hurdle_and_capture(synthetic_close, 0.0003)

    assert cap["capture_observations"] > 0
    assert np.isfinite(cap["capture_fraction_median"])
    assert np.isfinite(cap["cost_drag_annual"]) and cap["cost_drag_annual"] > 0.0
    assert np.isfinite(cap["relative_spread_vol_annual"])
    assert cap["relative_spread_vol_annual"] > 0.0

    assert cap["cost_hurdle_fraction"] == pytest.approx(
        cap["cost_drag_annual"] / cap["relative_spread_vol_annual"], rel=1e-12
    )
    assert cap["capture_fraction_median"] > 0.0

    assert cap["cost_drag_annual"] > 1e-4
    assert cap["capture_fraction_median"] != 0.0


def test_cost_hurdle_scales_linearly_with_the_cost_model(
    synthetic_close: pd.DataFrame,
) -> None:
    base = cost_hurdle_and_capture(synthetic_close, 0.0003)
    doubled = cost_hurdle_and_capture(synthetic_close, 0.0006)

    assert doubled["cost_drag_annual"] == pytest.approx(2.0 * base["cost_drag_annual"])
    assert doubled["cost_hurdle_fraction"] == pytest.approx(
        2.0 * base["cost_hurdle_fraction"]
    )
    assert doubled["capture_fraction_median"] == pytest.approx(
        base["capture_fraction_median"]
    )
    assert doubled["total_turnover"] == pytest.approx(base["total_turnover"])


def test_evaluate_all_runs_end_to_end_and_keeps_the_rejection(payload: dict) -> None:
    assert payload["label"] == "Rejected/Failed"
    assert payload["fired"] == [
        "wf_mean_oos_sharpe",
        "benchmark_relative_excess_ci",
        "fold_or_trade_gate",
    ]
    assert "gross_capture_below_cost_hurdle" not in payload["fired"]

    cap = payload["capture"]
    assert cap["capture_observations"] > 0
    assert np.isfinite(cap["capture_fraction_median"])
    assert 0.0008 < cap["cost_drag_annual"] < 0.00095
    assert cap["cost_hurdle_fraction"] == pytest.approx(
        cap["cost_drag_annual"] / cap["relative_spread_vol_annual"], rel=1e-12
    )

    assert payload["wf"]["wf_mean_oos_sharpe"] < 0.9
    assert payload["benchmark_relative"]["ci_excludes_zero"] is False
    assert payload["wf"]["pooled_oos_trades"] <= 100


def test_committed_records_are_reproduced_byte_identically(payload: dict) -> None:
    assert render_report(payload).encode() == OUT_REPORT.read_bytes()
    assert render_experiment(payload).encode() == OUT_EXP.read_bytes()


def test_zero_dispersion_panel_is_fail_closed() -> None:
    # Constant prices give zero relative-spread volatility: no capture can be
    # measured and the cost hurdle is undefined rather than a bogus finite number.
    idx = pd.bdate_range("2012-01-02", periods=400, tz="UTC")
    flat = pd.DataFrame({"A": 100.0, "B": 100.0}, index=idx)
    cap = cost_hurdle_and_capture(flat, 0.0003)
    assert cap["capture_observations"] == 0
    assert np.isnan(cap["capture_fraction_median"])
    assert np.isnan(cap["cost_hurdle_fraction"])
    assert cap["cost_drag_annual"] == 0.0
    assert cap["relative_spread_vol_annual"] == 0.0
    assert cap["total_turnover"] == 0.0


def test_short_panel_yields_zero_observations() -> None:
    # A panel shorter than the 252-session spread window cannot produce a
    # capture observation; it must return zero observations rather than a bogus
    # finite capture or hurdle value.
    idx = pd.bdate_range("2012-01-02", periods=50, tz="UTC")
    short = pd.DataFrame(
        {"A": [100.0 + i * 0.01 for i in range(50)], "B": [100.0 + i * 0.02 for i in range(50)]},
        index=idx,
    )
    cap = cost_hurdle_and_capture(short, 0.0003)
    assert cap["capture_observations"] == 0
    assert np.isnan(cap["capture_fraction_median"])
    assert np.isnan(cap["cost_hurdle_fraction"])

def test_month_end_sessions_groups_by_year_month():
    idx = pd.to_datetime(["2020-01-15", "2020-01-31", "2020-02-14", "2020-02-29"])
    out = month_end_sessions(idx)
    assert len(out) == 2
    assert out[0].day == 31 and out[1].day == 29


def test_annual_empty_and_single():
    assert annual(pd.Series([], dtype=float)) == 0.0
    s = pd.Series([0.01, 0.02, -0.005])
    assert np.isfinite(annual(s))


def test_volatility_empty_and_single():
    assert volatility(pd.Series([], dtype=float)) == 0.0
    assert volatility(pd.Series([0.01])) == 0.0
    assert volatility(pd.Series([0.01, 0.02, -0.005])) > 0.0


def test_ret_252_nan_base_and_positive():
    prior = pd.Series([1.0], index=pd.to_datetime(["2020-01-02"]))
    level = pd.Series([1.1], index=pd.to_datetime(["2020-01-02"]))
    t = pd.Timestamp("2020-01-02")
    assert _ret_252(level, prior, t) == pytest.approx(0.1)
    prior2 = pd.Series([0.0], index=pd.to_datetime(["2020-01-02"]))
    assert np.isnan(_ret_252(level, prior2, t))
    prior3 = pd.Series([np.nan], index=pd.to_datetime(["2020-01-02"]))
    assert np.isnan(_ret_252(level, prior3, t))


def test_relative_weights_shape_and_values():
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2010-01-04", periods=300)
    close = pd.DataFrame({"A": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))),
                          "B": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))}, index=idx)
    w = relative_weights(close)
    assert w.shape == close.shape
    assert set(w.columns) == set(close.columns)
    vals = set(w.stack().dropna().unique())
    assert vals.issubset({0.0, 1.0})


def test_sha256_file_empty_and_known(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    assert sha256_file(p) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    p2 = tmp_path / "abc.txt"
    p2.write_bytes(b"abc")
    assert sha256_file(p2) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_load_close_missing_raises(tmp_path, monkeypatch):
    import research.commodityrel_001_evaluation as m
    monkeypatch.setattr(m, "RAW_DIR", tmp_path)
    with pytest.raises(m.EvaluationError):
        load_close("NOPE")


def test_backtest_basic_keys_and_relations(synthetic_close: pd.DataFrame) -> None:
    weights = relative_weights(synthetic_close)
    bt = backtest(synthetic_close, weights, 0.0003)
    assert set(bt.keys()) == {"gross", "net", "turnover", "costs", "bench_net", "excess"}
    assert len(bt["net"]) == len(synthetic_close)
    assert bt["costs"].equals(bt["turnover"] * 0.0003)
    assert (bt["excess"] == (bt["net"] - bt["bench_net"])).all()
    assert (bt["net"] == (bt["gross"] - bt["costs"])).all()


def test_backtest_zero_cost_matches_gross(synthetic_close: pd.DataFrame) -> None:
    weights = relative_weights(synthetic_close)
    bt = backtest(synthetic_close, weights, 0.0)
    assert (bt["net"] == bt["gross"]).all()
    assert (bt["costs"] == 0.0).all()


def test_metrics_empty_and_nonempty(synthetic_close: pd.DataFrame) -> None:
    empty = metrics(pd.Series(dtype=float), relative_weights(synthetic_close), 0.02)
    assert empty == {}
    w = relative_weights(synthetic_close)
    rets = synthetic_close.pct_change().fillna(0.0).iloc[:, 0]
    m = metrics(rets, w, 0.02)
    assert isinstance(m, dict)
    assert m != {}


def test_fmt_precision_and_nan() -> None:
    assert _fmt(1.23456789, 4) == "1.2346"
    assert _fmt(float("nan")) == "nan"
    with pytest.raises(TypeError):
        _fmt(None)


def test_run_walkforward_returns_structure(synthetic_close: pd.DataFrame) -> None:
    commission, slippage = 0.0001, 0.0002
    rf = 0.02
    out = run_walkforward(synthetic_close, commission + slippage, rf)
    assert isinstance(out, dict)
    assert "folds" in out and "n_folds" in out
    assert "wf_mean_oos_sharpe" in out
    assert out["n_folds"] == len(out["folds"])
    assert isinstance(out["pooled_oos_trades"], int)


def test_benchmark_relative_returns_structure(synthetic_close: pd.DataFrame) -> None:
    commission, slippage = 0.0001, 0.0002
    rf = 0.02
    out = benchmark_relative(synthetic_close, commission + slippage, rf)
    assert isinstance(out, dict)
    assert "ci_excludes_zero" in out
    assert isinstance(out["ci_excludes_zero"], bool)
    assert "net_sharpe" in out and "benchmark_sharpe" in out
    assert np.isfinite(out["net_sharpe"])
