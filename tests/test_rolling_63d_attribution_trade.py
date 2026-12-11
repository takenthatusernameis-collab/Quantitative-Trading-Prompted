"""Regression guard for research/rolling_63d_attribution_trade.py.

That script replays the committed baseline configuration over the cached raw
prices and decomposes the trailing 63-session cohort loss into signal quality
(buy/sell weight changes), cost (turnover) and position sizing (vol-target
scaling). It had no test coverage at all (no reference in ``tests/ src/
scripts/``), so a regression in its replay-vs-state guard, its per-rebalance
aggregates or its fail-closed assertions could silently corrupt the published
trade-level attribution. It is read-only with respect to ``data/`` and
``config/`` and writes nothing.

These tests pin, on synthetic data only:

- the pinned constants (``WINDOW=63``) and the canonical state/config paths;
- ``main`` end-to-end on a synthetic run history injected via a monkeypatched
  ``PaperTradingState.from_yaml`` with ``run_simulation`` and ``SimulationConfig``
  also monkeypatched (never the canonical state, never the network);
- the replay-vs-state fail-closed guards (full-window coverage, max abs diff
  below tolerance, replay sum equals state sum);
- ``run_simulation`` is invoked with the trailing-window start/end dates and
  ``overlay_warmup="full"``.

``main`` is invoked only with the fake state class above; it prints to stdout
and writes nothing. The tests never read the canonical state, never touch
``data/raw`` or the network.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import rolling_63d_attribution_trade as trade_attr


def _history(n: int = 70, seed: int = 3) -> list[dict]:
    dates = pd.bdate_range("2026-01-05", periods=n)
    rng = np.random.default_rng(seed)
    daily_return = rng.normal(0.0005, 0.01, n)
    vol_scale = np.linspace(0.5, 1.5, n)
    return [
        {
            "date": str(d.date()),
            "daily_return": float(r),
            "vol_scale": float(v),
            "turnover": 0.05,
            "regime_exposure": 1.0,
            "n_positions": 4,
        }
        for d, r, v in zip(dates, daily_return, vol_scale)
    ]


class _FakeResult:
    def __init__(self, net_return: pd.Series, trade_log: pd.DataFrame) -> None:
        self.daily = pd.DataFrame({"net_return": net_return})
        self.trade_log = trade_log


def _monkeypatch(monkeypatch, history: list[dict], result) -> list[tuple]:
    calls: list[tuple] = []

    class _FakeState:
        @classmethod
        def from_yaml(cls, _path):
            return SimpleNamespace(run_history=history)

    class _FakeConfig:
        @classmethod
        def from_yaml(cls, _path):
            return SimpleNamespace(overlay_warmup=None)

    def fake_run_simulation(config, start_date, end_date, **kwargs):
        calls.append(
            (start_date, end_date, getattr(config, "overlay_warmup", None))
        )
        return result

    monkeypatch.setattr(trade_attr, "PaperTradingState", _FakeState)
    monkeypatch.setattr(trade_attr, "SimulationConfig", _FakeConfig)
    monkeypatch.setattr(trade_attr, "run_simulation", fake_run_simulation)
    return calls


def test_pinned_constants() -> None:
    assert trade_attr.WINDOW == 63
    assert trade_attr.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert trade_attr.STATE_PATH.name == "paper_trading_state.yaml"
    assert trade_attr.CONFIG_PATH.name == "simulation_candidate_001.yaml"


def test_main_no_trades_returns_zero(capsys, monkeypatch) -> None:
    history = _history()
    calls = _monkeypatch(
        monkeypatch,
        history,
        _FakeResult(
            pd.Series([0.0], index=pd.DatetimeIndex(["2026-01-05"])),
            pd.DataFrame(columns=["date", "trade_id", "weight_change", "cost"]),
        ),
    )
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "no trades in window" in out
    # run_simulation is invoked before the empty-trade-log early return.
    assert len(calls) == 1


def test_main_full_attribution_run(capsys, monkeypatch) -> None:
    history = _history()
    window = history[-trade_attr.WINDOW :]
    win_dates = pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in window])
    net_return = pd.Series([r["daily_return"] for r in window], index=win_dates)
    mid = win_dates[len(win_dates) // 2]
    trade_log = pd.DataFrame(
        [
            {
                "date": mid.normalize(),
                "trade_id": "t1",
                "weight_change": 0.10,
                "cost": 0.001,
            },
            {
                "date": mid.normalize(),
                "trade_id": "t2",
                "weight_change": -0.05,
                "cost": 0.0005,
            },
        ]
    )
    calls = _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))

    assert trade_attr.main() == 0
    assert len(calls) == 1
    start_date, end_date, warmup = calls[0]
    assert start_date == win_dates[0].strftime("%Y-%m-%d")
    assert end_date == (win_dates[-1] + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    assert warmup == "full"

    out = capsys.readouterr().out
    assert "=== Trade-level attribution, trailing 63 sessions ===" in out
    assert f"window: {win_dates[0].date()} .. {win_dates[-1].date()}" in out
    assert "total trades in window: 2" in out
    assert "total cost in window: 0.0015" in out
    assert "distinct rebalance dates in window: 1" in out
    assert "regime_exposure unique values:" in out
    assert "n_positions unique values:" in out


def test_main_rejects_replay_divergence(monkeypatch) -> None:
    history = _history()
    window = history[-trade_attr.WINDOW :]
    win_dates = pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in window])
    # Replay diverges from the committed state by 0.5 on every session.
    net_return = pd.Series(
        [r["daily_return"] + 0.5 for r in window], index=win_dates
    )
    trade_log = pd.DataFrame(
        [
            {
                "date": win_dates[len(win_dates) // 2].normalize(),
                "trade_id": "t1",
                "weight_change": 0.1,
                "cost": 0.001,
            }
        ]
    )
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    with pytest.raises(AssertionError, match="replay diverges from the committed state"):
        trade_attr.main()


def test_main_requires_full_window_coverage(monkeypatch) -> None:
    history = _history()
    win_dates = pd.DatetimeIndex(
        [pd.Timestamp(r["date"]) for r in history[-trade_attr.WINDOW :]]
    )
    # Replay covers only half the window.
    half = win_dates[: len(win_dates) // 2]
    net_return = pd.Series(
        [history[-trade_attr.WINDOW + i]["daily_return"] for i in range(len(half))],
        index=half,
    )
    trade_log = pd.DataFrame(
        [
            {
                "date": half[len(half) // 2].normalize(),
                "trade_id": "t1",
                "weight_change": 0.1,
                "cost": 0.001,
            }
        ]
    )
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    with pytest.raises(AssertionError, match="replay does not cover the full window"):
        trade_attr.main()
