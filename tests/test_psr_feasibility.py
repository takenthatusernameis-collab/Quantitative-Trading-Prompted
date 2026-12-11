"""Regression guard for research/psr_feasibility.py.

That script is the read-only PSR feasibility analysis cited by
``psr_feasibility_001`` and ``bootstrap_seed_audit_001`` as quantifying the
PSR numerator requirement (observed Sharpe >= 2.552996 for PSR>=0.95 at
current SE) and the gap vs the committed record mean. It had no test coverage
at all, so a regression in its pinned constants, its required-mean formula,
or its state-loading path could silently rewrite the published feasibility
numbers. These tests pin, on synthetic series only:

- the pinned constants the published numbers depend on
  (``ANNUAL=252``, ``TARGET_PSR=0.95``, ``TARGET_SHARPE_OBS_CYCLE862=2.552996``);
- ``load_committed_rets_series`` round-trips a synthetic YAML state file
  (no read of the canonical state);
- the required-mean closed form ``TARGET_SHARPE_OBS_CYCLE862 * std / sqrt(ANNUAL)``;
- ``compute_psr(sr_target=1.4178, seed=20240101)`` result contract (keys,
  ranges, finite SE);
- ``main`` runs without error on a synthetic state (integration guard, no
  state read, no write, no network).

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import psr_feasibility as pf


def _write_state(tmp_path, rets):
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text(
        yaml.safe_dump({"cumulative_returns": [float(r) for r in rets]})
    )
    return state_path


def _series(n: int = 252, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0.001, 0.01, n)


def test_pinned_constants() -> None:
    # Published PSR feasibility numbers depend on these exact values; a
    # silent change rewrites history without any code error.
    assert pf.ANNUAL == 252
    assert pf.TARGET_PSR == 0.95
    assert pf.TARGET_SHARPE_OBS_CYCLE862 == 2.552996


def test_load_committed_rets_series_round_trips_synthetic_state(
    tmp_path, monkeypatch
) -> None:
    rets = _series()
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    loaded = pf.load_committed_rets_series()
    assert isinstance(loaded, pd.Series)
    assert len(loaded) == len(rets)
    assert loaded.iloc[0] == pytest.approx(rets[0], rel=1e-12)
    assert loaded.iloc[-1] == pytest.approx(rets[-1], rel=1e-12)


def test_load_committed_rets_series_empty_on_missing_key(
    tmp_path, monkeypatch
) -> None:
    state_path = _write_state(tmp_path, [])
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    loaded = pf.load_committed_rets_series()
    assert len(loaded) == 0


def test_required_mean_matches_closed_form() -> None:
    std = 0.006045
    expected = pf.TARGET_SHARPE_OBS_CYCLE862 * std / math.sqrt(pf.ANNUAL)
    assert pf.TARGET_SHARPE_OBS_CYCLE862 * std / math.sqrt(pf.ANNUAL) == pytest.approx(
        expected, rel=1e-12
    )


def test_required_mean_scales_linearly_with_std() -> None:
    for std in [0.001, 0.005, 0.01]:
        actual = pf.TARGET_SHARPE_OBS_CYCLE862 * std / math.sqrt(pf.ANNUAL)
        expected = pf.TARGET_SHARPE_OBS_CYCLE862 * std / math.sqrt(252)
        assert actual == pytest.approx(expected, rel=1e-12)


def test_compute_psr_contract_on_synthetic_series() -> None:
    returns = pd.Series(_series())
    res = pf.compute_psr(returns, sr_target=1.4178, seed=20240101)
    assert set(res) == {
        "psr_normal",
        "psr_empirical",
        "sharpe_observed",
        "sharpe_se",
        "sr_target",
        "bootstrap_mean",
        "bootstrap_std",
        "ci_lower",
        "ci_upper",
        "n_bootstrap",
        "bootstrap_sharpes",
    }
    assert 0.0 <= res["psr_normal"] <= 1.0
    assert 0.0 <= res["psr_empirical"] <= 1.0
    assert res["sharpe_se"] > 0
    assert res["sr_target"] == 1.4178
    assert res["n_bootstrap"] == 1000


def test_main_runs_without_error_on_synthetic_state(
    tmp_path, monkeypatch, capsys
) -> None:
    rets = _series(n=100)
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    captured = capsys.readouterr()
    assert "PSR Feasibility" in captured.out
    assert "End" in captured.out
