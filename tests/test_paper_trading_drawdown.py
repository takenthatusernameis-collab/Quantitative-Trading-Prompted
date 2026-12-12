"""Regression test for running-maximum drawdown tracking in paper trading.

The paper-trading engine must report the *running-maximum* drawdown: the
deepest trough observed relative to the highest NAV *seen up to that point*.
A prior implementation reset the running max to the current NAV each day,
which silently understated drawdown whenever the portfolio recovered and then
fell again (the running max is the all-time peak, not the recent peak).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.evaluation import utils as eval_utils
from src.evaluation.utils import (
    annualize_return,
    compute_running_drawdown,
    fetch_close_prices,
    load_settings,
    max_drawdown,
    run_backtest_for_config,
    split_by_periods,
)


def test_running_max_drawdown_is_anchored_to_all_time_peak() -> None:
    # NAV path: 100 -> 110 (new peak) -> 100 (dd -9.1%) -> 105 -> 95
    # The all-time peak is 110, so the 95 trough is a -13.6% drawdown from
    # the running max, NOT a -9.5% drawdown from the recent 105 peak.
    peak = 100.0
    prev_max_dd = 0.0

    peak, prev_max_dd = compute_running_drawdown(peak, 110.0, prev_max_dd)
    assert peak == 110.0 and prev_max_dd == 0.0

    peak, prev_max_dd = compute_running_drawdown(peak, 100.0, prev_max_dd)
    assert peak == 110.0
    assert abs(prev_max_dd - (100.0 / 110.0 - 1.0)) < 1e-12  # -0.090909...

    peak, prev_max_dd = compute_running_drawdown(peak, 105.0, prev_max_dd)
    assert peak == 110.0 and abs(prev_max_dd - (100.0 / 110.0 - 1.0)) < 1e-12

    # Recovery to 95 must measure against the 110 all-time peak.
    peak, prev_max_dd = compute_running_drawdown(peak, 95.0, prev_max_dd)
    assert peak == 110.0
    assert abs(prev_max_dd - (95.0 / 110.0 - 1.0)) < 1e-12  # -0.136363...


def test_running_max_drawdown_is_monotonic_in_depth() -> None:
    # A deeper later trough must widen (not reset) the tracked drawdown.
    peak, prev_max_dd = 100.0, 0.0
    peak, prev_max_dd = compute_running_drawdown(peak, 90.0, prev_max_dd)
    peak, prev_max_dd = compute_running_drawdown(peak, 95.0, prev_max_dd)
    peak, prev_max_dd = compute_running_drawdown(peak, 80.0, prev_max_dd)
    assert abs(prev_max_dd - (80.0 / 100.0 - 1.0)) < 1e-12  # -0.20


def test_running_max_drawdown_is_monotonic_and_never_resets() -> None:
    # The running max drawdown is the *minimum* drawdown over all history,
    # so it is monotonic and never resets at a new all-time high. The
    # *current* drawdown at a new high is 0, but the running max keeps the
    # deepest trough ever seen.
    peak, prev_max_dd = 100.0, -0.10
    peak, running_max_dd = compute_running_drawdown(peak, 120.0, prev_max_dd)
    assert peak == 120.0
    assert running_max_dd == -0.10  # running max unchanged (monotonic)


def test_running_drawdown_nonpositive_peak_anchors_to_current_nav() -> None:
    # A zero/negative prior peak (uninitialised state) anchors to the current
    # NAV and reports no drawdown, discarding any stale prev_max_drawdown.
    assert compute_running_drawdown(0.0, 100.0, -0.5) == (100.0, 0.0)
    assert compute_running_drawdown(-5.0, 100.0, -0.5) == (100.0, 0.0)
    assert compute_running_drawdown(0.0, 0.0, 0.0) == (0.0, 0.0)


def test_running_drawdown_at_peak_and_total_loss_boundaries() -> None:
    # Sitting exactly at the peak has current drawdown 0, so the prior
    # running maximum is preserved (min(prev, 0)).
    assert compute_running_drawdown(100.0, 100.0, -0.10) == (100.0, -0.10)
    assert compute_running_drawdown(100.0, 100.0, 0.0) == (100.0, 0.0)
    # Falling to zero from a peak is a -100% drawdown.
    assert compute_running_drawdown(100.0, 0.0, 0.0) == (100.0, -1.0)


def test_annualize_return_closed_form_and_empty_guard() -> None:
    assert annualize_return(pd.Series([], dtype=float)) == 0.0
    # Geometric annualisation: (1.1 * 1.1) ** (2/2) - 1 == 0.21.
    assert annualize_return(pd.Series([0.1, 0.1]), periods=2) == pytest.approx(0.21)
    assert annualize_return(pd.Series([-0.5]), periods=1) == pytest.approx(-0.5)
    assert annualize_return(pd.Series([0.0, 0.0])) == 0.0


def test_max_drawdown_empty_and_monotonic_gains() -> None:
    assert max_drawdown(pd.Series([], dtype=float)) == 0.0
    assert max_drawdown(pd.Series([0.1, 0.1])) == 0.0
    # cumprod starts at the first return (no initial 1.0), so a single
    # losing period is its own running maximum and drawdown is 0.
    assert max_drawdown(pd.Series([-0.5])) == 0.0


def test_max_drawdown_closed_form_against_running_peak() -> None:
    # cum: 1.1 -> 0.88 -> 0.924; deepest point is 0.88/1.1 - 1 == -0.20.
    assert max_drawdown(pd.Series([0.1, -0.2, 0.05])) == pytest.approx(-0.20)
    # cum: 1.1 -> 0.99 -> 0.99 -> 0.693; deepest is 0.693/1.1 - 1 == -0.37.
    assert max_drawdown(pd.Series([0.1, -0.1, 0.0, -0.3])) == pytest.approx(-0.37)


def test_split_by_periods_default_boundaries_are_inclusive() -> None:
    idx = pd.to_datetime(
        ["2009-12-31", "2010-01-01", "2017-12-31", "2018-01-01"], utc=True
    )
    returns = pd.Series([0.01, 0.02, 0.03, 0.04], index=idx)
    weights = pd.DataFrame({"A": [1, 2, 3, 4]}, index=idx)

    out = split_by_periods(returns, weights)

    assert list(out["train"]["returns"]) == [0.01]
    assert list(out["validation"]["returns"]) == [0.02, 0.03]
    assert list(out["test"]["returns"]) == [0.04]
    assert list(out["validation"]["weights"]["A"]) == [2, 3]


def test_split_by_periods_custom_ends_can_leave_empty_period() -> None:
    idx = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"], utc=True)
    returns = pd.Series([0.01, 0.02, 0.03], index=idx)
    weights = pd.DataFrame({"A": [1, 1, 1]}, index=idx)

    out = split_by_periods(returns, weights, train_end="2020-01-02", val_end="2020-01-02")

    assert len(out["train"]["returns"]) == 2
    assert len(out["validation"]["returns"]) == 0
    assert list(out["test"]["returns"]) == [0.03]


def test_fetch_close_prices_selects_close_ffills_and_drops_leading_nan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict = {}

    def fake_fetch(symbols, start, end, force=False):
        calls["args"] = (symbols, start, end, force)
        columns = pd.MultiIndex.from_tuples(
            [("Close", "AAA"), ("Close", "BBB"), ("Open", "AAA")]
        )
        idx = pd.to_datetime(
            ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"], utc=True
        )
        nan = float("nan")
        return pd.DataFrame(
            [[nan, nan, 1.0], [100.0, 50.0, 99.0], [110.0, nan, 100.0], [nan, nan, 100.0]],
            index=idx,
            columns=columns,
        )

    monkeypatch.setattr(eval_utils, "fetch_universe", fake_fetch)

    close = fetch_close_prices(["AAA", "BBB"], "2020-01-01", "2020-01-04")

    assert calls["args"] == (["AAA", "BBB"], "2020-01-01", "2020-01-04", False)
    assert list(close.columns) == ["AAA", "BBB"]
    # Leading all-NaN row dropped; interior/trailing NaNs forward-filled.
    assert list(close["AAA"]) == [100.0, 110.0, 110.0]
    assert list(close["BBB"]) == [50.0, 50.0, 50.0]


def test_fetch_close_prices_empty_fetch_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        eval_utils, "fetch_universe", lambda *a, **k: pd.DataFrame()
    )
    with pytest.raises(RuntimeError, match="No data fetched"):
        fetch_close_prices(["AAA"], "2020-01-01", "2020-01-02")


def test_period_metrics_delegates_with_cost_and_rf_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.evaluation.utils import period_metrics

    calls: dict = {}

    def fake_metrics(returns, weights, commission_bps, slippage_bps, rf_annual):
        calls["args"] = (commission_bps, slippage_bps, rf_annual)
        calls["returns"] = returns
        calls["weights"] = weights
        return {"sharpe": 1.23}

    monkeypatch.setattr(eval_utils, "compute_metrics", fake_metrics)
    monkeypatch.setattr(eval_utils, "get_cost_params", lambda: (0.001, 0.002))
    monkeypatch.setattr(eval_utils, "get_risk_free_rate", lambda: 0.02)

    returns = pd.Series([0.01, -0.02])
    weights = pd.DataFrame({"A": [1.0, 0.5]})
    assert period_metrics(returns, weights) == {"sharpe": 1.23}
    assert calls["args"] == (0.001, 0.002, 0.02)
    assert calls["returns"] is returns and calls["weights"] is weights


def test_load_settings_tmp_round_trip_and_empty_yaml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    monkeypatch.setattr(eval_utils, "_project_root", lambda: tmp_path)

    (config_dir / "settings.yaml").write_text("risk_free_rate: 0.02\n")
    assert load_settings() == {"risk_free_rate": 0.02}

    (config_dir / "settings.yaml").write_text("")
    assert load_settings() == {}


def test_load_settings_missing_file_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_utils, "_project_root", lambda: tmp_path)
    with pytest.raises(FileNotFoundError):
        load_settings()


def test_project_root_resolves_to_repo_root_with_settings() -> None:
    root = eval_utils._project_root()
    assert root == Path(__file__).resolve().parents[1]
    assert (root / "config" / "settings.yaml").is_file()


def _backtest_fakes(monkeypatch, close, weights, calls):
    monkeypatch.setattr(eval_utils, "fetch_close_prices", lambda s, a, b: close)

    def fake_build_weights(frame, lookback, skip, top_fraction):
        calls["build"] = (lookback, skip, top_fraction)
        return weights

    monkeypatch.setattr(eval_utils, "build_weights", fake_build_weights)
    monkeypatch.setattr(eval_utils, "get_cost_params", lambda: (0.001, 0.002))
    monkeypatch.setattr(eval_utils, "get_risk_free_rate", lambda: 0.02)

    def fake_metrics(net, frame, commission_bps, slippage_bps, rf_annual):
        calls["metrics"] = (commission_bps, slippage_bps, rf_annual)
        return {"net": list(net)}

    monkeypatch.setattr(eval_utils, "compute_metrics", fake_metrics)


def test_run_backtest_for_config_closed_form_net_of_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idx = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"], utc=True)
    close = pd.DataFrame(
        {"A": [100.0, 110.0, 121.0], "B": [50.0, 50.0, 50.0]}, index=idx
    )
    weights = pd.DataFrame(
        {"A": [0.5, 0.5, 1.0], "B": [0.5, 0.5, 0.0]}, index=idx
    )
    calls: dict = {}
    _backtest_fakes(monkeypatch, close, weights, calls)

    net, out_weights, metrics = run_backtest_for_config(
        ["A", "B"], "2020-01-01", "2020-01-03", lookback=12, skip=1, top_fraction=0.5
    )

    # Day 2: 0.5*+10% = 0.05, no turnover. Day 3: 1.0*+10% - 1.0*0.003 = 0.097.
    assert list(net) == pytest.approx([0.0, 0.05, 0.097])
    assert out_weights.equals(weights)
    assert calls["build"] == (12, 1, 0.5)
    assert calls["metrics"] == (0.001, 0.002, 0.02)
    assert metrics["net"] == pytest.approx([0.0, 0.05, 0.097])


def test_run_backtest_for_config_intersects_close_and_weights_indexes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idx = pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"], utc=True)
    close = pd.DataFrame(
        {"A": [100.0, 110.0, 121.0], "B": [50.0, 50.0, 50.0]}, index=idx
    )
    weights = pd.DataFrame({"A": [0.5, 1.0], "B": [0.5, 0.0]}, index=idx[1:])
    calls: dict = {}
    _backtest_fakes(monkeypatch, close, weights, calls)

    net, out_weights, _metrics = run_backtest_for_config(
        ["A", "B"], "2020-01-01", "2020-01-03", lookback=12, skip=1, top_fraction=0.5
    )

    assert list(out_weights.index) == list(idx[1:])
    # Trimmed close: day 1 pct-change is NaN->0; day 2: 0.1 - 1.0*0.003.
    assert list(net) == pytest.approx([0.0, 0.097])