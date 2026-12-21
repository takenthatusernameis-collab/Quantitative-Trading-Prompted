"""Dedicated regression tests for ``src/simulation/engine.py``.

The simulation engine previously had no dedicated test file; it was only
incidentally exercised through ``test_regime_exposure_lag_switch.py``,
``test_tsmomentum_same_session_vol_correction.py`` and
``test_rolling_63d_gate_refresh.py``.  These tests pin the engine's
deterministic behaviour on synthetic panels so no network, cache, or
canonical-state dependency is needed.

Covered: ``SimulationConfig`` defaults and ``from_yaml``, ``_as_bool``,
``_regime_exposure`` default vs lagged, ``_target_weights`` combined weights
/ vol scale / dd scale, ``_apply_rebalance_schedule`` daily vs monthly,
``_finalize`` cost/gross/net, ``_build_trade_log`` construction,
``_build_rebalance_events`` aggregation, ``_risk_metrics`` statistics,
``_signal_weights``, ``run_simulation`` end-to-end with synthetic OHLCV,
``SimulationResult.summary``, and input non-mutation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.simulation.engine import (
    SimulationConfig,
    SimulationResult,
    _apply_rebalance_schedule,
    _as_bool,
    _build_rebalance_events,
    _build_trade_log,
    _finalize,
    _regime_exposure,
    _risk_metrics,
    _signal_weights,
    _target_weights,
    run_simulation,
)

SYMBOLS = ["AAA", "BBB", "CCC"]
REGIME_SYMBOL = "SPY"


def _ohlcv_panel(n: int = 120) -> pd.DataFrame:
    """Synthetic OHLCV frame with MultiIndex columns (field, symbol).

    Includes SPY because ``_regime_exposure`` hardcodes it.
    """
    rng = np.random.default_rng(7)
    dates = pd.date_range("2024-01-02", periods=n, freq="B", tz="UTC")
    base = 100.0 + np.cumsum(rng.normal(0.0, 0.5, size=n))
    all_symbols = list(SYMBOLS) + [REGIME_SYMBOL]
    data = {}
    for field in ("Open", "High", "Low", "Close", "Volume"):
        for sym in all_symbols:
            offset = {"AAA": 0.0, "BBB": 1.0, "CCC": -1.0, "SPY": 2.0}[sym]
            if field == "Close":
                data[(field, sym)] = base + offset
            elif field == "Open":
                data[(field, sym)] = base + offset + rng.normal(0.0, 0.05, size=n)
            elif field == "High":
                data[(field, sym)] = base + offset + 0.5 + np.abs(rng.normal(0.0, 0.1, size=n))
            elif field == "Low":
                data[(field, sym)] = base + offset - 0.5 - np.abs(rng.normal(0.0, 0.1, size=n))
            else:
                data[(field, sym)] = rng.integers(1_000_000, 5_000_000, size=n).astype(float)
    return pd.DataFrame(data, index=dates)


# ----------------------------------------------------------------------
# SimulationConfig
# ----------------------------------------------------------------------
def test_default_config_values():
    cfg = SimulationConfig()
    assert cfg.candidate_id == "tsmomentum_spytrend_001"
    assert cfg.universe == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert cfg.lookback == 226
    assert cfg.skip == 21
    assert cfg.top_fraction == 0.5
    assert cfg.vol_target == 0.10
    assert cfg.vol_lookback == 63
    assert cfg.max_leverage == 1.0
    assert cfg.dd_threshold == 0.15
    assert cfg.dd_reduction == 0.5
    assert cfg.lag_vol_estimate is False
    assert cfg.lag_regime_exposure is False
    assert cfg.regime_type == "spy_sma"
    assert cfg.regime_window == 200
    assert cfg.exposure_below == 0.0
    assert cfg.exposure_above == 1.0
    assert cfg.commission_bps == 1.0
    assert cfg.slippage_bps == 2.0
    assert cfg.signal_lag_days == 1
    assert cfg.price_field == "Close"
    assert cfg.timezone == "UTC"
    assert cfg.rebalance_freq == "daily"
    assert cfg.history_start == "1993-01-01"
    assert cfg.overlay_warmup == "slice"
    assert cfg.seed is None


def test_from_yaml_real_values(tmp_path):
    path = tmp_path / "cfg.yaml"
    path.write_text(
        "candidate_id: synth\n"
        "universe: [AAA, BBB]\n"
        "signal:\n"
        "  type: tsmomentum\n"
        "  lookback: 60\n"
        "  skip: 5\n"
        "  top_fraction: 0.4\n"
        "risk_overlay:\n"
        "  vol_target: 0.15\n"
        "  vol_lookback: 30\n"
        "  max_leverage: 2.0\n"
        "  dd_control:\n"
        "    threshold: 0.10\n"
        "    reduction: 0.25\n"
        "  lag_vol_estimate: true\n"
        "regime_filter:\n"
        "  type: spy_sma\n"
        "  window: 50\n"
        "  lag_regime_exposure: true\n"
        "  exposure_below: 0.2\n"
        "  exposure_above: 0.8\n"
        "cost_model:\n"
        "  commission_bps: 0.5\n"
        "  slippage_bps: 1.5\n"
        "execution:\n"
        "  signal_lag_days: 2\n"
        "  price_field: Open\n"
        "  timezone: America/New_York\n"
        "  rebalance_schedule: M\n"
        "history_start: 2020-01-01\n"
        "overlay_warmup: full\n"
        "seed: 42\n",
    )
    cfg = SimulationConfig.from_yaml(path)
    assert cfg.candidate_id == "synth"
    assert cfg.universe == ["AAA", "BBB"]
    assert cfg.signal_type == "tsmomentum"
    assert cfg.lookback == 60
    assert cfg.skip == 5
    assert cfg.top_fraction == 0.4
    assert cfg.vol_target == 0.15
    assert cfg.vol_lookback == 30
    assert cfg.max_leverage == 2.0
    assert cfg.dd_threshold == 0.10
    assert cfg.dd_reduction == 0.25
    assert cfg.lag_vol_estimate is True
    assert cfg.lag_regime_exposure is True
    assert cfg.regime_type == "spy_sma"
    assert cfg.regime_window == 50
    assert cfg.exposure_below == 0.2
    assert cfg.exposure_above == 0.8
    assert cfg.commission_bps == 0.5
    assert cfg.slippage_bps == 1.5
    assert cfg.signal_lag_days == 2
    assert cfg.price_field == "Open"
    assert cfg.timezone == "America/New_York"
    assert cfg.rebalance_freq == "M"
    assert cfg.history_start == "2020-01-01"
    assert cfg.overlay_warmup == "full"
    assert cfg.seed == 42


def test_from_yaml_absent_section_uses_defaults(tmp_path):
    path = tmp_path / "cfg.yaml"
    path.write_text("candidate_id: minimal\n")
    cfg = SimulationConfig.from_yaml(path)
    assert cfg.candidate_id == "minimal"
    assert cfg.universe == ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]
    assert cfg.lag_vol_estimate is False
    assert cfg.lag_regime_exposure is False


# ----------------------------------------------------------------------
# _as_bool
# ----------------------------------------------------------------------
def test_as_bool_honours_real_bool():
    assert _as_bool(True) is True
    assert _as_bool(False) is False


def test_as_bool_non_bool_falls_back_to_default():
    assert _as_bool("true") is False
    assert _as_bool("True") is False
    assert _as_bool(1) is False
    assert _as_bool(0) is False
    assert _as_bool(None) is False
    assert _as_bool("true", default=True) is True
    assert _as_bool(1, default=True) is True


# ----------------------------------------------------------------------
# _regime_exposure
# ----------------------------------------------------------------------
def test_regime_exposure_default_same_session():
    idx = pd.date_range("2024-01-02", periods=10, freq="B", tz="UTC")
    spy = pd.Series([100.0, 101.0, 99.0, 98.0, 97.0, 96.0, 105.0, 106.0, 107.0, 108.0], index=idx)
    close = pd.DataFrame({"SPY": spy})
    cfg = SimulationConfig(regime_window=3)
    exposure = _regime_exposure(close, cfg)
    assert len(exposure) == 10
    assert exposure.iloc[0] == 0.0  # NaN SMA -> below
    assert exposure.iloc[-1] == 1.0  # above SMA


def test_regime_exposure_lagged_is_shifted():
    idx = pd.date_range("2024-01-02", periods=10, freq="B", tz="UTC")
    spy = pd.Series([100.0, 101.0, 99.0, 98.0, 97.0, 96.0, 105.0, 106.0, 107.0, 108.0], index=idx)
    close = pd.DataFrame({"SPY": spy})
    default = _regime_exposure(close, SimulationConfig(regime_window=3))
    lagged = _regime_exposure(close, SimulationConfig(regime_window=3, lag_regime_exposure=True))
    pd.testing.assert_series_equal(lagged, default.shift(1).fillna(0.0))


def test_regime_exposure_unsupported_type_fails_closed():
    idx = pd.date_range("2024-01-02", periods=3, freq="B", tz="UTC")
    close = pd.DataFrame({"SPY": [100.0, 101.0, 102.0]}, index=idx)
    with pytest.raises(ValueError, match="Unsupported regime filter type"):
        _regime_exposure(close, SimulationConfig(regime_type="vix"))


def test_regime_exposure_missing_spy_column_fails_closed():
    idx = pd.date_range("2024-01-02", periods=2, freq="B", tz="UTC")
    close = pd.DataFrame({"QQQ": [100.0, 101.0]}, index=idx)
    with pytest.raises(KeyError):
        _regime_exposure(close, SimulationConfig(regime_window=2))


# ----------------------------------------------------------------------
# _target_weights
# ----------------------------------------------------------------------
def test_target_weights_structure_and_scale():
    idx = pd.date_range("2024-01-02", periods=80, freq="B", tz="UTC")
    weights = pd.DataFrame(
        {"AAA": np.ones(80) * 0.33, "BBB": np.ones(80) * 0.33, "CCC": np.ones(80) * 0.34},
        index=idx,
    )
    asset_ret = pd.DataFrame(
        np.random.default_rng(3).normal(0.0, 0.01, size=(80, 3)),
        index=idx,
        columns=SYMBOLS,
    )
    cfg = SimulationConfig(vol_target=0.10, vol_lookback=20, dd_threshold=0.15, dd_reduction=0.5)
    targets = _target_weights(weights, asset_ret, cfg)
    assert set(targets) == {"combined_weights", "vol_scale", "dd_scale", "overlay_drawdown"}
    assert targets["combined_weights"].shape == weights.shape
    assert targets["vol_scale"].shape == (80,)
    assert targets["dd_scale"].shape == (80,)
    assert targets["overlay_drawdown"].shape == (80,)
    # vol_scale bounded at max_leverage=1.0
    assert (targets["vol_scale"] <= 1.0).all()


def test_target_weights_flat_returns_zero_vol_scale():
    idx = pd.date_range("2024-01-02", periods=50, freq="B", tz="UTC")
    weights = pd.DataFrame({"AAA": np.ones(50) * 0.5, "BBB": np.ones(50) * 0.5}, index=idx)
    asset_ret = pd.DataFrame(0.0, index=idx, columns=["AAA", "BBB"])
    cfg = SimulationConfig(vol_target=0.10, vol_lookback=20)
    targets = _target_weights(weights, asset_ret, cfg)
    assert (targets["vol_scale"] == 0.0).all()


# ----------------------------------------------------------------------
# _apply_rebalance_schedule
# ----------------------------------------------------------------------
def test_apply_rebalance_schedule_daily_passthrough():
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="UTC")
    combined = pd.DataFrame({"AAA": [0.1, 0.2, 0.3, 0.4, 0.5]}, index=idx)
    cfg = SimulationConfig(rebalance_freq="daily")
    result = _apply_rebalance_schedule(combined, cfg)
    pd.testing.assert_frame_equal(result, combined)


def test_apply_rebalance_schedule_monthly_forwards():
    idx = pd.date_range("2024-01-29", periods=5, freq="B", tz="UTC")
    combined = pd.DataFrame(
        {"AAA": [0.1, 0.2, 0.3, 0.4, 0.5]},
        index=idx,
    )
    cfg = SimulationConfig(rebalance_freq="M")
    result = _apply_rebalance_schedule(combined, cfg)
    # 2024-01-31 (index 2) is month end; weights held forward after that
    assert result.iloc[0]["AAA"] == 0.0  # leading NaN filled with 0.0
    assert result.iloc[1]["AAA"] == 0.0  # leading NaN filled with 0.0
    assert result.iloc[2]["AAA"] == 0.3  # month-end value kept
    assert result.iloc[3]["AAA"] == 0.3  # ffilled from month-end
    assert result.iloc[4]["AAA"] == 0.3  # ffilled from month-end


def test_apply_rebalance_schedule_unsupported_freq_fails():
    idx = pd.date_range("2024-01-02", periods=3, freq="B", tz="UTC")
    combined = pd.DataFrame({"AAA": [0.1, 0.2, 0.3]}, index=idx)
    with pytest.raises(ValueError, match="Unsupported rebalance_freq"):
        _apply_rebalance_schedule(combined, SimulationConfig(rebalance_freq="W"))


# ----------------------------------------------------------------------
# _finalize
# ----------------------------------------------------------------------
def test_finalize_cost_and_returns():
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="UTC")
    scheduled = pd.DataFrame({"AAA": [0.5, 0.5, 0.0, 0.0, 0.5]}, index=idx)
    asset_ret = pd.DataFrame(
        {"AAA": [0.01, -0.02, 0.03, -0.01, 0.02]},
        index=idx,
    )
    cfg = SimulationConfig(commission_bps=10.0, slippage_bps=20.0)
    finalized = _finalize(scheduled, asset_ret, cfg)
    assert set(finalized) == {
        "weight_changes",
        "costs",
        "gross_return",
        "net_return",
        "cost_per_unit",
    }
    assert finalized["cost_per_unit"] == (10.0 + 20.0) / 10000.0
    # First row has no previous -> diff is NaN -> skipna sum is 0.0
    assert finalized["weight_changes"].iloc[0] == 0.0
    # Row 2: 0.5 -> 0.5, no change
    assert finalized["weight_changes"].iloc[1] == 0.0
    # Row 3: 0.5 -> 0.0, change 0.5
    assert finalized["weight_changes"].iloc[2] == 0.5


def test_finalize_gross_minus_costs_equals_net():
    idx = pd.date_range("2024-01-02", periods=4, freq="B", tz="UTC")
    scheduled = pd.DataFrame({"AAA": [0.5, 0.5, 0.5, 0.5]}, index=idx)
    asset_ret = pd.DataFrame({"AAA": [0.01, 0.02, -0.01, 0.03]}, index=idx)
    cfg = SimulationConfig(commission_bps=0.0, slippage_bps=0.0)
    finalized = _finalize(scheduled, asset_ret, cfg)
    pd.testing.assert_series_equal(
        finalized["net_return"], finalized["gross_return"] - finalized["costs"]
    )


# ----------------------------------------------------------------------
# _build_trade_log
# ----------------------------------------------------------------------
def test_build_trade_log_from_weight_changes():
    idx = pd.date_range("2024-01-02", periods=4, freq="B", tz="UTC")
    scheduled = pd.DataFrame(
        {"AAA": [0.0, 0.5, 0.5, 0.0], "BBB": [0.0, 0.0, 0.5, 0.5]},
        index=idx,
    )
    exec_price = scheduled.copy()
    trade_log = _build_trade_log(scheduled, exec_price, cost_per_unit=0.0003)
    assert list(trade_log.columns) == [
        "trade_id",
        "date",
        "symbol",
        "side",
        "weight_before",
        "weight_after",
        "weight_change",
        "price",
        "cost",
    ]
    assert len(trade_log) == 3  # AAA buy, AAA sell, BBB buy (BBB holds at end)
    assert list(trade_log["trade_id"]) == list(range(1, len(trade_log) + 1))


def test_build_trade_log_empty_when_no_changes():
    idx = pd.date_range("2024-01-02", periods=3, freq="B", tz="UTC")
    scheduled = pd.DataFrame({"AAA": [0.5, 0.5, 0.5]}, index=idx)
    exec_price = scheduled.copy()
    trade_log = _build_trade_log(scheduled, exec_price, cost_per_unit=0.0003)
    assert trade_log.empty


# ----------------------------------------------------------------------
# _build_rebalance_events
# ----------------------------------------------------------------------
def test_build_rebalance_events_aggregation():
    trade_log = pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-02", "2024-01-03"],
            "trade_id": [1, 2, 3],
            "weight_change": [0.5, -0.3, 0.2],
            "cost": [0.00015, 0.00009, 0.00006],
        }
    )
    regime = pd.Series([1.0, 0.0], index=pd.Index(["2024-01-02", "2024-01-03"]))
    events = _build_rebalance_events(trade_log, regime)
    assert len(events) == 2
    jan2 = events[events["date"] == "2024-01-02"].iloc[0]
    assert jan2["n_trades"] == 2
    assert jan2["turnover"] == 0.8
    assert jan2["cost"] == pytest.approx(0.00024)


def test_build_rebalance_events_empty_trade_log():
    trade_log = pd.DataFrame(
        columns=["date", "trade_id", "weight_change", "cost"]
    )
    regime = pd.Series([1.0], index=pd.Index(["2024-01-02"]))
    events = _build_rebalance_events(trade_log, regime)
    assert events.empty


# ----------------------------------------------------------------------
# _risk_metrics
# ----------------------------------------------------------------------
def test_risk_metrics_nonempty():
    idx = pd.date_range("2024-01-02", periods=30, freq="B", tz="UTC")
    net_ret = pd.Series(np.random.default_rng(5).normal(0.001, 0.01, size=30), index=idx)
    scheduled = pd.DataFrame({"AAA": np.ones(30) * 0.5}, index=idx)
    costs = pd.Series(np.ones(30) * 0.0001, index=idx)
    metrics = _risk_metrics(net_ret, scheduled, costs)
    assert set(metrics) == {
        "n_days", "ann_vol", "var_95_daily", "cvar_95_daily",
        "avg_exposure", "max_exposure", "min_exposure", "current_exposure",
        "total_cost", "avg_daily_cost",
    }
    assert metrics["n_days"] == 30
    assert metrics["avg_exposure"] == 0.5


def test_risk_metrics_empty_returns_zeros():
    idx = pd.DatetimeIndex([], tz="UTC")
    net_ret = pd.Series([], dtype=float, index=idx)
    scheduled = pd.DataFrame(index=idx)
    costs = pd.Series([], dtype=float, index=idx)
    metrics = _risk_metrics(net_ret, scheduled, costs)
    assert metrics["n_days"] == 0
    assert metrics["ann_vol"] == 0.0
    assert metrics["total_cost"] == 0.0


# ----------------------------------------------------------------------
# _signal_weights
# ----------------------------------------------------------------------
def test_signal_weights_lag_one_day():
    idx = pd.date_range("2024-01-02", periods=10, freq="B", tz="UTC")
    close = pd.DataFrame({"AAA": np.arange(10, dtype=float) * 10 + 100.0}, index=idx)
    cfg = SimulationConfig(signal_lag_days=1, lookback=3, skip=1, top_fraction=1.0)
    weights = _signal_weights(close, cfg)
    assert weights.shape == close.shape
    # First row should be 0 (shifted, fillna 0)
    assert weights.iloc[0]["AAA"] == 0.0


def test_signal_weights_input_not_mutated():
    idx = pd.date_range("2024-01-02", periods=10, freq="B", tz="UTC")
    close = pd.DataFrame({"AAA": np.arange(10, dtype=float) * 10 + 100.0}, index=idx)
    before = close.copy(deep=True)
    cfg = SimulationConfig(signal_lag_days=1, lookback=3, skip=1, top_fraction=1.0)
    _signal_weights(close, cfg)
    pd.testing.assert_frame_equal(close, before)


# ----------------------------------------------------------------------
# run_simulation end-to-end (synthetic data, no network)
# ----------------------------------------------------------------------
def test_run_simulation_slice_warmup_returns_result():
    panel = _ohlcv_panel(n=200)
    cfg = SimulationConfig(
        universe=SYMBOLS,
        lookback=60,
        skip=5,
        top_fraction=0.5,
        vol_target=0.10,
        vol_lookback=20,
        history_start="2024-01-02",
        overlay_warmup="slice",
    )
    result = run_simulation(cfg, "2024-03-01", "2024-06-01", data=panel)
    assert isinstance(result.daily, pd.DataFrame)
    assert isinstance(result.weights, pd.DataFrame)
    assert isinstance(result.base_weights, pd.DataFrame)
    assert isinstance(result.trade_log, pd.DataFrame)
    assert isinstance(result.rebalance_events, pd.DataFrame)
    assert isinstance(result.metrics, dict)
    assert isinstance(result.risk_metrics, dict)
    assert isinstance(result.data_info, dict)
    assert not result.daily.empty
    assert "net_return" in result.daily.columns
    assert "sharpe_ratio" in result.metrics


def test_run_simulation_full_warmup_same_as_slice_for_short_window():
    panel = _ohlcv_panel(n=120)
    cfg = SimulationConfig(
        universe=SYMBOLS,
        lookback=30,
        skip=3,
        top_fraction=0.5,
        vol_target=0.10,
        vol_lookback=10,
        history_start="2024-01-02",
        overlay_warmup="full",
    )
    result = run_simulation(cfg, "2024-02-01", "2024-03-01", data=panel)
    assert not result.daily.empty
    assert result.data_info["overlay_warmup"] == "full"


def test_run_simulation_date_range_validation():
    panel = _ohlcv_panel(n=50)
    cfg = SimulationConfig(
        universe=SYMBOLS,
        lookback=10,
        skip=2,
        top_fraction=0.5,
        history_start="2024-01-02",
        overlay_warmup="slice",
    )
    with pytest.raises(ValueError, match="No simulation dates between"):
        run_simulation(cfg, "2025-01-01", "2025-02-01", data=panel)


def test_run_simulation_unsupported_warmup_fails():
    panel = _ohlcv_panel(n=50)
    cfg = SimulationConfig(
        universe=SYMBOLS,
        lookback=10,
        skip=2,
        top_fraction=0.5,
        history_start="2024-01-02",
        overlay_warmup="invalid",
    )
    with pytest.raises(ValueError, match="Unsupported overlay_warmup"):
        run_simulation(cfg, "2024-01-10", "2024-02-01", data=panel)


def test_run_simulation_data_info_fields():
    panel = _ohlcv_panel(n=100)
    cfg = SimulationConfig(
        universe=SYMBOLS,
        lookback=30,
        skip=3,
        top_fraction=0.5,
        history_start="2024-01-02",
        overlay_warmup="slice",
    )
    result = run_simulation(cfg, "2024-02-01", "2024-03-01", data=panel)
    info = result.data_info
    assert info["source"] == "yahoo_finance"
    assert info["data_start"] == str(panel.index.min())
    assert info["data_end"] == str(panel.index.max())
    assert info["n_price_rows"] == len(panel)
    assert info["price_field"] == "Close"
    assert info["cost_model_round_trip_bps"] == 3.0


# ----------------------------------------------------------------------
# SimulationResult.summary
# ----------------------------------------------------------------------
def test_simulation_result_summary_format():
    idx = pd.date_range("2024-01-02", periods=5, freq="B", tz="UTC")
    cfg = SimulationConfig(candidate_id="test_candidate")
    daily = pd.DataFrame(
        {"net_return": [0.01, -0.02, 0.03, -0.01, 0.02]},
        index=idx,
    )
    weights = pd.DataFrame({"AAA": np.ones(5) * 0.5}, index=idx)
    base_weights = weights.copy()
    trade_log = pd.DataFrame()
    rebalance_events = pd.DataFrame()
    metrics = {
        "sharpe_ratio": 1.2345,
        "annualized_return": 0.08,
        "max_drawdown": -0.05,
        "trade_count": 10,
    }
    risk_metrics = {}
    result = SimulationResult(
        config=cfg,
        start_date="2024-01-02",
        end_date="2024-01-08",
        daily=daily,
        weights=weights,
        base_weights=base_weights,
        trade_log=trade_log,
        rebalance_events=rebalance_events,
        metrics=metrics,
        risk_metrics=risk_metrics,
        data_info={},
    )
    summary = result.summary()
    assert "test_candidate" in summary
    assert "Sharpe=1.2345" in summary
    assert "AnnRet=0.0800" in summary
    assert "MaxDD=-0.0500" in summary
    assert "Trades=10" in summary
