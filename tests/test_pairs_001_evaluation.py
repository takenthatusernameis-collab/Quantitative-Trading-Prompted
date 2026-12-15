"""Cycle 936: the frozen ``pairs_001`` evaluation tests."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.pairs_001_evaluation import (
    CORRECTION_NOTICE,
    FREEZE_COMMIT,
    FROZEN,
    MEASURED_GROSS_SCALE_PCT_PER_YEAR,
    EvaluationError,
    build_one_pair_weights,
    build_payload,
    cointegration_per_pair,
    load_frozen_config,
    path_returns_pair,
    render_experiment,
    render_report,
    run_checks,
    verdict,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(REPO_ROOT)): _sha256(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture(scope="module")
def payload() -> dict:
    return build_payload()


def test_frozen_config_reasserted():
    cfg = load_frozen_config()
    assert cfg["lookback_sessions"] == 126
    assert cfg["z_entry"] == 1.0
    assert tuple(tuple(p) for p in cfg["pairs"]) == tuple(tuple(p) for p in FROZEN["pairs"])
    assert cfg["total_round_trip_bps"] == 3.0
    assert cfg["borrow_bps_per_unit_short_notional_per_rebalance"] == 25.0


def test_post_freeze_drift_fails_closed(monkeypatch):
    import research.pairs_001_evaluation as mod

    original = dict(mod.FROZEN)
    monkeypatch.setitem(mod.FROZEN, "z_entry", 2.0)
    try:
        with pytest.raises(EvaluationError):
            build_payload()
    finally:
        mod.FROZEN.clear()
        mod.FROZEN.update(original)


def test_borrow_charged(payload):
    # Borrow charged on short notional only per pre-registered assumption
    assert payload["evaluation"]["realized_borrow_drag_per_year"] > 0


def test_verdict_follows_frozen_conditions(payload):
    v = verdict(payload)
    assert v["label"].startswith("Rejected/Failed")
    assert "i" in v["fired"]


def test_determinism_two_runs(payload):
    p2 = build_payload()
    assert payload["evaluation"]["wf_mean_oos_sharpe"] == p2["evaluation"]["wf_mean_oos_sharpe"]
    assert payload["verdict"]["label"] == p2["verdict"]["label"]
    assert payload["verdict"]["fired"] == p2["verdict"]["fired"]


def test_data_and_config_unchanged(payload):
    assert payload["data_unchanged"] is True
    assert payload["config_unchanged"] is True


def test_the_reported_turnover_drag_applies_the_cost_rate_once(payload):
    """The reported drag must equal turnover x the committed 3.0 bp rate.

    The Cycle-940 erratum found that the published drag applied the cost rate a
    second time to a series that already carried it (0.0006%/yr published against
    the 2.0607%/yr implied by the record's own turnover figure). See
    ``research/experiments/pairs_001_evaluation_erratum_001.md``.
    """
    ev = payload["evaluation"]
    cost_per_unit = 3.0 / 10_000.0
    implied = ev["realized_turnover_per_year"] * cost_per_unit
    drag = ev["realized_turnover_cost_per_year"]
    assert implied > 0
    assert abs(drag / implied - 1.0) < 0.10
    # the defective value was three orders of magnitude too small
    assert drag > 100.0 * implied * cost_per_unit


def test_the_cost_series_already_carries_the_cost_rate():
    """``path_returns_pair`` returns a cost series, not a turnover series."""
    import numpy as np
    import pandas as pd

    from research.pairs_001_evaluation import path_returns_pair

    index = pd.date_range("2020-01-01", periods=6, freq="B", tz="UTC")
    close = pd.DataFrame({"A": 100.0 + np.arange(6), "B": 50.0 + np.arange(6)}, index=index)
    weights = pd.DataFrame(
        {"A": [0.0, 0.5, 0.5, 0.0, 0.0, 0.5], "B": [-0.0, -0.5, -0.5, 0.0, 0.0, -0.5]},
        index=index,
    )
    cost_per_unit = 3.0 / 10_000.0
    _net, turnover, _borrow = path_returns_pair(
        close, index, weights, cost_per_unit, 25.0, 0.5, [], []
    )
    weight_changes = weights.diff().abs().sum(axis=1).fillna(0.0)
    assert turnover.sum() == pytest.approx(weight_changes.sum() * cost_per_unit)


def test_the_gross_excess_before_any_cost_is_published(payload):
    ev = payload["evaluation"]
    assert ev["gross_excess_annualized"] > ev["net_excess_before_borrow_annualized"]
    assert ev["gross_excess_annualized"] - ev["realized_turnover_cost_per_year"] == pytest.approx(
        ev["net_excess_before_borrow_annualized"], abs=1e-9
    )
    record = (REPO_ROOT / "research" / "experiments" / "pairs_001_evaluation.md").read_text()
    assert "Gross excess (before any cost) annualized" in record
    assert "Excess net of the turnover cost, before borrow, annualized" in record


def test_the_net_excess_and_the_verdict_are_unchanged_by_the_correction(payload):
    """The correction touched the reported drag only."""
    ev = payload["evaluation"]
    assert ev["wf_mean_oos_sharpe"] == pytest.approx(-0.829066502937328, abs=1e-9)
    assert ev["net_excess_annualized"] == pytest.approx(-0.13677385668139808, abs=1e-9)
    assert ev["excess_ci"]["ci_low"] == pytest.approx(-1.219160, abs=1e-6)
    assert ev["excess_ci"]["ci_high"] == pytest.approx(-0.467513, abs=1e-6)
    assert payload["verdict"]["label"].startswith("Rejected/Failed")
    assert sorted(payload["verdict"]["fired"]) == ["i", "iii", "iv"]


# --------------------------------------------------------------------------- #
# Synthetic pure-logic guards (no network, no cache, tmp/monkeypatch only).
# --------------------------------------------------------------------------- #

def test_fail_raises_evaluation_error():
    """The ``fail`` helper raises EvaluationError with the given message."""
    from research.pairs_001_evaluation import fail

    with pytest.raises(EvaluationError, match="test message"):
        fail("test message")


def test_load_frozen_config_missing_file(tmp_path: Path):
    """Missing config file raises EvaluationError."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "missing.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError, match="the frozen configuration is missing"):
            mod.load_frozen_config()


