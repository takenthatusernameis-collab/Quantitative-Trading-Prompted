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

``main`` is invoked only with ``load_rets``/``compute_psr`` faked and
``Path.write_text`` captured in memory, so its report-writing side effect
never touches ``research/reports/psr_continuation_horizon_001.md``.
The tests never read the canonical state, never touch ``data/raw`` or
the network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from scipy import stats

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


def test_state_path_is_canonical_processed_state() -> None:
    assert horizon.STATE_PATH.name == "paper_trading_state.yaml"
    assert horizon.STATE_PATH.parent.name == "processed"
    assert horizon.STATE_PATH.parent.parent.name == "data"
    assert horizon.STATE_PATH.parent.parent.parent == REPO_ROOT


def test_load_rets_missing_file_fails_closed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(horizon, "STATE_PATH", tmp_path / "does_not_exist.yaml")
    with pytest.raises(FileNotFoundError):
        horizon.load_rets()


def test_load_rets_missing_key_entirely_returns_empty(tmp_path, monkeypatch) -> None:
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text(yaml.safe_dump({"unrelated_key": [1.0, 2.0]}))
    monkeypatch.setattr(horizon, "STATE_PATH", state_path)
    loaded = horizon.load_rets()
    assert isinstance(loaded, np.ndarray)
    assert len(loaded) == 0


def test_load_rets_numeric_strings_coerced_order_preserved(tmp_path, monkeypatch) -> None:
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text('cumulative_returns: ["0.003", "-0.002", "0.001"]\n')
    monkeypatch.setattr(horizon, "STATE_PATH", state_path)
    loaded = horizon.load_rets()
    assert loaded.tolist() == pytest.approx([0.003, -0.002, 0.001])
    assert loaded.dtype == float


def test_load_rets_null_value_is_zero_dim_nan_quirk(tmp_path, monkeypatch) -> None:
    # Characterization: ``state.get(...)`` returns None for an explicit
    # ``null``, and ``np.asarray(None, dtype=float)`` is a 0-d NaN array.
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text("cumulative_returns: null\n")
    monkeypatch.setattr(horizon, "STATE_PATH", state_path)
    loaded = horizon.load_rets()
    assert loaded.shape == ()
    assert bool(np.isnan(loaded))


def _psr_kwargs() -> dict:
    return {
        "sr_target": horizon.SR_TARGET,
        "n_bootstrap": horizon.BOOTSTRAP_SAMPLES,
        "block_size": horizon.BLOCK_SIZE,
        "seed": horizon.PSR_SEED,
    }


def test_compute_psr_observed_sharpe_matches_closed_form_and_delegatee() -> None:
    base = _series()
    res = horizon.compute_psr(pd.Series(base), **_psr_kwargs())
    assert res["sharpe_observed"] == pytest.approx(float(horizon.sharpe_ratio(base)), rel=1e-12)
    closed_form = float(base.mean() / base.std(ddof=1) * math.sqrt(horizon.ANNUAL))
    assert res["sharpe_observed"] == pytest.approx(closed_form, rel=1e-9)


def test_compute_psr_ci_ordering_and_bootstrap_count() -> None:
    res = horizon.compute_psr(pd.Series(_series()), **_psr_kwargs())
    assert res["ci_lower"] < res["ci_upper"]
    assert len(res["bootstrap_sharpes"]) == horizon.BOOTSTRAP_SAMPLES
    assert res["bootstrap_std"] > 0


def test_compute_psr_different_seed_diverges() -> None:
    returns = pd.Series(_series())
    seeded = horizon.compute_psr(returns, **_psr_kwargs())
    other_kwargs = _psr_kwargs() | {"seed": 12345}
    other = horizon.compute_psr(returns, **other_kwargs)
    assert other["psr_normal"] != seeded["psr_normal"] or (
        other["bootstrap_mean"] != seeded["bootstrap_mean"]
    )


def test_compute_psr_constant_series_degenerate_returns_zero_psr() -> None:
    # Characterization (zero dispersion): block_bootstrap_sharpe pads degenerate
    # resamples with 0.0 and compute_psr returns an explicit degenerate
    # zero-PSR dict (sharpe_se == 0, psr == 0) rather than raising, per
    # src/evaluation/statistics.py.
    constant = pd.Series(np.full(252, 0.001))
    res = horizon.compute_psr(constant, **_psr_kwargs())
    assert res["sharpe_se"] == 0.0
    assert res["psr_normal"] == 0.0
    assert res["psr_empirical"] == 0.0
    assert len(res["bootstrap_sharpes"]) == horizon.BOOTSTRAP_SAMPLES


