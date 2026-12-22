"""Regression guard for research/run_cycle6.py.

That script is the incumbent Cycle-6 walk-forward + plateau validation of the
promoted SPY trend-filter candidate (226-day TSMOM + combined vol/dd overlay +
SPY 200d SMA filter). Its core overlay function ``_apply_overlay`` had no test
coverage at all, so a regression in its vol-targeting, drawdown-control, or
cost math could silently change the published candidate path. These tests pin,
on synthetic series only:

- ``_apply_overlay`` produces long-only weights (no negative weights)
- after the lookback warm-up, combined weights sum to 1.0 when realised vol is
  below the target (no scaling needed)
- during the warm-up (insufficient lookback history) exposure is zero
- ``lag_vol_estimate=True`` produces a lagged (shifted) exposure path vs the
  default same-session estimate
- drawdown control halves exposure once in drawdown
- costs reduce net returns relative to gross returns
- the pinned constants the published numbers depend on

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.run_cycle6 as cycle6


def _make_asset_ret(n: int = 200, seed: int = 42, vol: float = 0.005) -> pd.DataFrame:
    """Synthetic low-vol daily returns for 3 assets over n sessions."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    return pd.DataFrame(
        rng.normal(0.0005, vol, size=(n, 3)),
        index=dates,
        columns=["A", "B", "C"],
    )


