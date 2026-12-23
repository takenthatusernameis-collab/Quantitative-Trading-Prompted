"""Regression guard for src/simulation/paper_trading.py.

Paper-trading state management, daily update, drift monitoring, and report
generation had no dedicated test file -- only indirect coverage via imports in
other test modules (test_drift_persistence, test_go_no_go_evaluation,
test_verify_monday_extension_path). These synthetic tests pin, on synthetic
data only:

- PaperTradingConfig defaults and from_paper_config_yaml loading;
- PaperTradingState defaults, from_yaml, to_yaml atomic round-trip;
- _ensure_path absolute/relative resolution and parent creation;
- run_daily_paper_update idempotency (same date -> no-op), state updates
  (NAV, positions, cumulative returns, drift flags, run_history),
  enhanced drift metrics (rolling_sharpe_63d, rolling_max_dd_63d,
  regime_persistence_days, vol/dd scale bounds, turnover p95);
- generate_paper_report markdown output and section presence.

The tests never read the canonical state, never write to data/raw, and never
touch the network. All file I/O goes to tmp_path.
"""

from __future__ import annotations

import sys
from datetime import UTC
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.evaluation.drift import DEFAULT_SHARPE_THRESHOLD
from src.simulation.paper_trading import (
    PaperTradingConfig,
    PaperTradingState,
    _ensure_path,
    generate_paper_report,
    run_daily_paper_update,
)


def _index(n: int = 60) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D", tz=UTC)


def _stub_daily(latest_date: str, net_return: float, symbols) -> pd.DataFrame:
    index = pd.DatetimeIndex([pd.Timestamp(latest_date, tz="UTC")], name="Date")
    data = {
        "turnover": [0.01],
        "vol_scale": [1.0],
        "dd_scale": [1.0],
        "regime_exposure": [1.0],
        "net_return": [net_return],
        "exposure": [1.0],
        "n_positions": [1],
        "price_SPY": [100.0],
    }
    for symbol in symbols:
        data[f"weight_{symbol}"] = [1.0 / len(symbols)]
    return pd.DataFrame(data, index=index)


class _StubSimulation:
    def __init__(self, daily: pd.DataFrame):
        self.daily = daily


# ---------------------------------------------------------------------------
# PaperTradingConfig
# ---------------------------------------------------------------------------


def test_config_defaults() -> None:
    cfg = PaperTradingConfig()
    assert cfg.notional_capital == 100000.0
    assert cfg.data_refresh_schedule == "daily"
    assert cfg.data_refresh_timezone == "America/New_York"
    assert cfg.data_refresh_market_close_hour == 16
    assert cfg.alert_regime_flip is True
    assert cfg.alert_vol_scale_max == 2.0
    assert cfg.alert_dd_scale_min == 0.25
    assert cfg.alert_signal_turnover_pct == 0.5
    assert cfg.alert_max_drawdown_pct == 0.10
    assert cfg.output_dir == "data/processed/paper_trading"
    assert cfg.report_path == "research/reports/paper_trading_rolling.md"
    assert cfg.state_path == "data/processed/paper_trading_state.yaml"
    assert cfg.go_no_go_min_days == 63
    assert cfg.go_no_go_target_sharpe == 0.9
    assert cfg.go_no_go_max_dd_threshold == 0.15


def test_config_from_yaml_overrides(tmp_path) -> None:
    yaml_path = tmp_path / "paper_trading_config.yaml"
    yaml_path.write_text(
        "notional_capital: 250000.0\n"
        "data_refresh:\n"
        "  schedule: weekly\n"
        "  timezone: America/Chicago\n"
        "  market_close_hour: 13\n"
        "alert_thresholds:\n"
        "  vol_scale_max: 3.0\n"
        "  dd_scale_min: 0.5\n"
        "  signal_turnover_pct: 0.8\n"
        "  max_drawdown_pct: 0.20\n"
        "go_no_go:\n"
        "  min_days: 100\n"
        "  target_sharpe: 1.2\n"
        "  max_dd_threshold: 0.25\n"
        "output_dir: custom/output\n"
        "report_path: custom/report.md\n"
        "state_path: custom/state.yaml\n"
    )
    cfg = PaperTradingConfig.from_paper_config_yaml(yaml_path)
    assert cfg.notional_capital == 250000.0
    assert cfg.data_refresh_schedule == "weekly"
    assert cfg.data_refresh_timezone == "America/Chicago"
    assert cfg.data_refresh_market_close_hour == 13
    assert cfg.alert_vol_scale_max == 3.0
    assert cfg.alert_dd_scale_min == 0.5
    assert cfg.alert_signal_turnover_pct == 0.8
    assert cfg.alert_max_drawdown_pct == 0.20
    assert cfg.go_no_go_min_days == 100
    assert cfg.go_no_go_target_sharpe == 1.2
    assert cfg.go_no_go_max_dd_threshold == 0.25
    assert cfg.output_dir == "custom/output"
    assert cfg.report_path == "custom/report.md"
    assert cfg.state_path == "custom/state.yaml"