def test_load_frozen_config_missing_hypothesis(tmp_path: Path):
    """Missing hypothesis file raises EvaluationError."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "missing.md"):
        (tmp_path / "config.yaml").write_text("universe: [A, B]\npairs: [[A, B]]")
        with pytest.raises(EvaluationError, match="the frozen hypothesis is missing"):
            mod.load_frozen_config()


def test_load_frozen_config_empty_yaml_raises(tmp_path: Path):
    """Empty YAML yields EvaluationError (KeyError/TypeError/AttributeError wrapped)."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text("")
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError):
            mod.load_frozen_config()


def test_load_frozen_config_bad_yaml_raises(tmp_path: Path):
    """Invalid YAML raises yaml.YAMLError (load_frozen_config does not wrap it)."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text(": : :")
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(yaml.YAMLError):
            mod.load_frozen_config()


def test_load_frozen_config_scalar_yaml_raises(tmp_path: Path):
    """Scalar YAML raises AttributeError (config.get on a str; not wrapped)."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text("just a string")
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(AttributeError):
            mod.load_frozen_config()


def test_load_frozen_config_list_yaml_raises(tmp_path: Path):
    """List YAML raises AttributeError (config.get on a list; not wrapped)."""
    import research.pairs_001_evaluation as mod

    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text("- item1\n- item2")
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(AttributeError):
            mod.load_frozen_config()


def test_load_frozen_config_drift_detected(tmp_path: Path, monkeypatch):
    """A post-freeze edit of the config fails closed with a drift message."""
    import research.pairs_001_evaluation as mod

    # Write a config that differs from FROZEN in one value
    config_text = f"""
universe: {yaml.safe_dump(mod.FROZEN["universe"], default_flow_style=True).strip()}
pairs: {yaml.safe_dump([list(p) for p in mod.FROZEN["pairs"]], default_flow_style=True).strip()}
signal:
  type: cointegrated_pairs
  lookback_sessions: 126
  z_entry: 2.0  # differs from frozen 1.0
  leg_weight: 0.5
  rebalance_every_n_sessions: 5
  holding_horizon_sessions: 5
execution:
  signal_lag_days: 1
cost_model:
  commission_bps: 1.0
  slippage_bps: 2.0
  total_round_trip_bps: 3.0
  borrow_bps_per_unit_short_notional_per_rebalance: 25.0
  risk_free_rate_annual: 0.02
history_start: "1998-12-22"
history_end: "2026-10-08"
evaluation:
  walk_forward:
    train_years: 10.0
    test_months: 12.0
    step_months: 6.0
    purge_days: 21
    embargo_days: 21
  promotion_gates:
    wf_mean_oos_sharpe_min: 0.9
    positive_fold_rate_min: 0.5
    pooled_oos_trades_min: 100
  multiple_testing:
    total_configs: 1
    n_bootstrap: 2000
  cointegration:
    alpha: 0.05
risk_overlay:
  none: true
"""
    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text(config_text)
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError, match="has drifted from the pre-registered values"):
            mod.load_frozen_config()


