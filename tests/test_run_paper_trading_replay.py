"""First regression tests for ``research/run_paper_trading_replay.py``.

Synthetic only: every seam ``main`` uses (``PaperTradingConfig``,
``fetch_universe``, ``PaperTradingState``, ``run_daily_paper_update``,
``generate_paper_report``) is monkeypatched, so no canonical cache/state is
read, no state file is written (``to_yaml`` is a recording fake), no
``data/raw`` is read, and no network call is made. These tests pin replay
mechanics only (weekday/date filtering, point-in-time slicing, per-day
save, summary math); they make no performance or alpha claim.
"""

from __future__ import annotations

from typing import ClassVar

import pandas as pd

from research import run_paper_trading_replay as mod


class _FakeConfig:
    history_start = "2024-01-01"
    universe: ClassVar[list[str]] = ["SPY"]
    report_path = "synthetic-report.md"

    @classmethod
    def from_paper_config_yaml(cls, path):
        cls.seen_path = path
        return cls()


class _FakeState:
    def __init__(self):
        self.last_run_date = None
        self.cumulative_dates = []
        self.cumulative_returns = []
        self.current_nav = 100000.0
        self.max_drawdown = 0.05
        self.saved_paths = []

    def to_yaml(self, path):
        self.saved_paths.append(path)


def _market_data() -> pd.DataFrame:
    # 2024-12-31 Tue (pre-replay), 2025-01-01 Wed, 2025-01-02 Thu,
    # 2025-01-04 Sat, 2025-01-05 Sun, 2025-01-06 Mon.
    idx = pd.to_datetime(
        ["2024-12-31", "2025-01-01", "2025-01-02", "2025-01-04", "2025-01-05", "2025-01-06"]
    )
    return pd.DataFrame({"SPY": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]}, index=idx)


def _install(monkeypatch, artifacts_by_day):
    """Monkeypatch all of main()'s seams; return recording dict."""
    rec = {"fetch": [], "slices": [], "report": [], "states": []}

    def fake_fetch(universe, start, end, force=False):
        rec["fetch"].append((list(universe), start, end, force))
        return _market_data()

    def fake_update(config, state, market_data=None):
        rec["slices"].append(market_data)
        day = len(rec["slices"])  # 1-based
        artifacts = artifacts_by_day.get(day, {})
        if artifacts:
            state.cumulative_dates.append(str(market_data.index.max().date()))
            state.cumulative_returns.append(0.01)
            state.current_nav = artifacts["nav"]
        return state, artifacts

    def fake_state():
        st = _FakeState()
        rec["states"].append(st)
        return st

    monkeypatch.setattr(mod, "PaperTradingConfig", _FakeConfig)
    monkeypatch.setattr(mod, "fetch_universe", fake_fetch)
    monkeypatch.setattr(mod, "PaperTradingState", fake_state)
    monkeypatch.setattr(mod, "run_daily_paper_update", fake_update)
    monkeypatch.setattr(
        mod, "generate_paper_report", lambda s, c: rec["report"].append((s, c))
    )
    return rec


def _art(day, nav):
    return {"nav": nav, "daily_return": 0.01, "max_drawdown": 0.02, "positions": {"SPY": 1.0, "QQQ": 0.0}}


def test_imported_seams_are_callable():
    assert callable(mod.fetch_universe)
    assert callable(mod.PaperTradingConfig.from_paper_config_yaml)
    assert callable(mod.run_daily_paper_update)
    assert callable(mod.generate_paper_report)


def test_main_replay_filters_weekdays_and_start_and_slices_point_in_time(monkeypatch, capsys):
    rec = _install(monkeypatch, {1: _art(1, 101000.0), 3: _art(3, 110000.0)})
    mod.main()
    out = capsys.readouterr().out

    # yfinance end is exclusive: main pins end_date=2026-11-30, force=False.
    assert rec["fetch"] == [(["SPY"], "2024-01-01", "2026-11-30", False)]
    # Only weekdays >= 2025-01-01 replay: 01-01, 01-02, 01-06 (Sat/Sun/pre dropped).
    assert "Replay period: 2025-01-01 to 2026-11-30 (3 trading days)" in out
    maxima = [str(s.index.max().date()) for s in rec["slices"]]
    assert maxima == ["2025-01-01", "2025-01-02", "2025-01-06"]
    # Point-in-time slice: no row after the target date is ever passed in.
    for target, sl in zip(maxima, rec["slices"]):
        assert sl.index.max() <= pd.Timestamp(target)
    # Day 2 returned no artifacts -> SKIPPED branch; day 1/3 NAV branch.
    assert "Day 1/3: 2025-01-01 | NAV=$101,000.00" in out
    assert "Day 2/3: 2025-01-02 | SKIPPED (idempotency or no data)" in out
    assert "Day 3/3: 2025-01-06 | NAV=$110,000.00" in out

    # Fresh state, saved after every day (crash recovery), report generated once.
    assert len(rec["states"]) == 1
    state = rec["states"][0]
    assert state.last_run_date is None
    assert len(state.saved_paths) == 3
    assert all(p.name == "paper_trading_state.yaml" for p in state.saved_paths)
    assert len(rec["report"]) == 1 and rec["report"][0][0] is state

    # Summary over the 2 recorded days: NAV 110000 vs 100000 base = +10%.
    assert "Track record length: 2 unique days" in out
    assert "Days tracked: 2" in out
    assert "Total Return: 10.00%" in out
    assert "Go/No-Go Gate (63 days): NOT YET REACHED" in out


def test_main_single_day_summary_degenerate_vol(monkeypatch, capsys):
    rec = _install(monkeypatch, {1: _art(1, 100000.0), 2: {}, 3: {}})
    mod.main()
    out = capsys.readouterr().out
    assert "Days tracked: 1" in out
    assert "Total Return: 0.00%" in out
    # days == 1 -> vol/sharpe forced to 0.0 (guard, no division blow-up).
    assert "Volatility (ann.): 0.0000%" in out or "Volatility (ann.): 0.00%" in out
    assert "Sharpe Ratio: 0.0000" in out
    assert len(rec["report"]) == 1


def test_main_no_recorded_returns_skips_summary(monkeypatch, capsys):
    rec = _install(monkeypatch, {})
    mod.main()
    out = capsys.readouterr().out
    assert "Track record length: 0 unique days" in out
    assert "=== SUMMARY ===" not in out
    # State still saved per day and report still generated.
    assert len(rec["states"][0].saved_paths) == 3
    assert len(rec["report"]) == 1
