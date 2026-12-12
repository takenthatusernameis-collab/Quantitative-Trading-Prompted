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


def _custom_history(
    returns: list[float],
    vol_scale: float = 1.25,
    regime_exposure: float = 1.0,
    n_positions: int = 4,
    start: str = "2026-01-05",
) -> list[dict]:
    dates = pd.bdate_range(start, periods=len(returns))
    return [
        {
            "date": str(d.date()),
            "daily_return": float(r),
            "vol_scale": float(vol_scale),
            "turnover": 0.05,
            "regime_exposure": float(regime_exposure),
            "n_positions": int(n_positions),
        }
        for d, r in zip(dates, returns)
    ]


def _window_dates(history: list[dict]) -> pd.DatetimeIndex:
    window = history[-trade_attr.WINDOW :]
    return pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in window])


def _trades(rows: list[tuple[pd.Timestamp, str, float, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": d, "trade_id": tid, "weight_change": wc, "cost": c}
            for d, tid, wc, c in rows
        ]
    )


def test_config_path_is_the_canonical_candidate_config() -> None:
    assert trade_attr.CONFIG_PATH == (
        REPO_ROOT / "config" / "simulation_candidate_001.yaml"
    )


def test_main_none_trade_log_returns_zero(capsys, monkeypatch) -> None:
    history = _history()
    calls = _monkeypatch(
        monkeypatch,
        history,
        _FakeResult(
            pd.Series([0.0], index=pd.DatetimeIndex(["2026-01-05"])), None
        ),
    )
    assert trade_attr.main() == 0
    assert "no trades in window" in capsys.readouterr().out
    assert len(calls) == 1


def test_main_filters_trades_outside_the_window(capsys, monkeypatch) -> None:
    history = _history()
    win_dates = _window_dates(history)
    net_return = pd.Series(
        [r["daily_return"] for r in history[-trade_attr.WINDOW :]], index=win_dates
    )
    inside = win_dates[10].normalize()
    trade_log = _trades(
        [
            (win_dates[0] - pd.Timedelta(days=3), "before", 9.0, 9.0),
            (inside, "inside", 0.10, 0.001),
            (win_dates[-1] + pd.Timedelta(days=3), "after", -9.0, 9.0),
        ]
    )
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "total trades in window: 1" in out
    assert "total cost in window: 0.0010" in out
    assert "distinct rebalance dates in window: 1" in out


def test_main_per_date_aggregates_and_alignment(capsys, monkeypatch) -> None:
    returns = [0.001] * 63
    d_aligned_pos, d_aligned_neg = 10, 20
    d_flat_pos, d_flat_neg = 30, 40
    returns[d_aligned_pos] = 0.02
    returns[d_aligned_neg] = -0.01
    returns[d_flat_pos] = 0.01
    returns[d_flat_neg] = -0.01
    history = _custom_history(returns)
    win_dates = _window_dates(history)
    net_return = pd.Series(returns, index=win_dates)
    # aligned_pos: buy 0.10, sell -0.04 -> signed 0.10, aligned 0.002
    # aligned_neg: buy 0.06, sell -0.08 -> signed -0.08, aligned 0.0008
    # flat_pos: only sell -0.05 on a positive day -> signed buy=0, aligned 0
    # flat_neg: only buy 0.05 on a negative day -> signed -|sell|=0, aligned 0
    trade_log = _trades(
        [
            (win_dates[d_aligned_pos], "a1", 0.07, 0.0006),
            (win_dates[d_aligned_pos], "a2", 0.03, 0.0004),
            (win_dates[d_aligned_pos], "a3", -0.04, 0.0002),
            (win_dates[d_aligned_neg], "b1", 0.06, 0.0003),
            (win_dates[d_aligned_neg], "b2", -0.08, 0.0003),
            (win_dates[d_flat_pos], "c1", -0.05, 0.0001),
            (win_dates[d_flat_neg], "d1", 0.05, 0.0001),
        ]
    )
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "total trades in window: 7" in out
    assert "distinct rebalance dates in window: 4" in out
    # aligned_pos aggregates: 3 trades, turnover 0.14, cost 0.0012, buy 0.10, sell -0.04
    assert "0.020000" in out  # daily_return of aligned_pos row
    assert "aligned with forward return on 2 of 4 rebalance dates" in out
    assert "sum(signed_wchange * daily_return) = 0.002800" in out
    assert "window cumulative daily return = " in out


def test_main_replay_sum_guard_fires_when_max_diff_passes(monkeypatch) -> None:
    history = _custom_history([0.001] * 63)
    win_dates = _window_dates(history)
    # Every session off by 5e-10: max diff passes (< 1e-9) but the summed
    # diff (63 * 5e-10 = 3.15e-8) exceeds the 1e-9 sum tolerance.
    net_return = pd.Series([0.001 + 5e-10] * 63, index=win_dates)
    trade_log = _trades([(win_dates[5], "t1", 0.1, 0.001)])
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    with pytest.raises(AssertionError, match=r"replay sum .* != state sum"):
        trade_attr.main()


def test_main_max_abs_diff_boundary_is_strict(monkeypatch) -> None:
    history = _custom_history([0.0] * 63)
    win_dates = _window_dates(history)
    values = [0.0] * 63
    values[7] = 1e-9  # exactly at tolerance: strict `< 1e-9` must fail
    net_return = pd.Series(values, index=win_dates)
    trade_log = _trades([(win_dates[7], "t1", 0.1, 0.001)])
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    with pytest.raises(AssertionError, match="replay diverges from the committed state"):
        trade_attr.main()


def test_main_extra_replay_dates_outside_window_are_ignored(
    capsys, monkeypatch
) -> None:
    history = _custom_history([0.001] * 63)
    win_dates = _window_dates(history)
    extra_idx = pd.DatetimeIndex(
        [win_dates[0] - pd.Timedelta(days=2), win_dates[-1] + pd.Timedelta(days=2)]
    )
    full_idx = extra_idx[:1].append(win_dates).append(extra_idx[1:])
    values = [99.0] + [0.001] * 63 + [-99.0]
    net_return = pd.Series(values, index=full_idx)
    trade_log = _trades([(win_dates[3], "t1", 0.1, 0.001)])
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "matched sessions: 63 of 63" in out
    assert "replayed window net return: 0.063000" in out


def test_main_tz_aware_replay_index_and_trade_dates(capsys, monkeypatch) -> None:
    history = _custom_history([0.001] * 63)
    win_dates = _window_dates(history)
    tz_idx = win_dates.tz_localize("UTC")
    net_return = pd.Series([0.001] * 63, index=tz_idx)
    trade_log = _trades([(tz_idx[5], "t1", 0.1, 0.001)])
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "total trades in window: 1" in out
    assert "matched sessions: 63 of 63" in out


def test_main_unsorted_history_uses_trailing_sorted_window(
    capsys, monkeypatch
) -> None:
    history = _custom_history([0.001] * 70)
    win_dates = _window_dates(history)
    net_return = pd.Series([0.001] * 63, index=win_dates)
    trade_log = _trades([(win_dates[5], "t1", 0.1, 0.001)])
    calls = _monkeypatch(
        monkeypatch, list(reversed(history)), _FakeResult(net_return, trade_log)
    )
    assert trade_attr.main() == 0
    start_date, end_date, _warmup = calls[0]
    assert start_date == win_dates[0].strftime("%Y-%m-%d")
    assert end_date == (win_dates[-1] + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    assert "matched sessions: 63 of 63" in capsys.readouterr().out


def test_main_history_shorter_than_window(capsys, monkeypatch) -> None:
    history = _custom_history([0.002] * 10)
    dates = pd.DatetimeIndex([pd.Timestamp(r["date"]) for r in history])
    net_return = pd.Series([0.002] * 10, index=dates)
    trade_log = _trades([(dates[2], "t1", 0.1, 0.001)])
    calls = _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    start_date, end_date, _warmup = calls[0]
    assert start_date == dates[0].strftime("%Y-%m-%d")
    assert end_date == (dates[-1] + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    out = capsys.readouterr().out
    assert "matched sessions: 10 of 10" in out
    assert f"window: {dates[0].date()} .. {dates[-1].date()}" in out


def test_main_diagnostic_and_unique_value_output(capsys, monkeypatch) -> None:
    returns = [0.001] * 63
    history = _custom_history(returns)
    for i, rec in enumerate(history):
        rec["regime_exposure"] = [0.0, 0.5, 1.0][i % 3]
        rec["n_positions"] = [2, 4][i % 2]
        rec["vol_scale"] = 0.75 if i == 5 else 1.25
    win_dates = _window_dates(history)
    net_return = pd.Series(returns, index=win_dates)
    trade_log = _trades([(win_dates[5], "t1", 0.1, 0.001)])
    _monkeypatch(monkeypatch, history, _FakeResult(net_return, trade_log))
    assert trade_attr.main() == 0
    out = capsys.readouterr().out
    assert "replayed window net return: 0.063000  committed state: 0.063000" in out
    assert "max per-date abs diff: 0.000e+00" in out
    assert "overlay_warmup='full'" in out
    regime_line = next(
        line for line in out.splitlines() if line.startswith("regime_exposure unique")
    )
    positions_line = next(
        line for line in out.splitlines() if line.startswith("n_positions unique")
    )
    assert "0.0" in regime_line and "0.5" in regime_line and "1.0" in regime_line
    assert "2" in positions_line and "4" in positions_line
    # Per-date row carries the window's vol_scale for that date; index 5 of the
    # 63-row history is in-window with vol_scale 0.75.
    assert "0.7500" in out
    assert "(0.016x the window return)" in out
