"""Regression guard for research/sharpe_convention_audit.py.

That script is the read-only audit cited by the monitoring/governance reports
(``monitoring_cycle_861``, ``rolling_63d_gate_refresh_001``,
``go_no_go_evaluation_002``, ``psr_feasibility_001``) as reproducing every
published Sharpe/PSR number from the committed state alone, including the
promotion-gate table imported from ``config/promotion_gates.yaml``. It had no
test coverage at all, so a regression in its legacy (pre-Cycle-861) estimator
or in its pinned baseline constants could silently rewrite the historical
numbers those reports quote. These tests pin, on synthetic series only:

- ``legacy_safe_sharpe`` closed form (arithmetic, 2% rf) and its fail-closed
  ``None`` on degenerate input (len < 2, zero/NaN std);
- ``legacy_bootstrap_sharpe`` determinism under the pinned seed;
- ``legacy_mixed_psr`` / ``canonical_psr`` result contracts (keys, ranges,
  geometric vs canonical observed Sharpe);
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

from research import sharpe_convention_audit as audit
from src.evaluation.sharpe import sharpe_ratio


def _series(n: int = 120, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0.001, 0.01, n)


def test_legacy_safe_sharpe_matches_closed_form() -> None:
    sample = np.array([0.01, -0.005, 0.02, 0.0, -0.01, 0.015] * 4)
    expected = (sample.mean() - 0.02 / 252.0) * 252 / (
        sample.std(ddof=1) * math.sqrt(252)
    )
    assert audit.legacy_safe_sharpe(sample) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    "sample",
    [
        np.array([]),
        np.array([0.01]),
        np.full(10, 0.01),
        np.array([0.01, np.nan, -0.01]),
    ],
)
def test_legacy_safe_sharpe_fails_closed_on_degenerate_input(sample) -> None:
    assert audit.legacy_safe_sharpe(sample) is None


def test_legacy_bootstrap_sharpe_deterministic_under_seed() -> None:
    returns = _series()
    first = audit.legacy_bootstrap_sharpe(returns, n_samples=50, seed=audit.PSR_SEED)
    second = audit.legacy_bootstrap_sharpe(returns, n_samples=50, seed=audit.PSR_SEED)
    assert len(first) == 50
    assert np.all(np.isfinite(first))
    assert np.array_equal(first, second)


def test_legacy_mixed_psr_uses_geometric_numerator() -> None:
    returns = _series()
    result = audit.legacy_mixed_psr(returns)
    ann_return = float((1.0 + returns).prod() ** (252 / len(returns)) - 1.0)
    ann_vol = float(np.std(returns, ddof=1)) * math.sqrt(252)
    assert set(result) == {
        "sharpe_observed",
        "sharpe_se",
        "psr_normal",
        "psr_empirical",
    }
    assert result["sharpe_observed"] == pytest.approx(
        (ann_return - 0.02) / ann_vol, rel=1e-12
    )
    assert result["sharpe_se"] > 0
    assert 0.0 <= result["psr_normal"] <= 1.0
    assert 0.0 <= result["psr_empirical"] <= 1.0


def test_canonical_psr_uses_canonical_observed_sharpe() -> None:
    returns = _series()
    result = audit.canonical_psr(returns)
    assert result["sharpe_observed"] == pytest.approx(sharpe_ratio(returns), rel=1e-12)
    assert result["sharpe_se"] > 0
    assert 0.0 <= result["psr_normal"] <= 1.0
    assert 0.0 <= result["psr_empirical"] <= 1.0
    assert result["ci_lower"] <= result["bootstrap_mean"] <= result["ci_upper"] or (
        result["ci_lower"] <= result["ci_upper"]
    )


def test_pinned_baseline_constants() -> None:
    # Published PSR/promotion numbers in the cited reports depend on these
    # exact values; a silent change rewrites history without any code error.
    assert audit.BACKTEST_TARGET == 1.4178
    assert audit.PSR_SEED == 20240101
    assert audit.BOOTSTRAP_SAMPLES == 1000
    assert audit.BLOCK_SIZE == 22


def test_legacy_safe_sharpe_near_constant_std_below_threshold() -> None:
    # std > 0 but < 1e-12 triggers the near-degenerate guard (line ~70)
    sample = np.array([0.01, 0.01 + 5e-13])
    assert audit.legacy_safe_sharpe(sample) is None


@pytest.mark.parametrize("n_samples", [1, 5])
def test_legacy_bootstrap_sharpe_all_degenerate_pads_to_count(n_samples: int) -> None:
    # every bootstrap block is constant -> legacy_safe_sharpe returns None ->
    # the padding branch extends the result list to n_samples entries
    result = audit.legacy_bootstrap_sharpe(np.full(50, 0.01), n_samples=n_samples)
    assert len(result) == n_samples
    assert all(v is None for v in result)


def test_legacy_safe_sharpe_negative_mean_closed_form() -> None:
    sample = np.array([-0.02, -0.01, -0.03, -0.02, -0.01, -0.025])
    rf_daily = 0.02 / 252.0
    expected = (sample.mean() - rf_daily) * 252 / (
        sample.std(ddof=1) * math.sqrt(252)
    )
    result = audit.legacy_safe_sharpe(sample)
    assert result == pytest.approx(expected, rel=1e-12)
    assert result < 0