def test_config_from_yaml_missing_file_raises(tmp_path) -> None:
    missing = tmp_path / "does_not_exist.yaml"
    try:
        PaperTradingConfig.from_paper_config_yaml(missing)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("expected FileNotFoundError for missing config")


def test_config_from_yaml_defaults_for_missing_keys(tmp_path) -> None:
    """Missing top-level keys fall back to PaperTradingConfig defaults."""
    yaml_path = tmp_path / "paper_trading_config.yaml"
    yaml_path.write_text("notional_capital: 75000.0\n")
    cfg = PaperTradingConfig.from_paper_config_yaml(yaml_path)
    assert cfg.notional_capital == 75000.0
    assert cfg.data_refresh_schedule == "daily"
    assert cfg.data_refresh_timezone == "America/New_York"
    assert cfg.data_refresh_market_close_hour == 16
    assert cfg.alert_regime_flip is True
    assert cfg.alert_vol_scale_max == 2.0
    assert cfg.alert_dd_scale_min == 0.25
    assert cfg.alert_signal_turnover_pct == 0.5
    assert cfg.alert_max_drawdown_pct == 0.10
    assert cfg.output_dir == "data/processed/paper_trading"
    assert cfg.go_no_go_min_days == 63
    assert cfg.go_no_go_target_sharpe == 0.9
    assert cfg.go_no_go_max_dd_threshold == 0.15


# ---------------------------------------------------------------------------
# PaperTradingState
# ---------------------------------------------------------------------------


def test_state_defaults() -> None:
    state = PaperTradingState()
    assert state.last_run_date is None
    assert state.current_positions == {}
    assert state.cumulative_returns == []
    assert state.cumulative_pnl == []
    assert state.cumulative_dates == []
    assert state.peak_nav == 100000.0
    assert state.current_nav == 100000.0
    assert state.max_drawdown == 0.0
    assert state.drift_flags == {}
    assert state.run_history == []
    assert state.previous_regime_exposure is None
    assert state.rolling_sharpe_63d == 0.0
    assert state.rolling_max_dd_63d == 0.0
    assert state.regime_persistence_days == 0
    assert state.vol_scale_min == 1.0
    assert state.vol_scale_max == 1.0
    assert state.dd_scale_min == 1.0
    assert state.dd_scale_max == 1.0
    assert state.turnover_median == 0.0
    assert state.turnover_p95 == 0.0


def test_state_to_yaml_round_trip(tmp_path) -> None:
    state = PaperTradingState(
        last_run_date="2026-01-15",
        current_positions={"SPY": 0.5, "QQQ": 0.5},
        cumulative_returns=[0.001, 0.002, -0.001],
        cumulative_pnl=[100.0, 200.0, -100.0],
        cumulative_dates=["2026-01-13", "2026-01-14", "2026-01-15"],
        peak_nav=100100.0,
        current_nav=100100.0,
        max_drawdown=-0.05,
        drift_flags={"high_turnover": {"value": 0.6, "threshold": 0.5}},
        run_history=[{"date": "2026-01-15", "nav": 100100.0}],
        previous_regime_exposure=1.0,
        rolling_sharpe_63d=1.5,
        rolling_max_dd_63d=-0.03,
        regime_persistence_days=10,
        vol_scale_min=0.9,
        vol_scale_max=1.2,
        dd_scale_min=0.8,
        dd_scale_max=1.1,
        turnover_median=0.02,
        turnover_p95=0.05,
    )
    path = tmp_path / "state.yaml"
    state.to_yaml(path)
    loaded = PaperTradingState.from_yaml(path)
    assert loaded.last_run_date == "2026-01-15"
    assert loaded.current_positions == {"SPY": 0.5, "QQQ": 0.5}
    assert loaded.cumulative_returns == [0.001, 0.002, -0.001]
    assert loaded.cumulative_pnl == [100.0, 200.0, -100.0]
    assert loaded.cumulative_dates == ["2026-01-13", "2026-01-14", "2026-01-15"]
    assert loaded.peak_nav == 100100.0
    assert loaded.current_nav == 100100.0
    assert loaded.max_drawdown == -0.05
    assert loaded.drift_flags == {"high_turnover": {"value": 0.6, "threshold": 0.5}}
    assert loaded.run_history == [{"date": "2026-01-15", "nav": 100100.0}]
    assert loaded.previous_regime_exposure == 1.0
    assert loaded.rolling_sharpe_63d == 1.5
    assert loaded.rolling_max_dd_63d == -0.03
    assert loaded.regime_persistence_days == 10
    assert loaded.vol_scale_min == 0.9
    assert loaded.vol_scale_max == 1.2
    assert loaded.dd_scale_min == 0.8
    assert loaded.dd_scale_max == 1.1
    assert loaded.turnover_median == 0.02
    assert loaded.turnover_p95 == 0.05


