"""Regression guard for research/rolling_63d_rolloff_projection.py.

That script is the read-only Cycle-863 projection cited by
``rolling_63d_rolloff_001`` and ``sample_definition_hygiene_001`` as showing
mechanically how the trailing-63d Sharpe promotion gate (>= 0.9) rolls
forward under flat / record-mean continuation, including the mean daily
return required to reach Sharpe 0.9 at each window's own dispersion. It had
no test coverage at all, so a regression in its required-mean formula, its
63-session window slicing, or its gate verdict could silently rewrite the
published roll-off path those reports quote. These tests pin, on synthetic
series only:

- ``required_mean_to_reach_sharpe`` closed form and its fail-closed ``inf``
  on non-positive / non-finite dispersion;
- ``compute_window`` window statistics (mean, std ddof=1, canonical Sharpe,
  required mean, gate verdict) and the empty-input degenerate case;
- ``project_path`` roll-forward contract (length, indices, tail window
  wholly made of the assumed future return after 63 steps) and that the
  caller's base array is not mutated;
- the pinned constants the published numbers depend on.

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import rolling_63d_rolloff_projection as rolloff
from src.evaluation.sharpe import sharpe_ratio


def _base(n: int = 120) -> np.ndarray:
    return np.array([0.01, -0.005, 0.02] * (n // 3), dtype=float)


def test_required_mean_matches_closed_form() -> None:
    std = 0.01
    expected = rolloff.TARGET_SHARPE * std / math.sqrt(rolloff.ANNUAL)
    assert rolloff.required_mean_to_reach_sharpe(0.9, std) == pytest.approx(
        expected, rel=1e-12
    )


@pytest.mark.parametrize("std", [0.0, -0.1, float("nan"), float("inf")])
def test_required_mean_fails_closed_on_degenerate_std(std: float) -> None:
    assert rolloff.required_mean_to_reach_sharpe(0.9, std) == float("inf")


def test_compute_window_statistics_and_gate_identity() -> None:
    base = _base()
    stats = rolloff.compute_window(base)
    window = base[-rolloff.WINDOW:]
    assert stats.mean_daily == pytest.approx(float(window.mean()), rel=1e-12)
    assert stats.std_daily == pytest.approx(
        float(window.std(ddof=1)), rel=1e-12
    )
    assert stats.sharpe_canonical == pytest.approx(
        float(sharpe_ratio(window)), rel=1e-12
    )
    # Canonical identity: sharpe = mean * sqrt(ANNUAL) / std (rf=0, ddof=1).
    assert stats.sharpe_canonical == pytest.approx(
        stats.mean_daily * math.sqrt(rolloff.ANNUAL) / stats.std_daily, rel=1e-12
    )
    assert float(stats.mean_required) == pytest.approx(
        rolloff.TARGET_SHARPE * stats.std_daily / math.sqrt(rolloff.ANNUAL),
        rel=1e-12,
    )
    assert stats.passes_gate == (stats.sharpe_canonical >= rolloff.TARGET_SHARPE)
    # With positive dispersion, passing the gate is exactly meeting the
    # required mean.
    assert stats.passes_gate == (stats.mean_daily >= float(stats.mean_required))


def test_compute_window_empty_input_is_degenerate_false() -> None:
    stats = rolloff.compute_window(np.array([], dtype=float))
    assert stats.mean_daily == 0.0
    assert stats.std_daily == 0.0
    assert stats.sharpe_canonical == 0.0
    assert stats.passes_gate is False
    assert float(stats.mean_required) == float("inf")


def test_project_path_flat_rolloff_expires_base_window() -> None:
    base = _base()
    snapshot = base.copy()
    path = rolloff.project_path(base, future_mean=0.0, horizon=rolloff.WINDOW)
    assert np.array_equal(base, snapshot)  # caller's array not mutated
    assert len(path) == rolloff.WINDOW
    # Indices track the extended series; each window spans WINDOW sessions.
    for i, stats in enumerate(path, start=1):
        assert stats.end_idx == len(base) + i - 1
        assert stats.start_idx == stats.end_idx - (rolloff.WINDOW - 1)
    # After WINDOW flat steps the whole window is the assumed 0.0 return:
    # the degenerate zero-dispersion limit documented in the report.
    tail = path[-1]
    assert tail.mean_daily == 0.0
    assert tail.std_daily == 0.0
    assert tail.sharpe_canonical == 0.0
    assert tail.passes_gate is False
    assert float(tail.mean_required) == float("inf")


def test_project_path_record_mean_tail_is_constant_window() -> None:
    base = _base()
    future = 0.00066578
    path = rolloff.project_path(base, future_mean=future, horizon=rolloff.WINDOW)
    tail = path[-1]
    assert tail.mean_daily == pytest.approx(future, rel=1e-12)
    # A constant nonzero window has (numerically) zero dispersion, so the
    # canonical Sharpe blows up and the required mean collapses to ~0; the
    # report flags this +63 row as the degenerate limit, not a real signal.
    assert tail.std_daily == pytest.approx(0.0, abs=1e-18)
    assert float(tail.mean_required) == pytest.approx(0.0, abs=1e-18)
    assert tail.passes_gate is True


def test_pinned_constants() -> None:
    # Published Cycle-863 roll-off numbers depend on these exact values; a
    # silent change rewrites history without any code error.
    assert rolloff.WINDOW == 63
    assert rolloff.ANNUAL == 252
    assert rolloff.TARGET_SHARPE == 0.9


def test_state_path_windowstats_contract_and_immutability() -> None:
    assert rolloff.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert rolloff.WindowStats._fields == (
        "start_idx",
        "end_idx",
        "start_date",
        "end_date",
        "mean_daily",
        "std_daily",
        "sharpe_canonical",
        "passes_gate",
        "mean_required",
    )
    stats = rolloff.compute_window(_base())
    # compute_window leaves placeholder indices/dates for the caller.
    assert (stats.start_idx, stats.end_idx) == (-1, -1)
    assert stats.start_date is None and stats.end_date is None
    with pytest.raises(AttributeError):
        stats.mean_daily = 1.0  # type: ignore[misc]


def test_load_committed_rets_tmp_roundtrip_dates_always_empty(
    tmp_path, monkeypatch
) -> None:
    state = tmp_path / "paper_trading_state.yaml"
    state.write_text(
        "cumulative_returns:\n- 0.01\n- -0.01\n- 0.02\nlast_run_date: 2026-01-01\n"
    )
    monkeypatch.setattr(rolloff, "STATE_PATH", state)
    rets, dates = rolloff.load_committed_rets()
    assert np.array_equal(rets, np.array([0.01, -0.01, 0.02]))
    # The date-reconstruction branch is a documented no-op (pass).
    assert dates == []


def test_load_committed_rets_missing_key_and_string_coercion(
    tmp_path, monkeypatch
) -> None:
    state = tmp_path / "state.yaml"
    monkeypatch.setattr(rolloff, "STATE_PATH", state)
    state.write_text("last_run_date: 2026-01-01\n")
    rets, _ = rolloff.load_committed_rets()
    assert len(rets) == 0
    state.write_text("cumulative_returns:\n- '0.01'\n- '-0.005'\n- 0.02\n")
    rets, _ = rolloff.load_committed_rets()
    assert np.array_equal(rets, np.array([0.01, -0.005, 0.02]))


def test_required_mean_scaling_and_signed_targets() -> None:
    std = 0.01
    base_req = rolloff.TARGET_SHARPE * std / math.sqrt(rolloff.ANNUAL)
    assert rolloff.required_mean_to_reach_sharpe(0.0, std) == 0.0
    assert rolloff.required_mean_to_reach_sharpe(-0.9, std) == pytest.approx(
        -base_req, rel=1e-12
    )
    assert rolloff.required_mean_to_reach_sharpe(0.9, 2 * std) == pytest.approx(
        2 * base_req, rel=1e-12
    )
    assert (
        rolloff.required_mean_to_reach_sharpe(0.9, 0.02)
        > rolloff.required_mean_to_reach_sharpe(0.9, 0.01)
        > rolloff.required_mean_to_reach_sharpe(0.9, 0.005)
    )


def test_compute_window_short_input_uses_whole_input() -> None:
    short = np.array([0.01, -0.005, 0.02])
    stats = rolloff.compute_window(short)
    assert stats.mean_daily == pytest.approx(float(short.mean()), rel=1e-12)
    assert stats.std_daily == pytest.approx(float(short.std(ddof=1)), rel=1e-12)
    assert stats.sharpe_canonical == pytest.approx(
        float(sharpe_ratio(short)), rel=1e-12
    )
    # Length-1 and constant length-2 inputs are zero-dispersion degenerate.
    for degenerate in (np.array([0.01]), np.array([0.01, 0.01])):
        s = rolloff.compute_window(degenerate)
        assert s.std_daily == 0.0
        assert s.sharpe_canonical == 0.0
        assert s.passes_gate is False
        assert float(s.mean_required) == float("inf")


def test_compute_window_negative_mean_fails_gate() -> None:
    stats = rolloff.compute_window(np.array([-0.01, -0.02, -0.015]))
    assert stats.mean_daily == pytest.approx(-0.015, rel=1e-12)
    assert stats.sharpe_canonical < 0.0
    assert float(stats.mean_required) > 0.0
    assert stats.passes_gate is False
    assert stats.mean_daily < float(stats.mean_required)


def test_compute_window_slices_to_last_63_only() -> None:
    last63 = _base(120)[-63:]
    widened = np.concatenate([np.full(7, 1.0), last63])
    stats = rolloff.compute_window(widened)
    ref = rolloff.compute_window(last63)
    assert stats.mean_daily == pytest.approx(ref.mean_daily, rel=1e-12)
    assert stats.std_daily == pytest.approx(ref.std_daily, rel=1e-12)
    assert stats.sharpe_canonical == pytest.approx(
        ref.sharpe_canonical, rel=1e-12
    )
    assert float(stats.mean_required) == pytest.approx(
        float(ref.mean_required), rel=1e-12
    )
    assert stats.passes_gate == ref.passes_gate


def test_project_path_zero_and_negative_horizon_empty() -> None:
    base = _base(30)
    snapshot = base.copy()
    assert rolloff.project_path(base, future_mean=0.001, horizon=0) == []
    assert rolloff.project_path(base, future_mean=0.001, horizon=-3) == []
    assert np.array_equal(base, snapshot)


def test_project_path_intermediate_steps_match_brute_force() -> None:
    base = _base()
    future = 0.00123
    path = rolloff.project_path(base, future_mean=future, horizon=10)
    assert isinstance(path, list) and len(path) == 10
    extended = base.copy()
    for i, stats in enumerate(path, start=1):
        extended = np.concatenate([extended, [future]])
        window = extended[-rolloff.WINDOW:]
        assert stats.end_idx == len(base) + i - 1
        assert stats.start_idx == stats.end_idx - (rolloff.WINDOW - 1)
        assert stats.start_date is None and stats.end_date is None
        assert stats.mean_daily == pytest.approx(float(window.mean()), rel=1e-12)
        assert stats.std_daily == pytest.approx(
            float(window.std(ddof=1)), rel=1e-12
        )
        assert stats.sharpe_canonical == pytest.approx(
            float(sharpe_ratio(window)), rel=1e-12
        )
        assert float(stats.mean_required) == pytest.approx(
            rolloff.TARGET_SHARPE * float(window.std(ddof=1)) / math.sqrt(252),
            rel=1e-12,
        )
        assert stats.passes_gate == (stats.sharpe_canonical >= rolloff.TARGET_SHARPE)


def test_project_path_short_and_empty_base_window_growth() -> None:
    base = np.array([0.01, -0.01, 0.02, 0.0, 0.01])
    path = rolloff.project_path(base, future_mean=0.003, horizon=3)
    extended = base.copy()
    for i, stats in enumerate(path, start=1):
        extended = np.concatenate([extended, [0.003]])
        # Window has not reached 63 rows yet: it spans the whole extension,
        # so start_idx goes negative (len(extended) - WINDOW).
        assert stats.end_idx == 5 + i - 1
        assert stats.start_idx == len(extended) - rolloff.WINDOW
        assert stats.mean_daily == pytest.approx(float(extended.mean()), rel=1e-12)
    empty_path = rolloff.project_path(
        np.array([], dtype=float), future_mean=0.001, horizon=2
    )
    assert [s.end_idx for s in empty_path] == [0, 1]
    assert [s.start_idx for s in empty_path] == [-62, -61]
    for s in empty_path:
        assert s.mean_daily == pytest.approx(0.001, rel=1e-12)
        assert s.std_daily == 0.0
        assert s.passes_gate is False
        assert float(s.mean_required) == float("inf")


def test_main_empty_record_never_reaches(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        rolloff, "load_committed_rets", lambda: (np.array([], dtype=float), [])
    )
    rolloff.main()
    out = capsys.readouterr().out
    assert "Committed record: 0 sessions" in out
    assert "Record mean daily net return: 0.00000000" in out
    assert "Canonical trailing 63d Sharpe (last window): nan" in out
    assert "Last window" not in out
    assert "First time >= 0.9 under flat: NEVER within 63 sessions" in out
    assert "First time >= 0.9 under record-average: NEVER within 63 sessions" in out
    assert "=== End of projection ===" in out


def test_main_short_record_skips_last_window(monkeypatch, capsys) -> None:
    short = np.array([0.01, -0.005, 0.02])
    monkeypatch.setattr(rolloff, "load_committed_rets", lambda: (short, []))
    rolloff.main()
    out = capsys.readouterr().out
    assert "Committed record: 3 sessions" in out
    assert "Canonical trailing 63d Sharpe (last window): nan" in out
    assert "Last window" not in out
    assert "--- Assumption (a): FLAT ---" in out
    assert "--- Assumption (b): RECORD-AVERAGE ---" in out
    assert "--- PSR note (from Cycle 862 numbers) ---" in out


def test_main_negative_never_reaches_and_positive_first_reach(
    monkeypatch, capsys
) -> None:
    negative = np.array([-0.01, 0.005, -0.02] * 30)
    monkeypatch.setattr(rolloff, "load_committed_rets", lambda: (negative, []))
    rolloff.main()
    out = capsys.readouterr().out
    assert "Committed record: 90 sessions" in out
    assert "Last window (sessions 27..89, 63 sessions total):" in out
    assert "First time >= 0.9 under flat: NEVER within 63 sessions" in out
    assert "First time >= 0.9 under record-average: NEVER within 63 sessions" in out

    monkeypatch.setattr(rolloff, "load_committed_rets", lambda: (_base(), []))
    rolloff.main()
    out = capsys.readouterr().out
    assert "Committed record: 120 sessions" in out
    assert "Last window (sessions 57..119, 63 sessions total):" in out
    assert "First time >= 0.9 under flat: at +1 sessions" in out
    assert "First time >= 0.9 under record-average: at +1 sessions" in out
