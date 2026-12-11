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