def _equal_weights(index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame(1.0 / 3.0, index=index, columns=["A", "B", "C"])


# ---------------------------------------------------------------------------
# Pinned constants
# ---------------------------------------------------------------------------


def test_pinned_constants() -> None:
    assert cycle6.SPY_SMA_WINDOW == 200
    assert cycle6.LOOKBACK == 226
    assert cycle6.SKIP == 21
    assert cycle6.TOP_FRACTION == 0.5
    assert cycle6.VOL_TARGET == 0.10
    assert cycle6.DD_THRESHOLD == 0.15
    assert cycle6.VOL_TARGET_LOOKBACK == 63


# ---------------------------------------------------------------------------
# _apply_overlay core behaviour
# ---------------------------------------------------------------------------


def test_apply_overlay_long_only_no_negative_weights() -> None:
    asset_ret = _make_asset_ret()
    weights = _equal_weights(asset_ret.index)
    cw, _, _ = cycle6._apply_overlay(asset_ret, weights)
    assert (cw >= -1e-12).all().all(), "combined weights must be long-only"


def test_apply_overlay_weights_sum_to_one_after_warmup() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    cw, _, _ = cycle6._apply_overlay(asset_ret, weights)
    # After the 63-session lookback warm-up, realised vol is low enough that
    # vol targeting does not scale down (scale clipped at 1.0).
    row_sums = cw.sum(axis=1)
    invested = row_sums > 0
    assert invested.any()
    assert np.allclose(row_sums[invested], 1.0, atol=1e-9)


def test_apply_overlay_zero_exposure_during_warmup() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    cw, _, _ = cycle6._apply_overlay(asset_ret, weights)
    # First 62 sessions (indices 0-61): rolling std with lookback=63 needs 63
    # observations, so realised vol is NaN and exposure scale is 0. The first
    # non-NaN vol estimate lands at index 62 (the 63rd session).
    assert (cw.iloc[:62] == 0.0).all().all()
    assert (cw.iloc[62] != 0.0).any().any()


def test_apply_overlay_lagged_vol_differs_from_same_session() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    cw_default, _, _ = cycle6._apply_overlay(
        asset_ret, weights, lag_vol_estimate=False
    )
    cw_lagged, _, _ = cycle6._apply_overlay(
        asset_ret, weights, lag_vol_estimate=True
    )
    # Lagged estimate shifts the exposure path by one session; they must not be
    # bit-identical once past the warm-up.
    assert not cw_default.equals(cw_lagged)


def test_apply_overlay_drawdown_control_halves_exposure() -> None:
    # Construct a series with a sustained drawdown after warm-up.
    n = 200
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    # Large persistent negative returns after session 60 -> drawdown > 15% quickly
    asset_ret = pd.DataFrame(
        {
            "A": np.concatenate([np.zeros(60), -np.full(n - 60, 0.01)]),
            "B": np.concatenate([np.zeros(60), -np.full(n - 60, 0.01)]),
            "C": np.concatenate([np.zeros(60), -np.full(n - 60, 0.01)]),
        },
        index=dates,
    )
    weights = _equal_weights(asset_ret.index)
    cw, _, _ = cycle6._apply_overlay(asset_ret, weights, lag_vol_estimate=True)
    post_dd = cw.iloc[100:]
    # During drawdown, exposure should be halved (weights sum to 0.5, not 1.0)
    dd_sessions = post_dd.sum(axis=1) > 0
    assert dd_sessions.any()
    assert np.allclose(post_dd.loc[dd_sessions].sum(axis=1), 0.5, atol=1e-9)


def test_apply_overlay_costs_reduce_net_returns() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    cw, net_ret, _ = cycle6._apply_overlay(asset_ret, weights)
    # Gross portfolio return before costs
    gross = (cw * asset_ret).sum(axis=1)
    # Weight changes drive turnover costs
    weight_changes = cw.diff().abs().sum(axis=1).fillna(0.0)
    cost_per_unit = cycle6.COMMISSION_BPS + cycle6.SLIPPAGE_BPS
    expected_net = gross - weight_changes * cost_per_unit
    # Net returns should match gross minus costs (first row diff is NaN -> 0).
    pd.testing.assert_series_equal(
        net_ret.fillna(0.0), expected_net.fillna(0.0), rtol=1e-6, atol=1e-12
    )


def test_apply_overlay_returns_metrics_dict() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    _, _, metrics = cycle6._apply_overlay(asset_ret, weights)
    required_keys = {
        "sharpe_ratio", "annualized_return", "annualized_volatility",
        "max_drawdown", "trade_count", "avg_exposure",
    }
    assert required_keys.issubset(set(metrics.keys()))


# ---------------------------------------------------------------------------
# Edge cases for _apply_overlay
# ---------------------------------------------------------------------------


def test_apply_overlay_single_row_does_not_crash() -> None:
    asset_ret = _make_asset_ret(n=1, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    combined, net_ret, metrics = cycle6._apply_overlay(asset_ret, weights)
    assert len(combined) == 1
    assert len(net_ret) == 1
    assert set(metrics) >= {
        "sharpe_ratio", "annualized_return", "annualized_volatility",
        "max_drawdown", "trade_count", "avg_exposure",
    }


def test_apply_overlay_all_zero_returns_stable() -> None:
    n = 120
    dates = pd.date_range("2020-01-01", periods=n, freq="D")
    asset_ret = pd.DataFrame(0.0, index=dates, columns=["A", "B", "C"])
    weights = _equal_weights(asset_ret.index)
    combined, net_ret, metrics = cycle6._apply_overlay(asset_ret, weights)
    assert len(combined) == n
    assert net_ret.notna().all()
    assert np.isfinite(metrics["sharpe_ratio"])


def test_apply_overlay_high_vol_target_means_no_vol_scaling() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    combined, _, _ = cycle6._apply_overlay(
        asset_ret, weights, vol_target=1.0, dd_threshold=1.0,
    )
    # With a huge vol target and a drawdown threshold that never fires, the
    # combined scale is 1.0 once a vol estimate exists (lookback 63 -> first
    # non-zero scale at session 62); sessions 0-61 are zeroed for insufficient
    # history (NaN/insufficient returns at session 0).
    assert (combined.iloc[:62] == 0.0).all().all()
    assert (combined.iloc[62:] != 0.0).any().any()
    pd.testing.assert_frame_equal(combined.iloc[62:], weights.iloc[62:])


def test_apply_overlay_lag_regime_exposure_shifts_first_row_to_zero() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    exposure = pd.Series(1.0, index=asset_ret.index)
    combined, _, _ = cycle6._apply_overlay(
        asset_ret, weights, exposure_factor=exposure, lag_regime_exposure=True,
    )
    assert (combined.iloc[0] == 0.0).all()
    assert (combined.iloc[1:] != 0.0).any().any()


def test_apply_overlay_zero_cost_matches_gross_return() -> None:
    asset_ret = _make_asset_ret(n=200, vol=0.005)
    weights = _equal_weights(asset_ret.index)
    combined, net_free, _ = cycle6._apply_overlay(
        asset_ret, weights, commission_bps=0.0, slippage_bps=0.0,
    )
    gross = (combined * asset_ret).sum(axis=1)
    pd.testing.assert_series_equal(net_free.fillna(0.0), gross.fillna(0.0))

    _, net_default, _ = cycle6._apply_overlay(asset_ret, weights)
    weight_changes = combined.diff().abs().sum(axis=1).fillna(0.0)
    cost_per_trade = cycle6.COMMISSION_BPS + cycle6.SLIPPAGE_BPS
    expected = gross - weight_changes * cost_per_trade
    pd.testing.assert_series_equal(
        net_default.fillna(0.0), expected.fillna(0.0), rtol=1e-6, atol=1e-12
    )


# ---------------------------------------------------------------------------
# _utc helper
# ---------------------------------------------------------------------------


def test_utc_returns_utc_timestamp() -> None:
    ts = cycle6._utc("2020-01-01")
    assert isinstance(ts, pd.Timestamp)
    assert ts.tz is not None
    assert str(ts.tz) == "UTC"


# ---------------------------------------------------------------------------
# _git_hash and _today helpers
# ---------------------------------------------------------------------------


def test_git_hash_returns_short_hash_or_unknown() -> None:
    h = cycle6._git_hash()
    assert h == "unknown" or re.fullmatch(r"[0-9a-f]{7,40}", h) is not None


def test_today_returns_iso_date_string() -> None:
    today = cycle6._today()
    assert isinstance(today, str)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", today) is not None
    datetime.strptime(today, "%Y-%m-%d")


def test_pinned_sma_windows() -> None:
    assert cycle6.SMA_WINDOWS == [150, 175, 200, 226, 250, 277]
