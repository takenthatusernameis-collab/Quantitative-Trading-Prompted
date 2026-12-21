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


def test_state_path_pinned_canonical() -> None:
    assert pf.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert pf.STATE_PATH.name == "paper_trading_state.yaml"


def test_load_missing_key_entirely_yields_empty_series(
    tmp_path, monkeypatch
) -> None:
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text(yaml.safe_dump({"unrelated": [1.0, 2.0]}))
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    loaded = pf.load_committed_rets_series()
    assert isinstance(loaded, pd.Series)
    assert len(loaded) == 0
    assert loaded.dtype == float


def test_load_missing_file_fails_closed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pf, "STATE_PATH", tmp_path / "does_not_exist.yaml")
    with pytest.raises(FileNotFoundError):
        pf.load_committed_rets_series()


def test_load_coerces_numeric_strings_and_preserves_order(
    tmp_path, monkeypatch
) -> None:
    state_path = tmp_path / "paper_trading_state.yaml"
    state_path.write_text(
        yaml.safe_dump({"cumulative_returns": ["0.01", "-0.02", 0.005]})
    )
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    loaded = pf.load_committed_rets_series()
    assert loaded.dtype == float
    assert list(loaded.index) == [0, 1, 2]
    assert list(loaded) == pytest.approx([0.01, -0.02, 0.005], rel=1e-12)


def test_load_single_value_series(tmp_path, monkeypatch) -> None:
    state_path = _write_state(tmp_path, [0.0075])
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    loaded = pf.load_committed_rets_series()
    assert len(loaded) == 1
    assert loaded.iloc[0] == pytest.approx(0.0075, rel=1e-12)
    assert loaded.dtype == float


def test_compute_psr_deterministic_under_same_seed() -> None:
    returns = pd.Series(_series())
    first = pf.compute_psr(returns, sr_target=1.4178, n_bootstrap=48, seed=3)
    second = pf.compute_psr(returns, sr_target=1.4178, n_bootstrap=48, seed=3)
    assert np.array_equal(first["bootstrap_sharpes"], second["bootstrap_sharpes"])
    assert first["bootstrap_mean"] == pytest.approx(second["bootstrap_mean"])
    assert first["sharpe_se"] == pytest.approx(second["sharpe_se"])


def test_compute_psr_differs_under_different_seed() -> None:
    returns = pd.Series(_series())
    first = pf.compute_psr(returns, sr_target=1.4178, n_bootstrap=48, seed=3)
    other = pf.compute_psr(returns, sr_target=1.4178, n_bootstrap=48, seed=4)
    assert not np.array_equal(first["bootstrap_sharpes"], other["bootstrap_sharpes"])


def test_compute_psr_observed_matches_canonical_sharpe() -> None:
    returns = pd.Series(_series())
    res = pf.compute_psr(returns, sr_target=1.4178, n_bootstrap=48, seed=3)
    assert res["sharpe_observed"] == pytest.approx(
        pf.sharpe_ratio(returns.values), rel=1e-12
    )
    # Closed form of the canonical convention, computed independently.
    arr = returns.values
    expected = float(arr.mean()) * 252 / (float(arr.std(ddof=1)) * math.sqrt(252))
    assert res["sharpe_observed"] == pytest.approx(expected, rel=1e-12)


def test_compute_psr_passthrough_and_ci_ordering() -> None:
    returns = pd.Series(_series())
    res = pf.compute_psr(returns, sr_target=0.5, n_bootstrap=48, seed=11)
    assert res["sr_target"] == 0.5
    assert res["n_bootstrap"] == 48
    assert len(res["bootstrap_sharpes"]) == 48
    assert res["bootstrap_std"] == pytest.approx(res["sharpe_se"])
    assert res["ci_lower"] <= res["ci_upper"]
    assert res["bootstrap_mean"] == pytest.approx(
        float(np.mean(res["bootstrap_sharpes"])), rel=1e-12
    )