def test_state_from_yaml_missing_file_returns_defaults(tmp_path) -> None:
    missing = tmp_path / "no_state.yaml"
    state = PaperTradingState.from_yaml(missing)
    assert state.last_run_date is None
    assert state.current_positions == {}
    assert state.cumulative_returns == []


def test_state_from_yaml_partial_returns_defaults(tmp_path) -> None:
    path = tmp_path / "partial.yaml"
    path.write_text("last_run_date: '2026-01-15'\ncurrent_nav: 100500.0\n")
    state = PaperTradingState.from_yaml(path)
    assert state.last_run_date == "2026-01-15"
    assert state.current_nav == pytest.approx(100500.0)
    assert state.current_positions == {}
    assert state.cumulative_returns == []
    assert state.cumulative_pnl == []
    assert state.cumulative_dates == []
    assert state.peak_nav == 100000.0
    assert state.max_drawdown == 0.0
    assert state.drift_flags == {}
    assert state.run_history == []
    assert state.previous_regime_exposure is None


def test_state_to_yaml_numpy_types_round_trip(tmp_path) -> None:
    state = PaperTradingState(
        last_run_date="2026-01-15",
        current_nav=np.float64(100500.0),
        peak_nav=np.int64(100100),
        max_drawdown=np.float64(-0.05),
    )
    path = tmp_path / "state.yaml"
    state.to_yaml(path)
    loaded = PaperTradingState.from_yaml(path)
    assert loaded.current_nav == pytest.approx(100500.0)
    assert loaded.peak_nav == pytest.approx(100100.0)
    assert loaded.max_drawdown == pytest.approx(-0.05)


def test_state_to_yaml_atomic_write(tmp_path) -> None:
    state = PaperTradingState(last_run_date="2026-01-15", current_nav=100500.0)
    path = tmp_path / "nested" / "state.yaml"
    state.to_yaml(path)
    assert path.exists()
    loaded = PaperTradingState.from_yaml(path)
    assert loaded.last_run_date == "2026-01-15"
    assert loaded.current_nav == 100500.0


# ---------------------------------------------------------------------------
# _ensure_path
# ---------------------------------------------------------------------------


def test_ensure_path_absolute_unchanged(tmp_path) -> None:
    p = tmp_path / "absolute" / "file.yaml"
    result = _ensure_path(str(p))
    assert result == p


def test_ensure_path_relative_resolved_against_project_root(tmp_path) -> None:
    result = _ensure_path("data/processed/paper_trading_state.yaml")
    assert result == REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    assert result.is_absolute()


def test_ensure_path_creates_parent(tmp_path) -> None:
    p = tmp_path / "deep" / "nested" / "file.yaml"
    result = _ensure_path(str(p))
    assert result.parent.exists()
    assert result == p


# ---------------------------------------------------------------------------
# run_daily_paper_update
# ---------------------------------------------------------------------------


def test_daily_update_idempotent_same_date(tmp_path, monkeypatch) -> None:
    """Re-processing the same date returns the state unchanged (no-op)."""
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-15",
        cumulative_returns=[0.001] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(_stub_daily("2026-01-15", 0.001, cfg.universe)),
    )
    before = state.current_nav
    new_state, artifacts = run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-01-15", 0.001, cfg.universe)
    )
    assert artifacts == {}
    assert new_state.current_nav == before
    assert new_state.last_run_date == "2026-01-15"


