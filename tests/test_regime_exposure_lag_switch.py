"""Regression tests for the opt-in SPY-SMA regime exposure lag switch.

``SimulationConfig.lag_regime_exposure`` exists to separate the committed
(same-session) regime rule from the point-in-time rule.  The default path must
stay bit-for-bit identical to the committed behaviour, and the lagged path must
be exactly the committed rule shifted one session.  These tests pin that
invariant on synthetic panels and assert that no shipped configuration enables
the switch.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.tsmomentum_regime_lookahead_audit_001 as audit
from src.simulation.engine import SimulationConfig, _regime_exposure


def _panel(n: int = 80) -> pd.DataFrame:
    values = [100.0 + 5.0 * np.sin(i / 3.0) for i in range(n)]
    values[n // 2] = 10.0
    index = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame({"SPY": values}, index=index)


def test_default_switch_is_off():
    assert SimulationConfig().lag_regime_exposure is False


def test_default_exposure_is_same_session_rule():
    close = _panel()
    cfg = SimulationConfig(regime_window=5)
    exposure = _regime_exposure(close, cfg)
    expected = audit.exposure_committed(close, window=5)
    pd.testing.assert_series_equal(exposure, expected)


def test_lagged_exposure_is_one_session_shift():
    close = _panel()
    cfg = SimulationConfig(regime_window=5, lag_regime_exposure=True)
    exposure = _regime_exposure(close, cfg)
    committed = audit.exposure_committed(close, window=5)
    pd.testing.assert_series_equal(
        exposure, committed.shift(1).fillna(cfg.exposure_below)
    )


def test_switch_changes_the_crash_session_exposure():
    close = _panel()
    default = _regime_exposure(close, SimulationConfig(regime_window=5))
    lagged = _regime_exposure(
        close, SimulationConfig(regime_window=5, lag_regime_exposure=True)
    )
    crash_idx = close.index[close["SPY"].argmin()]
    assert default.loc[crash_idx] == 0.0
    assert lagged.loc[crash_idx] == 1.0
    assert not default.equals(lagged)


def test_no_shipped_config_enables_the_lag_switch():
    offenders = []
    for path in sorted((ROOT / "config").glob("*.y*ml")):
        content = yaml.safe_load(path.read_text()) or {}
        regime = content.get("regime_filter") or {}
        if regime.get("lag_regime_exposure", False):
            offenders.append(path.name)
    assert offenders == []


def _frame(values) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=len(values), freq="B", tz="UTC")
    return pd.DataFrame({"SPY": [float(v) for v in values]}, index=index)


def test_unsupported_regime_type_fails_closed():
    with pytest.raises(ValueError, match="Unsupported regime filter type: 'vix'"):
        _regime_exposure(_frame([100.0, 101.0]), SimulationConfig(regime_type="vix"))


def test_missing_spy_column_fails_closed():
    close = pd.DataFrame(
        {"QQQ": [100.0, 101.0]},
        index=pd.date_range("2024-01-01", periods=2, freq="B", tz="UTC"),
    )
    with pytest.raises(KeyError):
        _regime_exposure(close, SimulationConfig(regime_window=2))


def test_flat_series_equality_boundary_is_above():
    close = _frame([100.0] * 8)
    cfg = SimulationConfig(regime_window=5)
    # spy == sma is not "< sma", so flat rows above are exposure_above.
    assert _regime_exposure(close, cfg).tolist() == [0.0] * 4 + [1.0] * 4
    lagged = SimulationConfig(regime_window=5, lag_regime_exposure=True)
    assert _regime_exposure(close, lagged).tolist() == [0.0] * 5 + [1.0] * 3


def test_window_one_sma_equals_spy_always_above():
    close = _frame([100.0, 90.0, 110.0, 80.0])
    cfg = SimulationConfig(regime_window=1)
    assert _regime_exposure(close, cfg).tolist() == [1.0] * 4
    lagged = SimulationConfig(regime_window=1, lag_regime_exposure=True)
    assert _regime_exposure(close, lagged).tolist() == [0.0, 1.0, 1.0, 1.0]


def test_rising_above_and_falling_below_after_warmup():
    rising = _frame([100.0 + i for i in range(10)])
    falling = _frame([120.0 - i for i in range(10)])
    cfg = SimulationConfig(regime_window=4)
    assert _regime_exposure(rising, cfg).tolist() == [0.0] * 3 + [1.0] * 7
    assert _regime_exposure(falling, cfg).tolist() == [0.0] * 10


def test_custom_above_below_levels_are_used_everywhere():
    close = _frame([100.0, 101.0, 102.0, 103.0, 90.0, 80.0])
    cfg = SimulationConfig(regime_window=3, exposure_above=0.7, exposure_below=0.2)
    exposure = _regime_exposure(close, cfg)
    # warmup (NaN sma) -> below; rising valid rows -> above; drop rows -> below.
    assert exposure.tolist() == [0.2, 0.2, 0.7, 0.7, 0.2, 0.2]
    assert set(exposure.unique()) <= {0.2, 0.7}


def test_lagged_first_row_uses_custom_below_not_zero():
    close = _frame([100.0, 101.0, 102.0, 103.0])
    cfg = SimulationConfig(
        regime_window=3,
        exposure_above=0.9,
        exposure_below=0.25,
        lag_regime_exposure=True,
    )
    exposure = _regime_exposure(close, cfg)
    assert exposure.iloc[0] == 0.25
    committed = _regime_exposure(
        close,
        SimulationConfig(
            regime_window=3, exposure_above=0.9, exposure_below=0.25
        ),
    )
    assert exposure.iloc[1:].tolist() == committed.iloc[:-1].tolist()


def test_lagged_matches_audit_point_in_time_at_default_levels():
    close = _panel()
    cfg = SimulationConfig(regime_window=5, lag_regime_exposure=True)
    exposure = _regime_exposure(close, cfg)
    expected = audit.exposure_point_in_time(close, window=5)
    pd.testing.assert_series_equal(exposure, expected)


def test_nan_spy_fails_closed_and_sma_propagation_recovers():
    close = _frame([100.0, 102.0, 104.0, np.nan, 108.0, 110.0, 112.0, 114.0])
    cfg = SimulationConfig(regime_window=3)
    # A NaN poisons the rolling mean for the rows whose window contains it.
    assert _regime_exposure(close, cfg).tolist() == [
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        1.0,
    ]


def test_input_frame_not_mutated_and_index_preserved():
    close = _panel()
    before = close.copy(deep=True)
    exposure = _regime_exposure(
        close, SimulationConfig(regime_window=5, lag_regime_exposure=True)
    )
    pd.testing.assert_frame_equal(close, before)
    assert exposure.index.equals(close.index)
    assert len(exposure) == len(close)


def test_empty_spy_frame_returns_empty_exposure():
    close = pd.DataFrame(
        {"SPY": pd.Series([], dtype=float)},
        index=pd.DatetimeIndex([], tz="UTC"),
    )
    exposure = _regime_exposure(close, SimulationConfig(regime_window=5))
    assert len(exposure) == 0
    assert exposure.index.equals(close.index)


def test_from_yaml_honours_real_bool_and_regime_values(tmp_path):
    path = tmp_path / "cfg.yaml"
    path.write_text(
        "regime_filter:\n"
        "  lag_regime_exposure: true\n"
        "  window: 33\n"
        "  exposure_below: 0.25\n"
        "  exposure_above: 0.75\n"
    )
    cfg = SimulationConfig.from_yaml(path)
    assert cfg.lag_regime_exposure is True
    assert cfg.regime_window == 33
    assert cfg.exposure_below == 0.25
    assert cfg.exposure_above == 0.75


def test_from_yaml_string_true_never_enables_lag_switch(tmp_path):
    path = tmp_path / "cfg.yaml"
    path.write_text('regime_filter:\n  lag_regime_exposure: "true"\n')
    cfg = SimulationConfig.from_yaml(path)
    assert cfg.lag_regime_exposure is False


def test_from_yaml_absent_regime_filter_uses_committed_defaults(tmp_path):
    path = tmp_path / "cfg.yaml"
    path.write_text("candidate_id: synthetic\n")
    cfg = SimulationConfig.from_yaml(path)
    assert cfg.lag_regime_exposure is False
    assert cfg.regime_type == "spy_sma"
    assert cfg.regime_window == 200
    assert cfg.exposure_below == 0.0
    assert cfg.exposure_above == 1.0