def test_extension_mean_moves_toward_future_return() -> None:
    base = np.zeros(252)
    for rf in (horizon.RECORD_MEAN, horizon.REQUIRED_MEAN):
        extended = np.concatenate([base, np.full(504, rf)])
        assert 0.0 < float(extended.mean()) < rf
        assert float(extended.mean()) == pytest.approx(rf * 504 / 756, rel=1e-12)


def _run_main_with_fake_psr(monkeypatch, capsys, psr_value):
    """Run main() on the synthetic base with compute_psr faked and the
    report write captured in memory (never touches the real report)."""
    base = _series()
    calls: list[tuple[int, dict]] = []

    def fake_compute_psr(series, *, sr_target, n_bootstrap, block_size, seed):
        n = len(series)
        calls.append((n, {
            "sr_target": sr_target,
            "n_bootstrap": n_bootstrap,
            "block_size": block_size,
            "seed": seed,
        }))
        value = psr_value(n) if callable(psr_value) else psr_value
        return {"psr_normal": float(value), "sharpe_se": 0.25}

    monkeypatch.setattr(horizon, "load_rets", lambda: base.copy())
    monkeypatch.setattr(horizon, "compute_psr", fake_compute_psr)
    captured: list[tuple[Path, str]] = []

    def fake_write_text(self, data, *args, **kwargs):
        captured.append((self, data))
        return len(data)

    monkeypatch.setattr(Path, "write_text", fake_write_text)
    assert horizon.main() is None
    return base, calls, captured, capsys.readouterr().out


def test_main_fake_psr_min_n_first_at_or_above_target(monkeypatch, capsys) -> None:
    # Base n=252; fake PSR reaches 0.99 first at n_total=315 (N=63).
    base, calls, captured, out = _run_main_with_fake_psr(
        monkeypatch, capsys, lambda n: 0.99 if n >= 315 else 0.5
    )
    assert "=== PSR Continuation Horizon (read-only, canonical) ===" in out
    assert f"Committed baseline: n=252, mean={float(base.mean()):.8f}" in out
    assert out.count("-> min N in grid with PSR>=0.95: 63") == 2
    assert "=== End ===" in out
    # 1 baseline + 2 rates x 6 grid points, every call pinned.
    assert len(calls) == 1 + 2 * len(horizon.NS)
    assert [n for n, _ in calls] == [252] + [252 + n for n in horizon.NS] * 2
    for _, kwargs in calls:
        assert kwargs == _psr_kwargs()
    # SE floor: synthetic observed Sharpe is below SR_TARGET, so PSR -> 0.
    sharpe0 = float(horizon.sharpe_ratio(base))
    expected_max = float(stats.norm.cdf((sharpe0 - horizon.SR_TARGET) / 1e-12))
    assert f"Max PSR at SE floor (sharpe={sharpe0:.6f}, SE->0): {expected_max:.6f}" in out
    # Report captured in memory, not written to the canonical path.
    assert len(captured) == 1
    report_path, content = captured[0]
    assert report_path.name == "psr_continuation_horizon_001.md"
    assert report_path.parent.name == "reports"
    assert content.startswith("# PSR Continuation Horizon (Cycle 865)")
    assert f"| {horizon.RECORD_MEAN:.8f} | 63 | 315 |" in content
    assert "- r_future=0.00066578: min N in grid with PSR>=0.95: 63" in content
    assert "- r_future=0.00097217: min N in grid with PSR>=0.95: 63" in content
    assert "Gate interactions: rolling 63d sharpe and max DD remain separate" in content


def test_main_fake_psr_never_reaches_target_min_n_none(monkeypatch, capsys) -> None:
    _, calls, captured, out = _run_main_with_fake_psr(monkeypatch, capsys, 0.5)
    assert out.count("-> min N in grid with PSR>=0.95: None") == 2
    assert len(calls) == 1 + 2 * len(horizon.NS)
    assert len(captured) == 1
    assert "min N in grid with PSR>=0.95: None" in captured[0][1]