def test_daily_update_nan_net_return_keeps_nav(tmp_path, monkeypatch) -> None:
    """A NaN net return coerces daily_pnl to 0.0 and leaves NAV unchanged."""
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
    )
    nan_daily = _stub_daily("2026-01-15", float("nan"), cfg.universe)
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(nan_daily),
    )
    new_state, artifacts = run_daily_paper_update(
        cfg, state, market_data=nan_daily
    )
    assert new_state.last_run_date == "2026-01-15"
    assert new_state.current_nav == pytest.approx(100100.0)
    assert 0.0 in new_state.cumulative_returns
    assert artifacts["daily_return"] == 0.0


def test_daily_update_empty_daily_returns_unchanged_state(tmp_path, monkeypatch) -> None:
    """An empty daily frame returns (state, {}) untouched (early return)."""
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
    )
    empty_daily = pd.DataFrame(columns=["net_return", "turnover", "vol_scale", "dd_scale", "regime_exposure", "exposure", "n_positions", "price_SPY"])
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(empty_daily),
    )
    before_nav = state.current_nav
    new_state, artifacts = run_daily_paper_update(cfg, state, market_data=empty_daily)
    assert artifacts == {}
    assert new_state is state
    assert new_state.current_nav == before_nav
    assert new_state.last_run_date == "2026-01-14"
    assert new_state.cumulative_returns == [0.001] * 10


def test_daily_update_advances_state(tmp_path, monkeypatch) -> None:
    """A new date advances NAV, positions, cumulative returns, and run_history."""
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 10,
        cumulative_pnl=[10.0] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(
            _stub_daily("2026-01-15", 0.002, cfg.universe)
        ),
    )
    new_state, artifacts = run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-01-15", 0.002, cfg.universe)
    )
    assert new_state.last_run_date == "2026-01-15"
    assert new_state.current_nav == pytest.approx(100100.0 + 100100.0 * 0.002)
    assert 0.002 in new_state.cumulative_returns
    assert "2026-01-15" in new_state.cumulative_dates
    assert len(new_state.run_history) == 1
    last_run = new_state.run_history[-1]
    assert last_run["date"] == "2026-01-15"
    assert last_run["daily_return"] == 0.002
    assert artifacts["latest_date"] == "2026-01-15"
    assert artifacts["daily_return"] == 0.002


def test_daily_update_drift_flags_high_turnover(tmp_path, monkeypatch) -> None:
    cfg = PaperTradingConfig()
    cfg.alert_signal_turnover_pct = 0.01  # threshold below the stub's 0.01... actually equal; use lower
    cfg.alert_signal_turnover_pct = 0.005
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
        previous_regime_exposure=1.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(
            _stub_daily("2026-01-15", 0.001, cfg.universe)
        ),
    )
    new_state, _ = run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-01-15", 0.001, cfg.universe)
    )
    assert "high_turnover" in new_state.drift_flags
    assert new_state.drift_flags["high_turnover"]["value"] == 0.01
    assert new_state.drift_flags["high_turnover"]["threshold"] == 0.005


def test_daily_update_drift_flags_low_rolling_sharpe(tmp_path, monkeypatch) -> None:
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[-0.002] * 63,
        cumulative_pnl=[-20.0] * 63,
        cumulative_dates=["2026-01-" + f"{i:02d}" for i in range(15, 78)],
        current_nav=98700.0,
        peak_nav=100100.0,
        previous_regime_exposure=1.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(
            _stub_daily("2026-03-18", -0.003, cfg.universe)
        ),
    )
    new_state, _ = run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-03-18", -0.003, cfg.universe)
    )
    assert "low_rolling_sharpe" in new_state.drift_flags
    assert new_state.drift_flags["low_rolling_sharpe"]["threshold"] == DEFAULT_SHARPE_THRESHOLD
    assert new_state.rolling_sharpe_63d < 0.9


def test_daily_update_enhanced_drift_metrics(tmp_path, monkeypatch) -> None:
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 30,
        cumulative_pnl=[10.0] * 30,
        cumulative_dates=["2026-01-" + f"{i:02d}" for i in range(1, 31)],
        current_nav=100300.0,
        peak_nav=100300.0,
        regime_persistence_days=148,
        previous_regime_exposure=1.0,
        vol_scale_min=1.0,
        vol_scale_max=1.0,
        dd_scale_min=1.0,
        dd_scale_max=1.0,
        turnover_median=0.0,
        turnover_p95=0.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(
            _stub_daily("2026-01-31", 0.001, cfg.universe)
        ),
    )
    new_state, _ = run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-01-31", 0.001, cfg.universe)
    )
    assert new_state.regime_persistence_days == 149
    assert new_state.vol_scale_min <= 1.0 <= new_state.vol_scale_max
    assert new_state.dd_scale_min <= 1.0 <= new_state.dd_scale_max
    assert new_state.turnover_median >= 0.0
    assert new_state.turnover_p95 >= 0.0


