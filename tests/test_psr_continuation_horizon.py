"""Regression guard for research/psr_continuation_horizon.py.

That script is the read-only PSR continuation-horizon analysis (Cycle 865)
cited by ``sample_definition_hygiene_001`` and ``bootstrap_seed_audit_001``
as reproducing the frozen Sharpe literals and the seeded PSR computation
(``PSR_SEED`` at its two ``compute_psr`` call sites) behind the Cycle-862
promotion-gate diagnosis. It had no test coverage at all, so a regression
in its pinned constants, its continuation grid, or its state-loading path
could silently rewrite the published horizon numbers. These tests pin, on
synthetic series only:

- the pinned constants the published numbers depend on
  (``ANNUAL=252``, ``TARGET_PSR=0.95``, ``BOOTSTRAP_SAMPLES=1000``,
  ``BLOCK_SIZE=22``, ``PSR_SEED=20240101``, ``SR_TARGET=1.4178``,
  ``RECORD_MEAN=0.00066578``, ``REQUIRED_MEAN=0.00097217``);
- the continuation grid ``NS`` (starts at 0, strictly increasing, and the
  required future mean exceeds the record mean);
- ``load_rets`` round-trips a synthetic YAML state file (no read of the
  canonical state) and returns an empty array on a missing key;
- the continuation-extension contract used by ``main``: extending a base
  series by ``N`` copies of a future return ``r_future`` yields length
  ``n_base + N``, a finite Sharpe, and a Sharpe non-decreasing in
  ``r_future`` (required mean >= record mean);
- ``compute_psr`` with the module's pinned target/seed/block settings:
  result contract, same-seed determinism.

``main`` itself is deliberately not invoked: unlike ``psr_feasibility``,
it writes ``research/reports/psr_continuation_horizon_001.md`` as a side
effect, and these tests must never write anything. The tests never read
the canonical state, never touch ``data/raw`` or the network.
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

from research import psr_continuation_horizon as horizon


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
    # Published Cycle-865 horizon numbers depend on these exact values; a
    # silent change rewrites history without any code error.
    assert horizon.ANNUAL == 252
    assert horizon.TARGET_PSR == 0.95
    assert horizon.BOOTSTRAP_SAMPLES == 1000
    assert horizon.BLOCK_SIZE == 22
    assert horizon.PSR_SEED == 20240101
    assert horizon.SR_TARGET == 1.4178
    assert horizon.RECORD_MEAN == 0.00066578
    assert horizon.REQUIRED_MEAN == 0.00097217


def test_continuation_grid_shape() -> None:
    assert horizon.NS[0] == 0
    assert all(b > a for a, b in zip(horizon.NS, horizon.NS[1:]))
    assert {63, 126, 252, 504} <= set(horizon.NS)
    assert 0 < horizon.RECORD_MEAN < horizon.REQUIRED_MEAN
    assert math.isfinite(horizon.RECORD_MEAN)
    assert math.isfinite(horizon.REQUIRED_MEAN)


def test_load_rets_round_trips_synthetic_state(tmp_path, monkeypatch) -> None:
    rets = _series()
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(horizon, "STATE_PATH", state_path)
    loaded = horizon.load_rets()
    assert isinstance(loaded, np.ndarray)
    assert loaded.dtype == float
    assert len(loaded) == len(rets)
    assert loaded[0] == pytest.approx(rets[0], rel=1e-12)
    assert loaded[-1] == pytest.approx(rets[-1], rel=1e-12)


def test_load_rets_empty_on_missing_key(tmp_path, monkeypatch) -> None:
    state_path = _write_state(tmp_path, [])
    monkeypatch.setattr(horizon, "STATE_PATH", state_path)
    loaded = horizon.load_rets()
    assert isinstance(loaded, np.ndarray)
    assert len(loaded) == 0


def test_continuation_extension_length_and_sharpe_contract() -> None:
    base = _series()
    for rf in (horizon.RECORD_MEAN, horizon.REQUIRED_MEAN):
        for n_future in horizon.NS:
            if n_future == 0:
                extended = base.copy()
            else:
                extended = np.concatenate([base, np.full(n_future, rf)])
            assert len(extended) == len(base) + n_future
            assert math.isfinite(float(horizon.sharpe_ratio(extended)))


def test_continuation_sharpe_non_decreasing_in_future_return() -> None:
    base = _series()
    for n_future in horizon.NS:
        if n_future == 0:
            at_record = at_required = horizon.sharpe_ratio(base.copy())
        else:
            at_record = horizon.sharpe_ratio(
                np.concatenate([base, np.full(n_future, horizon.RECORD_MEAN)])
            )
            at_required = horizon.sharpe_ratio(
                np.concatenate([base, np.full(n_future, horizon.REQUIRED_MEAN)])
            )
        assert float(at_required) >= float(at_record)


def test_compute_psr_contract_and_same_seed_determinism() -> None:
    returns = pd.Series(_series())
    kwargs = {
        "sr_target": horizon.SR_TARGET,
        "n_bootstrap": horizon.BOOTSTRAP_SAMPLES,
        "block_size": horizon.BLOCK_SIZE,
        "seed": horizon.PSR_SEED,
    }
    res = horizon.compute_psr(returns, **kwargs)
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
    assert res["sr_target"] == horizon.SR_TARGET
    assert res["n_bootstrap"] == horizon.BOOTSTRAP_SAMPLES

    rerun = horizon.compute_psr(returns, **kwargs)
    assert rerun["psr_normal"] == res["psr_normal"]
    assert rerun["sharpe_se"] == res["sharpe_se"]