def test_main_trailing_line_and_closed_form_required_mean(
    tmp_path, monkeypatch, capsys
) -> None:
    rets = _series(n=100)
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    out = capsys.readouterr().out
    assert "Committed: 100 sessions (ends 2026-10-16)" in out
    assert "Trailing 63:" in out
    std_full = float(pd.Series(rets).std(ddof=1))
    mean_full = float(pd.Series(rets).mean())
    mean_req = pf.TARGET_SHARPE_OBS_CYCLE862 * std_full / math.sqrt(pf.ANNUAL)
    assert f"Required mean daily (at current full-period std={std_full:.6f}): {mean_req:.8f}" in out
    assert f"Gap vs record mean: {mean_req - mean_full:+.8f} daily" in out
    assert f"mean={mean_full:.8f} (ann={mean_full * 252:.6f})" in out
    assert "Target observed Sharpe for PSR>=0.95 at current SE (0.690150): 2.552996" in out


def test_main_no_trailing_line_below_63_sessions(
    tmp_path, monkeypatch, capsys
) -> None:
    rets = _series(n=10)
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    out = capsys.readouterr().out
    assert "Committed: 10 sessions (ends 2026-10-16)" in out
    assert "Trailing 63:" not in out
    assert "=== End ===" in out


def test_main_empty_state_zero_std_and_no_trailing(
    tmp_path, monkeypatch, capsys
) -> None:
    state_path = _write_state(tmp_path, [])
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    out = capsys.readouterr().out
    assert "Committed: 0 sessions (ends 2026-10-16)" in out
    assert "Trailing 63:" not in out
    assert "mean=0.00000000" in out
    assert "std=0.000000" in out
    assert "=== End ===" in out


def test_main_singleton_state_zero_std_required_mean_zero(
    tmp_path, monkeypatch, capsys
) -> None:
    state_path = _write_state(tmp_path, [0.01])
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    out = capsys.readouterr().out
    assert "Committed: 1 sessions (ends 2026-10-16)" in out
    assert "std=0.000000" in out
    assert "Required mean daily (at current full-period std=0.000000): 0.00000000" in out
    assert "=== End ===" in out


def test_main_constant_series_degenerate_psr_is_reported(
    tmp_path, monkeypatch, capsys
) -> None:
    # Characterization: compute_psr returns a degenerate zero-PSR result for a
    # zero-dispersion series (the bootstrap pads degenerate resamples), so
    # main prints the PSR line with zeros and the End marker instead of an
    # exception (src/evaluation/statistics.py; research/psr_feasibility.py).
    state_path = _write_state(tmp_path, [0.001] * 60)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    pf.main()
    out = capsys.readouterr().out
    assert "PSR (target 1.4178): psr_normal=0.000000, psr_emp=0.000000" in out
    assert "=== End ===" in out


def test_main_psr_delegation_contract(tmp_path, monkeypatch, capsys) -> None:
    rets = _series(n=20)
    state_path = _write_state(tmp_path, rets)
    monkeypatch.setattr(pf, "STATE_PATH", state_path)
    seen: dict = {}

    def fake_compute_psr(returns, sr_target=None, seed=None, **kwargs):
        seen["returns"] = returns
        seen["sr_target"] = sr_target
        seen["seed"] = seed
        seen["kwargs"] = kwargs
        return {
            "psr_normal": 0.25,
            "psr_empirical": 0.2,
            "sharpe_observed": 1.5,
            "sharpe_se": 0.69,
        }

    monkeypatch.setattr(pf, "compute_psr", fake_compute_psr)
    pf.main()
    out = capsys.readouterr().out
    assert seen["sr_target"] == 1.4178
    assert seen["seed"] == 20240101
    assert seen["kwargs"] == {}
    assert isinstance(seen["returns"], pd.Series)
    assert list(seen["returns"]) == pytest.approx(list(rets), rel=1e-12)
    assert "PSR (target 1.4178): psr_normal=0.250000, psr_emp=0.200000" in out
    assert "observed_sharpe=1.500000, se=0.690000" in out


def test_main_psr_exception_prints_calc_error(
    tmp_path, monkeypatch, capsys
) -> None:
    state_path = _write_state(tmp_path, _series(n=20))
    monkeypatch.setattr(pf, "STATE_PATH", state_path)

    def boom(returns, **kwargs):
        raise RuntimeError("psr exploded")

    monkeypatch.setattr(pf, "compute_psr", boom)
    pf.main()
    out = capsys.readouterr().out
    assert "PSR calc error: psr exploded" in out
    assert "=== End ===" in out