def test_load_frozen_config_wrong_signal_type_fails(tmp_path: Path):
    """Signal type other than 'cointegrated_pairs' fails closed."""
    import research.pairs_001_evaluation as mod

    config_text = f"""
universe: {yaml.safe_dump(mod.FROZEN["universe"], default_flow_style=True).strip()}
pairs: {yaml.safe_dump([list(p) for p in mod.FROZEN["pairs"]], default_flow_style=True).strip()}
signal:
  type: momentum
  lookback_sessions: 126
  z_entry: 1.0
  leg_weight: 0.5
  rebalance_every_n_sessions: 5
  holding_horizon_sessions: 5
execution:
  signal_lag_days: 1
cost_model:
  commission_bps: 1.0
  slippage_bps: 2.0
  total_round_trip_bps: 3.0
  borrow_bps_per_unit_short_notional_per_rebalance: 25.0
  risk_free_rate_annual: 0.02
history_start: "1998-12-22"
history_end: "2026-10-08"
evaluation:
  walk_forward:
    train_years: 10.0
    test_months: 12.0
    step_months: 6.0
    purge_days: 21
    embargo_days: 21
  promotion_gates:
    wf_mean_oos_sharpe_min: 0.9
    positive_fold_rate_min: 0.5
    pooled_oos_trades_min: 100
  multiple_testing:
    total_configs: 1
    n_bootstrap: 2000
  cointegration:
    alpha: 0.05
risk_overlay:
  none: true
"""
    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text(config_text)
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError, match=r"signal_type='momentum'"):
            mod.load_frozen_config()


def test_load_frozen_config_risk_overlay_not_disabled_fails(tmp_path: Path):
    """Risk overlay not disabled fails closed."""
    import research.pairs_001_evaluation as mod

    config_text = f"""
universe: {yaml.safe_dump(mod.FROZEN["universe"], default_flow_style=True).strip()}
pairs: {yaml.safe_dump([list(p) for p in mod.FROZEN["pairs"]], default_flow_style=True).strip()}
signal:
  type: cointegrated_pairs
  lookback_sessions: 126
  z_entry: 1.0
  leg_weight: 0.5
  rebalance_every_n_sessions: 5
  holding_horizon_sessions: 5
execution:
  signal_lag_days: 1
cost_model:
  commission_bps: 1.0
  slippage_bps: 2.0
  total_round_trip_bps: 3.0
  borrow_bps_per_unit_short_notional_per_rebalance: 25.0
  risk_free_rate_annual: 0.02
history_start: "1998-12-22"
history_end: "2026-10-08"
evaluation:
  walk_forward:
    train_years: 10.0
    test_months: 12.0
    step_months: 6.0
    purge_days: 21
    embargo_days: 21
  promotion_gates:
    wf_mean_oos_sharpe_min: 0.9
    positive_fold_rate_min: 0.5
    pooled_oos_trades_min: 100
  multiple_testing:
    total_configs: 1
    bootstrap_seed: 20240101
    n_bootstrap: 2000
  cointegration:
    alpha: 0.05
risk_overlay:
  none: false
"""
    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text(config_text)
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError, match="does not disable the risk overlay"):
            mod.load_frozen_config()


