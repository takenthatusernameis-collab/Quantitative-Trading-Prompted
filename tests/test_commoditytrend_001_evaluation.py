"""Regression guard for research/commoditytrend_001_evaluation.py.

That script is the Cycle-950 frozen ``commoditytrend_001`` evaluation cited
by ``research/reports/commoditytrend_001_evaluation.md``. It had no test
coverage at all, so a regression in its signal, month-end weight formation,
turnover/cost accounting, or fail-closed guards could silently change the
published verdict. These tests pin, on synthetic inputs only:

- cycle/symbol constants and the frozen 252/21 signal defaults;
- ``compute_signal`` closed form (``Close[t-skip]/Close[t-lookback]-1``);
- ``build_weights_month_end`` month-end formation, next-session effect,
  long-only equal weight across held assets, and cash when none held;
- ``compute_turnover`` two-sided turnover and ``backtest`` cost identity
  (net = gross - turnover * 3bp/unit on flat prices);
- ``benchmark_weights`` 1/N contract, ``sha256_file``/``fail``, and
  ``render_report`` strings against a synthetic tmp config.

``load_prices`` (reads ``data/raw``), ``evaluate_all`` and ``main``
(write committed reports) are deliberately not invoked.
"""

from __future__ import annotations

import hashlib
import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import commoditytrend_001_evaluation as ev


def _close(up: bool = True, n: int = 90) -> pd.DataFrame:
    idx = pd.bdate_range("2021-01-01", periods=n, tz="UTC")
    if up:
        return pd.DataFrame(
            {"UP": np.linspace(100.0, 190.0, n), "DOWN": np.linspace(200.0, 110.0, n)},
            index=idx,
        )
    return pd.DataFrame(
        {"A": np.linspace(200.0, 10.0, n), "B": np.linspace(200.0, 20.0, n)},
        index=idx,
    )


def test_pinned_cycle_symbols_and_paths() -> None:
    assert ev.CYCLE == "950"
    assert ev.SYMBOLS == ["DBC", "BNO", "UNG", "GLD"]
    assert ev.CONFIG_PATH.name == "commoditytrend_001.yaml"
    assert ev.OUT_REPORT.name == "commoditytrend_001_evaluation.md"


def test_frozen_signal_and_cost_defaults() -> None:
    sig_params = inspect.signature(ev.compute_signal).parameters
    assert sig_params["lookback"].default == 252
    assert sig_params["skip"].default == 21
    bt_params = inspect.signature(ev.backtest).parameters
    assert bt_params["commission_bps"].default == 1.0
    assert bt_params["slippage_bps"].default == 2.0
    assert bt_params["rf_annual"].default == 0.02


def test_fail_is_fail_closed() -> None:
    with pytest.raises(ev.EvaluationError, match="synthetic failure"):
        ev.fail("synthetic failure")


def test_sha256_file_roundtrip(tmp_path: Path) -> None:
    payload = b"synthetic-config\n"
    path = tmp_path / "commoditytrend_001.yaml"
    path.write_bytes(payload)
    assert ev.sha256_file(path) == hashlib.sha256(payload).hexdigest()


def test_compute_signal_closed_form() -> None:
    close = _close()
    signal = ev.compute_signal(close, lookback=10, skip=2)
    # t=10: Close[8]/Close[0]-1 per column.
    expected_up = close["UP"].iloc[8] / close["UP"].iloc[0] - 1.0
    expected_down = close["DOWN"].iloc[8] / close["DOWN"].iloc[0] - 1.0
    assert signal["UP"].iloc[10] == pytest.approx(expected_up, rel=1e-12)
    assert signal["DOWN"].iloc[10] == pytest.approx(expected_down, rel=1e-12)
    # Rows before the lookback are undefined (NaN), never silently zero.
    assert np.isnan(signal.iloc[9]).all()


def test_build_weights_month_end_effective_next_session() -> None:
    close = _close()
    signal = ev.compute_signal(close, lookback=10, skip=2)
    weights = ev.build_weights_month_end(close, signal)
    month_ends = sorted({group.index[-1] for _, group in close.groupby([close.index.year, close.index.month])})
    checked = 0
    for t in month_ends:
        pos = close.index.get_loc(t)
        if pos + 1 >= len(close.index):
            continue
        # UP signal > 0, DOWN <= 0 at every month end on this fixture.
        assert signal.loc[t, "UP"] > 0
        assert signal.loc[t, "DOWN"] <= 0
        assert weights.iloc[pos + 1].tolist() == [1.0, 0.0]
        checked += 1
    assert checked >= 3
    assert set(weights.sum(axis=1).round(10).tolist()) <= {0.0, 1.0}