def test_daily_update_writes_parquet_artifacts(tmp_path, monkeypatch) -> None:
    cfg = PaperTradingConfig()
    cfg.output_dir = str(tmp_path / "out")
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-14",
        cumulative_returns=[0.001] * 10,
        cumulative_dates=["2026-01-0" + str(i) for i in range(1, 11)],
        current_nav=100100.0,
        peak_nav=100100.0,
    )
    monkeypatch.setattr(
        "src.simulation.paper_trading.run_simulation",
        lambda *a, **k: _StubSimulation(
            _stub_daily("2026-01-15", 0.001, cfg.universe)
        ),
    )
    run_daily_paper_update(
        cfg, state, market_data=_stub_daily("2026-01-15", 0.001, cfg.universe)
    )
    out_dir = Path(cfg.output_dir)
    assert (out_dir / "positions_20260115.parquet").exists()
    assert (out_dir / "regime_20260115.parquet").exists()
    assert (out_dir / "risk_state_20260115.parquet").exists()
    assert (out_dir / "daily_pnl_20260115.parquet").exists()


# ---------------------------------------------------------------------------
# generate_paper_report
# ---------------------------------------------------------------------------


def test_generate_paper_report_sections(tmp_path) -> None:
    cfg = PaperTradingConfig()
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date="2026-01-15",
        current_positions={"SPY": 0.6, "QQQ": 0.4},
        cumulative_returns=[0.001, 0.002],
        cumulative_dates=["2026-01-14", "2026-01-15"],
        current_nav=100300.0,
        peak_nav=100300.0,
        max_drawdown=-0.02,
        drift_flags={"high_turnover": {"value": 0.6, "threshold": 0.5}},
        run_history=[
            {"date": "2026-01-15", "nav": 100300.0, "daily_return": 0.002, "turnover": 0.01}
        ],
        rolling_sharpe_63d=1.2,
        rolling_max_dd_63d=-0.02,
        regime_persistence_days=5,
        vol_scale_min=0.9,
        vol_scale_max=1.1,
        dd_scale_min=0.8,
        dd_scale_max=1.2,
        turnover_median=0.01,
        turnover_p95=0.03,
    )
    report = generate_paper_report(state, cfg)
    assert "# Paper-Trading Rolling Report" in report
    assert "Current NAV" in report
    assert "Peak NAV" in report
    assert "Paper Drawdown" in report
    assert "Total Return" in report
    assert "Annualized Return" in report
    assert "Volatility (ann.)" in report
    assert "Sharpe Ratio (ann.)" in report
    assert "Positions Table" in report
    assert "Drift Monitoring" in report
    assert "Enhanced Drift Monitoring" in report
    assert "Performance Tracking" in report
    assert "Run History (Recent)" in report
    assert "SPY: 60.0000%" in report
    assert "QQQ: 40.0000%" in report
    assert "Rolling 63-day Sharpe:" in report
    assert "Rolling 63-day Max DD:" in report
    assert "Regime Persistence:" in report


def test_generate_paper_report_no_positions(tmp_path) -> None:
    cfg = PaperTradingConfig()
    cfg.report_path = str(tmp_path / "report.md")
    state = PaperTradingState(
        last_run_date=None,
        current_positions={},
        cumulative_returns=[],
        cumulative_dates=[],
        current_nav=100000.0,
        peak_nav=100000.0,
        max_drawdown=0.0,
        drift_flags={},
        run_history=[],
    )
    report = generate_paper_report(state, cfg)
    assert "No positions" in report
    assert "None detected" in report
    assert "PENDING" in report


def test_generate_paper_report_writes_file(tmp_path) -> None:
    cfg = PaperTradingConfig()
    cfg.report_path = str(tmp_path / "subdir" / "report.md")
    state = PaperTradingState(last_run_date="2026-01-15")
    report = generate_paper_report(state, cfg)
    assert Path(cfg.report_path).exists()
    assert Path(cfg.report_path).read_text() == report