def test_load_frozen_config_missing_borrow_assumption_fails(tmp_path: Path):
    """Missing borrow assumption fails closed."""
    import research.pairs_001_evaluation as mod

    config_text = f"""
universe: {yaml.safe_dump(mod.FROZEN["universe"], default_flow_style=True).strip()}
pairs: {yaml.safe_dump([list(p) for p in mod.FROZEN["pairs"]], default_flow_style=True).strip()}
signal:
  type: cointegrated_pairs
  lookback_sessions: 126
  z_entry: 1.0
  leg_weight: 0.5
  rebalance_every_n_sessions: 5
  holding_horizon_sessions: 5
execution:
  signal_lag_days: 1
cost_model:
  commission_bps: 1.0
  slippage_bps: 2.0
  total_round_trip_bps: 3.0
  risk_free_rate_annual: 0.02
history_start: "1998-12-22"
history_end: "2026-10-08"
evaluation:
  walk_forward:
    train_years: 10.0
    test_months: 12.0
    step_months: 6.0
    purge_days: 21
    embargo_days: 21
  promotion_gates:
    wf_mean_oos_sharpe_min: 0.9
    positive_fold_rate_min: 0.5
    pooled_oos_trades_min: 100
  multiple_testing:
    total_configs: 1
    n_bootstrap: 2000
  cointegration:
    alpha: 0.05
risk_overlay:
  none: true
"""
    with patch.object(mod, "CONFIG_PATH", tmp_path / "config.yaml"), \
         patch.object(mod, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md"):
        (tmp_path / "config.yaml").write_text(config_text)
        (tmp_path / "hypothesis.md").write_text("# hypothesis")
        with pytest.raises(EvaluationError, match=r"borrow_bps_per_unit_short_notional_per_rebalance=None"):
            mod.load_frozen_config()


def test_constants_pinned():
    """Module constants are frozen to their committed values."""
    assert MEASURED_GROSS_SCALE_PCT_PER_YEAR == 69.6626
    assert FREEZE_COMMIT == "fe17260"
    assert "weight frame was initialised to" in CORRECTION_NOTICE
    assert "0.0006%/yr" in CORRECTION_NOTICE
    assert "2.0607%/yr" in CORRECTION_NOTICE
    assert "8.7862%/yr" in CORRECTION_NOTICE
    assert "6.6497%/yr" in CORRECTION_NOTICE
    assert len(FROZEN["universe"]) == 9
    assert len(FROZEN["pairs"]) == 6
    assert FROZEN["signal_type"] == "cointegrated_pairs"
    assert FROZEN["lookback_sessions"] == 126
    assert FROZEN["z_entry"] == 1.0
    assert FROZEN["leg_weight"] == 0.5
    assert FROZEN["rebalance_every_n_sessions"] == 5
    assert FROZEN["holding_horizon_sessions"] == 5
    assert FROZEN["total_round_trip_bps"] == 3.0
    assert FROZEN["borrow_bps_per_unit_short_notional_per_rebalance"] == 25.0


def _synthetic_close_pair(a: str, b: str, n: int = 100, start: float = 100.0, step: float = 0.1) -> pd.DataFrame:
    """Create a synthetic close frame for two symbols with a cointegrated-like relationship."""
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    # B follows A with small noise, making them roughly cointegrated
    np.random.seed(42)
    prices_a = start + np.arange(n) * step + np.random.normal(0, 0.05, n)
    prices_b = start * 0.5 + np.arange(n) * step * 0.5 + np.random.normal(0, 0.03, n)
    return pd.DataFrame({a: prices_a, b: prices_b}, index=idx)


def test_build_one_pair_weights_basic():
    """Basic weight construction: entry when |z| >= 1, exit when |z| < 1."""
    close = _synthetic_close_pair("A", "B", n=50)
    weights, _z, formed, active = build_one_pair_weights(
        close, "A", "B", lookback=20, z_entry=1.0, leg_weight=0.5, every_n=5
    )
    # Weights should be a DataFrame with the same index as close
    assert isinstance(weights, pd.DataFrame)
    assert list(weights.columns) == ["A", "B"]
    assert len(weights) == len(close)
    # Formed dates should align with every_n rebalance schedule
    assert len(formed) == len(active)
    # All weights should be in {-0.5, 0.0, 0.5} after forward fill and shift
    unique_weights = set(np.unique(weights.values))
    assert unique_weights.issubset({-0.5, 0.0, 0.5})


def test_build_one_pair_weights_constant_spread_no_trades():
    """Flat prices (identical log-ratio every session) never trigger entry."""
    idx = pd.date_range("2020-01-01", periods=30, freq="B", tz="UTC")
    # Identical ratio each session -> rolling std 0 -> z is NaN -> no entry.
    # (Lockstep-trending prices are not used: their mathematically constant
    # log-ratio differs at ~1e-16 in floating point, giving spurious z.)
    close = pd.DataFrame({"A": 100.0, "B": 50.0}, index=idx)
    weights, z, _formed, active = build_one_pair_weights(
        close, "A", "B", lookback=10, z_entry=1.0, leg_weight=0.5, every_n=5
    )
    # All z-scores should be 0 (or NaN during warmup)
    valid_z = z.dropna()
    assert (valid_z == 0.0).all()
    # No active flags should be True
    assert not any(active)
    # All weights should be 0.0
    assert (weights.values == 0.0).all()


def test_build_one_pair_weights_exit_to_flat():
    """When a pair leaves the active set, weights go to 0.0 (not NaN)."""
    # Create a spread that starts wide (entry) then narrows (exit)
    idx = pd.date_range("2020-01-01", periods=40, freq="B", tz="UTC")
    # A/B ratio: first 20 sessions spread wide, then converges
    prices_a = np.concatenate([100 + np.arange(20) * 0.2, 100 + 20 * 0.2 + np.arange(20) * 0.01])
    prices_b = np.concatenate([50 + np.arange(20) * 0.05, 50 + 20 * 0.05 + np.arange(20) * 0.1])
    close = pd.DataFrame({"A": prices_a, "B": prices_b}, index=idx)
    weights, _z, formed, active = build_one_pair_weights(
        close, "A", "B", lookback=10, z_entry=1.0, leg_weight=0.5, every_n=5
    )
    # Check that we have both active and inactive periods
    assert any(active)  # some entries
    assert not all(active)  # some exits
    # At rebalance dates where active=False, weights should be exactly 0.0
    for date, act in zip(formed, active):
        if not act:
            assert weights.loc[date, "A"] == 0.0
            assert weights.loc[date, "B"] == 0.0


def test_build_one_pair_weights_signal_lag():
    """Signal formed at rebalance date t is effective from t+1 (shift by 1)."""
    close = _synthetic_close_pair("A", "B", n=30)
    weights, _z, _formed, active = build_one_pair_weights(
        close, "A", "B", lookback=10, z_entry=1.0, leg_weight=0.5, every_n=5
    )
    # The first rebalance date is close.index[0]
    first_rebalance = close.index[0]
    # Weight at first rebalance should be 0 (shifted from NaN -> 0)
    assert weights.loc[first_rebalance, "A"] == 0.0
    assert weights.loc[first_rebalance, "B"] == 0.0
    # Weight at session after first rebalance should match the signal
    second_session = close.index[1]
    if active[0]:  # if first signal was active
        assert weights.loc[second_session, "A"] != 0.0
        assert weights.loc[second_session, "B"] != 0.0


def test_path_returns_pair_basic():
    """Basic path returns: gross, turnover cost, borrow."""
    idx = pd.date_range("2020-01-01", periods=10, freq="B", tz="UTC")
    close = pd.DataFrame({"A": 100.0 + np.arange(10) * 0.1, "B": 50.0 + np.arange(10) * 0.05}, index=idx)
    # Simple weights: long A, short B from session 2 onwards
    weights = pd.DataFrame(
        {"A": [0.0, 0.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
         "B": [0.0, 0.0, -0.5, -0.5, -0.5, -0.5, -0.5, -0.5, -0.5, -0.5]},
        index=idx,
    )
    formed = [idx[2]]  # signal formed at session 2
    active = [True]
    cost_per_unit = 3.0 / 10_000.0
    borrow_bps = 25.0
    leg_weight = 0.5

    net, turnover, borrow = path_returns_pair(
        close, idx, weights, cost_per_unit, borrow_bps, leg_weight, formed, active
    )

    assert isinstance(net, pd.Series)
    assert isinstance(turnover, pd.Series)
    assert isinstance(borrow, pd.Series)
    assert len(net) == len(idx)
    # Turnover cost should be non-zero at the transition (session 2)
    assert turnover.iloc[2] > 0
    # Borrow should be charged at session 3 (one-session lag)
    assert borrow.iloc[3] > 0
    # Borrow charge = leg_weight * borrow_bps / 10000
    expected_borrow = leg_weight * borrow_bps / 10_000.0
    assert borrow.iloc[3] == pytest.approx(expected_borrow)


def test_path_returns_pair_no_borrow_when_inactive():
    """Borrow is not charged when the pair is inactive at rebalance."""
    idx = pd.date_range("2020-01-01", periods=10, freq="B", tz="UTC")
    close = pd.DataFrame({"A": 100.0 + np.arange(10) * 0.1, "B": 50.0 + np.arange(10) * 0.05}, index=idx)
    weights = pd.DataFrame(
        {"A": [0.0] * 10, "B": [0.0] * 10},
        index=idx,
    )
    formed = [idx[2]]
    active = [False]  # pair not active
    cost_per_unit = 3.0 / 10_000.0
    borrow_bps = 25.0
    leg_weight = 0.5

    _net, _turnover, borrow = path_returns_pair(
        close, idx, weights, cost_per_unit, borrow_bps, leg_weight, formed, active
    )

    # No borrow should be charged anywhere
    assert (borrow == 0.0).all()


def test_path_returns_pair_turnover_cost_formula():
    """Turnover cost = sum of absolute weight changes * cost_per_unit."""
    idx = pd.date_range("2020-01-01", periods=6, freq="B", tz="UTC")
    close = pd.DataFrame({"A": 100.0 + np.arange(6), "B": 50.0 + np.arange(6)}, index=idx)
    weights = pd.DataFrame(
        {"A": [0.0, 0.5, 0.5, 0.0, 0.0, 0.5], "B": [0.0, -0.5, -0.5, 0.0, 0.0, -0.5]},
        index=idx,
    )
    formed = []
    active = []
    cost_per_unit = 3.0 / 10_000.0
    borrow_bps = 25.0
    leg_weight = 0.5

    _net, turnover, _borrow = path_returns_pair(
        close, idx, weights, cost_per_unit, borrow_bps, leg_weight, formed, active
    )

    weight_changes = weights.diff().abs().sum(axis=1).fillna(0.0)
    expected_total = weight_changes.sum() * cost_per_unit
    assert turnover.sum() == pytest.approx(expected_total)


def test_cointegration_per_pair_synthetic():
    """Engle-Granger on synthetic cointegrated series."""
    idx = pd.date_range("2020-01-01", periods=500, freq="B", tz="UTC")
    np.random.seed(42)
    # Create cointegrated pair: B = 0.5*A + noise
    a = 100 + np.cumsum(np.random.normal(0, 0.5, 500))
    b = 50 + 0.5 * a + np.random.normal(0, 0.2, 500)
    close = pd.DataFrame({"A": a, "B": b}, index=idx)

    pairs = [("A", "B")]
    splits = [
        {"train_start": "2020-01-01", "train_end": "2021-06-01"},
        {"train_start": "2021-07-01", "train_end": "2022-01-01"},
    ]
    alpha = 0.05

    result = cointegration_per_pair(close, pairs, alpha, splits)

    assert "per_pair" in result
    assert "any_pair_failed" in result
    assert "alpha" in result
    assert result["alpha"] == alpha
    pair_key = "A/B"
    assert pair_key in result["per_pair"]
    pair_result = result["per_pair"][pair_key]
    assert pair_result["a"] == "A"
    assert pair_result["b"] == "B"
    assert pair_result["n_train_windows"] == 2
    # Cointegrated series should pass the test (p-value < 0.05)
    assert pair_result["cointegrated_all_windows"] is True
    assert pair_result["n_cointegrated"] == 2
    assert not result["any_pair_failed"]


def test_cointegration_per_pair_non_cointegrated():
    """Engle-Granger on independent random walks (not cointegrated)."""
    idx = pd.date_range("2020-01-01", periods=500, freq="B", tz="UTC")
    np.random.seed(123)
    # Two independent random walks
    a = 100 + np.cumsum(np.random.normal(0, 0.5, 500))
    b = 50 + np.cumsum(np.random.normal(0, 0.5, 500))
    close = pd.DataFrame({"A": a, "B": b}, index=idx)

    pairs = [("A", "B")]
    splits = [
        {"train_start": "2020-01-01", "train_end": "2021-06-01"},
    ]
    alpha = 0.05

    result = cointegration_per_pair(close, pairs, alpha, splits)

    pair_key = "A/B"
    pair_result = result["per_pair"][pair_key]
    # Independent walks should fail cointegration (p-value > 0.05)
    assert pair_result["cointegrated_all_windows"] is False
    assert pair_result["n_cointegrated"] == 0
    assert result["any_pair_failed"] is True


def test_cointegration_per_pair_empty_train_window():
    """Train window with insufficient data is skipped."""
    idx = pd.date_range("2020-01-01", periods=10, freq="B", tz="UTC")
    close = pd.DataFrame({"A": 100.0 + np.arange(10), "B": 50.0 + np.arange(10)}, index=idx)

    pairs = [("A", "B")]
    # Train window with only 1 session
    splits = [
        {"train_start": "2020-01-01", "train_end": "2020-01-01"},
    ]
    alpha = 0.05

    result = cointegration_per_pair(close, pairs, alpha, splits)

    pair_key = "A/B"
    pair_result = result["per_pair"][pair_key]
    assert pair_result["n_train_windows"] == 0
    assert np.isnan(pair_result["min_pvalue"])
    assert np.isnan(pair_result["max_pvalue"])


def test_verdict_all_conditions_pass():
    """Verdict returns 'Exploratory signal' when no conditions fire."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 1.0,
            "excess_ci": {"ci_low": 0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": False},
            "net_excess_annualized": 0.05,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert v["fired"] == []
    assert v["falsified"] is False
    assert v["label"].startswith("Exploratory signal")


def test_verdict_condition_i_fires():
    """Condition (i) fires when WF mean OOS Sharpe < 0.9."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 0.5,
            "excess_ci": {"ci_low": 0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": False},
            "net_excess_annualized": 0.05,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert "i" in v["fired"]
    assert v["falsified"] is True
    assert v["label"].startswith("Rejected/Failed")


def test_verdict_condition_ii_fires():
    """Condition (ii) fires when bootstrap CI includes zero."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 1.0,
            "excess_ci": {"ci_low": -0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": False},
            "net_excess_annualized": 0.05,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert "ii" in v["fired"]
    assert v["falsified"] is True


def test_verdict_condition_iii_fires():
    """Condition (iii) fires when any pair fails cointegration."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 1.0,
            "excess_ci": {"ci_low": 0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": True},
            "net_excess_annualized": 0.05,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert "iii" in v["fired"]
    assert v["falsified"] is True


def test_verdict_condition_iv_fires():
    """Condition (iv) fires when net excess after borrow <= 0."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 1.0,
            "excess_ci": {"ci_low": 0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": False},
            "net_excess_annualized": -0.01,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert "iv" in v["fired"]
    assert v["falsified"] is True


def test_verdict_multiple_conditions_fire():
    """Multiple conditions can fire simultaneously."""
    payload = {
        "evaluation": {
            "wf_mean_oos_sharpe": 0.5,
            "excess_ci": {"ci_low": -0.1, "ci_high": 0.5},
            "cointegration": {"any_pair_failed": True},
            "net_excess_annualized": -0.01,
        },
        "config": {
            "wf_mean_oos_sharpe_min": 0.9,
        },
        "verdict": {"fired": [], "falsified": False, "label": ""},
    }
    v = verdict(payload)
    assert set(v["fired"]) == {"i", "ii", "iii", "iv"}
    assert v["falsified"] is True


def test_render_experiment_contains_expected_sections():
    """render_experiment produces markdown with all expected sections."""
    payload = {
        "cycle": "936",
        "config": {
            "history_start": "1998-12-22",
            "history_end": "2026-10-08",
            "universe": ["XLB", "XLE", "XLF"],
            "pairs": [("XLP", "XLU"), ("XLF", "XLK")],
            "lookback_sessions": 126,
            "z_entry": 1.0,
            "leg_weight": 0.5,
            "rebalance_every_n_sessions": 5,
            "holding_horizon_sessions": 5,
            "signal_lag_days": 1,
            "commission_bps": 1.0,
            "slippage_bps": 2.0,
            "total_round_trip_bps": 3.0,
            "borrow_bps_per_unit_short_notional_per_rebalance": 25.0,
            "risk_free_rate_annual": 0.02,
            "train_years": 10.0,
            "test_months": 12.0,
            "step_months": 6.0,
            "purge_days": 21,
            "embargo_days": 21,
            "total_configs": 1,
            "coint_alpha": 0.05,
        },
        "sessions": 1000,
        "evaluation": {
            "n_folds": 2,
            "folds": [
                {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-12-31", "sessions": 250,
                 "test_sharpe": 0.5, "test_sharpe_backtest": 0.6, "excess_sharpe": 0.5, "test_trades": 50,
                 "ann_return": 0.05, "max_drawdown": -0.1},
                {"fold": 2, "test_start": "2021-01-01", "test_end": "2021-12-31", "sessions": 250,
                 "test_sharpe": -0.2, "test_sharpe_backtest": -0.1, "excess_sharpe": -0.2, "test_trades": 45,
                 "ann_return": -0.01, "max_drawdown": -0.08},
            ],
            "wf_mean_oos_sharpe": 0.15,
            "wf_median_oos_sharpe": 0.15,
            "wf_std_oos_sharpe": 0.49,
            "positive_fold_rate": 0.5,
            "pooled_oos_trades": 95,
            "excess_sharpe": 0.15,
            "excess_ci": {"block": 2, "draws": 2000, "seed": 20240101, "ci_low": -0.5, "ci_high": 0.8},
            "oos_sessions": 500,
            "absolute_oos_sharpe": 0.1,
            "absolute_oos_ann_return": 0.02,
            "dsr": {"dsr": 0.1, "probability": 0.46, "sr_observed": 0.15, "sharpe_se": 0.3, "n_configs": 1},
            "realized_turnover_per_year": 50.0,
            "realized_turnover_cost_per_year": 0.015,
            "realized_borrow_drag_per_year": 0.01,
            "realized_cost_drag_per_year": 0.025,
            "net_excess_annualized": -0.005,
            "gross_excess_annualized": 0.02,
            "net_excess_before_borrow_annualized": 0.005,
            "cointegration": {
                "any_pair_failed": False,
                "per_pair": {
                    "XLP/XLU": {"a": "XLP", "b": "XLU", "n_train_windows": 2, "n_cointegrated": 2,
                                "cointegrated_all_windows": True, "min_pvalue": 0.01, "max_pvalue": 0.03,
                                "alpha": 0.05},
                    "XLF/XLK": {"a": "XLF", "b": "XLK", "n_train_windows": 2, "n_cointegrated": 2,
                                "cointegrated_all_windows": True, "min_pvalue": 0.02, "max_pvalue": 0.04,
                                "alpha": 0.05},
                },
                "alpha": 0.05,
            },
            "n_pairs": 2,
        },
        "verdict": {
            "conditions": [
                {"id": "i", "text": "walk-forward mean OOS Sharpe (net, canonical) >= 0.9",
                 "value": 0.15, "threshold": 0.9, "fired": True},
                {"id": "ii", "text": "net excess over cash bootstrap 95% CI excludes zero",
                 "value": "[-0.500000, 0.800000]", "threshold": "excludes zero", "fired": True},
                {"id": "iii", "text": "cointegration of every pair holds on all training windows",
                 "value": "all pairs cointegrated in every training window", "threshold": "no pair fails", "fired": False},
                {"id": "iv", "text": "net excess survives the pre-registered borrow cost",
                 "value": -0.005, "threshold": "> 0", "fired": True},
            ],
            "fired": ["i", "ii", "iv"],
            "falsified": True,
            "label": "Rejected/Failed (a pre-registered falsification condition fired)",
        },
        "attribution": [
            {"pair": "XLP/XLU", "a": "XLP", "b": "XLU", "net_excess_annualized": -0.01,
             "turnover_cost_annualized": 0.01, "borrow_drag_annualized": 0.005, "sharpe": 0.1, "trades": 50},
            {"pair": "XLF/XLK", "a": "XLF", "b": "XLK", "net_excess_annualized": 0.0,
             "turnover_cost_annualized": 0.005, "borrow_drag_annualized": 0.005, "sharpe": 0.0, "trades": 45},
        ],
        "pairs": [("XLP", "XLU"), ("XLF", "XLK")],
    }
    report = render_experiment(payload)
    assert "Experiment: `pairs_001` evaluation" in report
    assert "Hypothesis reference" in report
    assert "Data used" in report
    assert "Configuration (frozen)" in report
    assert "Number of trials" in report
    assert "Results" in report
    assert "Walk-forward folds" in report
    assert "Gate statistics" in report
    assert "Per-pair attribution" in report
    assert "Cost model and the implied hurdle" in report
    assert "Cointegration test" in report
    assert "Falsification condition" in report
    assert "Decision" in report
    assert "Reproduction commands" in report
    assert "FIRED" in report  # conditions that fired
    assert "fe17260" in report  # freeze commit


def test_render_report_contains_expected_sections():
    """render_report produces markdown with all expected sections."""
    payload = {
        "cycle": "936",
        "config": {
            "history_start": "1998-12-22",
            "history_end": "2026-10-08",
            "universe": ["XLB", "XLE", "XLF"],
            "pairs": [("XLP", "XLU"), ("XLF", "XLK")],
            "lookback_sessions": 126,
            "z_entry": 1.0,
            "leg_weight": 0.5,
            "rebalance_every_n_sessions": 5,
            "holding_horizon_sessions": 5,
            "signal_lag_days": 1,
            "total_round_trip_bps": 3.0,
            "borrow_bps_per_unit_short_notional_per_rebalance": 25.0,
            "risk_free_rate_annual": 0.02,
            "train_years": 10.0,
            "test_months": 12.0,
            "step_months": 6.0,
            "purge_days": 21,
            "embargo_days": 21,
            "total_configs": 1,
        },
        "sessions": 1000,
        "evaluation": {
            "n_folds": 2,
            "folds": [
                {"fold": 1, "test_start": "2020-01-01", "test_end": "2020-12-31", "sessions": 250,
                 "test_sharpe": 0.5, "excess_sharpe": 0.5, "test_trades": 50},
                {"fold": 2, "test_start": "2021-01-01", "test_end": "2021-12-31", "sessions": 250,
                 "test_sharpe": -0.2, "excess_sharpe": -0.2, "test_trades": 45},
            ],
            "wf_mean_oos_sharpe": 0.15,
            "positive_fold_rate": 0.5,
            "pooled_oos_trades": 95,
            "excess_sharpe": 0.15,
            "excess_ci": {"ci_low": -0.5, "ci_high": 0.8},
            "dsr": {"dsr": 0.1, "n_configs": 1},
            "realized_turnover_per_year": 50.0,
            "realized_turnover_cost_per_year": 0.015,
            "realized_borrow_drag_per_year": 0.01,
            "net_excess_annualized": -0.005,
            "cointegration": {"any_pair_failed": False},
        },
        "verdict": {
            "label": "Rejected/Failed (a pre-registered falsification condition fired)",
        },
    }
    report = render_report(payload)
    assert "Report: `pairs_001` evaluation" in report
    assert "The frozen specification" in report
    assert "Walk-forward folds" in report
    assert "Gate statistics, cost drag and cointegration" in report
    assert "Verdict" in report
    assert "Reproduction" in report
    assert "fe17260" in report


def test_run_checks_synthetic_payload():
    """run_checks returns expected check structure on a synthetic payload."""

    payload = {
        "config": {
            "total_configs": 1,
            "pairs": [("A", "B"), ("C", "D")],
        },
        "evaluation": {
            "n_folds": 2,
            "cointegration": {
                "per_pair": {"A/B": {}, "C/D": {}},
                "any_pair_failed": False,
            },
        },
        "verdict": {
            "falsified": True,
            "fired": ["i"],
        },
        "book_weights": pd.DataFrame({"A": [0.5, -0.5], "B": [-0.5, 0.5]}),
        "pair_net_exposure": {"A/B": 0.0, "C/D": 0.0},
        "data_unchanged": True,
        "config_unchanged": True,
        "artifacts_unchanged": True,
    }
    checks = run_checks(payload)
    assert isinstance(checks, list)
    assert len(checks) > 0
    check_names = {c["name"] for c in checks}
    expected_names = {
        "config_frozen", "one_trial", "folds_measured", "dollar_neutral",
        "per_pair_dollar_neutral", "borrow_on_short_notional_only",
        "cointegration_uses_training_window_only", "verdict_follows_the_frozen_conditions",
        "data_unchanged", "config_unchanged", "committed_artifacts_unchanged",
    }
    assert expected_names.issubset(check_names)
    # All checks should have name, pass, detail
    for c in checks:
        assert "name" in c
        assert "pass" in c
        assert "detail" in c