def test_build_weights_all_down_is_cash() -> None:
    close = _close(up=False)
    weights = ev.build_weights_month_end(close, ev.compute_signal(close, lookback=10, skip=2))
    assert float(weights.sum(axis=1).max()) == 0.0
    assert float(weights.to_numpy().sum()) == 0.0


def test_build_weights_both_up_equal_weight() -> None:
    idx = pd.bdate_range("2021-01-01", periods=90, tz="UTC")
    close = pd.DataFrame(
        {"A": np.linspace(100.0, 190.0, 90), "B": np.linspace(50.0, 140.0, 90)}, index=idx
    )
    weights = ev.build_weights_month_end(close, ev.compute_signal(close, lookback=10, skip=2))
    held_rows = weights[weights.sum(axis=1) > 0]
    assert len(held_rows) > 0
    assert np.allclose(held_rows.to_numpy(), 0.5)


def test_compute_turnover_two_sided() -> None:
    idx = pd.bdate_range("2021-01-01", periods=3, tz="UTC")
    weights = pd.DataFrame([[0.0, 0.0], [1.0, 0.0], [0.5, 0.5]], columns=["A", "B"], index=idx)
    turnover = ev.compute_turnover(weights)
    assert turnover.iloc[1] == pytest.approx(0.5, rel=1e-12)
    assert turnover.iloc[2] == pytest.approx(0.5, rel=1e-12)


def test_backtest_cost_identity_on_flat_prices() -> None:
    idx = pd.bdate_range("2021-01-01", periods=5, tz="UTC")
    close = pd.DataFrame({"A": [100.0] * 5, "B": [100.0] * 5}, index=idx)
    weights = pd.DataFrame(
        [[0.0, 0.0], [1.0, 0.0], [1.0, 0.0], [1.0, 0.0], [1.0, 0.0]],
        columns=["A", "B"],
        index=idx,
    )
    bt = ev.backtest(close, weights)
    # Flat prices -> gross 0; single 0->1 change costs 0.5 * 3bp = 0.00015.
    assert bt["gross_returns"].abs().max() == 0.0
    assert bt["cost"].iloc[1] == pytest.approx(0.00015, rel=1e-12)
    assert bt["returns"].iloc[1] == pytest.approx(-0.00015, rel=1e-12)
    assert float(bt["cost"].iloc[2:].sum()) == 0.0


def test_benchmark_weights_equal_weight() -> None:
    close = _close()
    bench = ev.benchmark_weights(close)
    assert bench.shape == close.shape
    assert np.allclose(bench.to_numpy(), 0.5)
    assert np.allclose(bench.sum(axis=1).to_numpy(), 1.0)


def test_render_report_against_synthetic_config(monkeypatch, tmp_path: Path) -> None:
    config = tmp_path / "commoditytrend_001.yaml"
    config.write_text("candidate_id: synthetic\n")
    monkeypatch.setattr(ev, "CONFIG_PATH", config)
    payload = {
        "label": "Rejected/Failed",
        "falsified": True,
        "fired": ["wf_mean_oos_sharpe"],
        "wf": {
            "wf_mean_oos_sharpe": 0.1,
            "wf_median_oos_sharpe": 0.2,
            "positive_fold_rate": 0.5,
            "pooled_oos_trades": 120,
        },
        "benchmark_relative": {"mean_excess_annual": -0.01, "ci_low": -0.02, "ci_high": 0.01},
        "capture": {"median": 0.01, "mean": 0.02, "observations": 3},
        "expense_band": [0.0040, 0.0085],
        "conditions": [{"id": "wf_mean_oos_sharpe", "fired": True}],
    }
    report = ev.render_report(payload)
    assert "# Commoditytrend_001 evaluation (Cycle 950)" in report
    assert "**Label:** Rejected/Failed" in report
    assert "wf_mean_oos_sharpe" in report
    assert hashlib.sha256(config.read_bytes()).hexdigest() in report
    assert ev.render_experiment(payload) == report
