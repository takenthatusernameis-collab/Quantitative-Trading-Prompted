"""Regression guard for research/trailing_window_attribution.py.

That script is the read-only Cycle-862 attribution cited by
``research/reports/trailing_window_attribution_001.md`` (telescoping
decomposition of the trailing 63 sessions that failed the promotion gate:
raw signal -> SPY-trend filter -> vol overlay -> drawdown overlay ->
gross-exposure cap -> costs, plus per-asset and PSR attribution). It had
no test coverage at all (no reference in ``tests/ src/ scripts/``), so a
regression in its compounding, layering, decomposition or PSR-split
contract could silently rewrite the published attribution. These tests
pin, on synthetic data only:

- the pinned constants and canonical paths;
- ``sha256_file`` / ``load_state`` on ``tmp_path`` files (monkeypatched
  ``STATE_PATH``, never the canonical state);
- ``compounded`` closed form;
- ``build_layers`` counterfactual weight paths on a fake simulation;
- ``decompose_window`` telescoping (components sum to the net compounded
  return, residual ~0);
- ``per_asset_attribution`` ordering / telescoping contracts;
- ``psr_attribution`` numerator/SE split telescoping and same-seed
  determinism.

``main`` / ``scratch_replay`` are deliberately not invoked (they read the
canonical state and raw cache). The tests never read the canonical state,
never touch ``data/raw`` or the network.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import trailing_window_attribution as twa


def test_pinned_constants() -> None:
    assert twa.WINDOW == 63
    assert twa.TAIL == 5
    assert twa.BACKTEST_TARGET == 1.4178
    assert twa.BOOTSTRAP_SAMPLES == 1000
    assert twa.BLOCK_SIZE == 22
    assert twa.PSR_SEED == 20240101
    assert twa.RECONCILE_TOL == 1e-6
    assert twa.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert twa.CONFIG_PATH.name == "paper_trading_config.yaml"
    assert twa.RAW_DIR.name == "raw"


def test_sha256_file_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "blob.bin"
    payload = b"trailing-window\x00synthetic"
    p.write_bytes(payload)
    assert twa.sha256_file(p) == hashlib.sha256(payload).hexdigest()


def test_load_state_round_trip_and_empty(tmp_path: Path, monkeypatch) -> None:
    state = {"run_history": [{"date": "2026-01-05"}]}
    p = tmp_path / "state.yaml"
    p.write_text(yaml.safe_dump(state))
    monkeypatch.setattr(twa, "STATE_PATH", p)
    assert twa.load_state() == state

    p.write_text("")
    assert twa.load_state() == {}


def test_compounded_closed_form() -> None:
    assert twa.compounded([]) == pytest.approx(0.0)
    assert twa.compounded([0.0, 0.0]) == pytest.approx(0.0)
    assert twa.compounded([0.10, -0.05]) == pytest.approx(1.10 * 0.95 - 1.0)
    assert twa.compounded(pd.Series([0.01, 0.01])) == pytest.approx(
        1.01 * 1.01 - 1.0
    )


def _fake_sim_and_layers():
    idx = pd.bdate_range("2026-01-05", periods=4)
    symbols = ["AAA", "BBB"]
    daily = pd.DataFrame(
        {
            "regime_exposure": [1.0, 0.0, 1.0, 1.0],
            "vol_scale": [1.0, 0.5, 0.8, 1.0],
            "dd_scale": [1.0, 1.0, 0.9, 1.0],
            "cost": [0.001, 0.0, 0.002, 0.001],
            "turnover": [0.1, 0.0, 0.2, 0.1],
            "net_return": [0.009, -0.001, 0.004, 0.009],
        },
        index=idx,
    )
    base = pd.DataFrame(
        [[0.6, 0.4], [0.6, 0.4], [0.5, 0.5], [0.5, 0.5]], index=idx, columns=symbols
    )
    weights = base * 0.9
    asset_ret = pd.DataFrame(
        [[0.02, -0.01], [0.03, 0.01], [-0.01, 0.02], [0.01, 0.01]],
        index=idx,
        columns=symbols,
    )
    sim = SimpleNamespace(
        daily=daily,
        base_weights=base,
        weights=weights,
        trade_log=pd.DataFrame(),
    )
    config = SimpleNamespace(universe=symbols)
    layers = twa.build_layers(sim, asset_ret, config)
    return idx, symbols, layers


def test_build_layers_contract() -> None:
    idx, symbols, layers = _fake_sim_and_layers()
    assert list(layers["index"]) == list(idx)
    assert layers["symbols"] == symbols
    # gated = base * regime (row 1 regime off -> zero); vol/dd follow.
    pd.testing.assert_frame_equal(
        layers["gated"], layers["base"].mul(layers["regime"], axis=0)
    )
    pd.testing.assert_frame_equal(
        layers["vol_targeted"],
        layers["gated"].mul(layers["vol_scale"], axis=0),
    )
    # signal return is base-weighted asset return; empty trade log -> zero costs.
    expected_signal = (layers["base"] * layers["asset_ret"]).sum(axis=1)
    pd.testing.assert_series_equal(layers["r_signal"], expected_signal)
    assert layers["cost_per_symbol"].shape == (4, 2)
    assert float(layers["cost_per_symbol"].to_numpy().sum()) == 0.0


def _decompose_layers():
    _, _, layers = _fake_sim_and_layers()
    return layers


def test_decompose_window_telescopes() -> None:
    layers = _decompose_layers()
    out = twa.decompose_window(layers, slice(0, 4))
    comps = out["components"]
    assert set(comps) == {
        "gross_signal_return",
        "filter_effect",
        "vol_overlay_effect",
        "drawdown_overlay_effect",
        "leverage_cap_effect",
        "cost_drag",
        "overlay_effect",
    }
    # Telescoping: the six sequential components sum to the observed net.
    sequential = sum(
        comps[k]
        for k in (
            "gross_signal_return",
            "filter_effect",
            "vol_overlay_effect",
            "drawdown_overlay_effect",
            "leverage_cap_effect",
            "cost_drag",
        )
    )
    assert sequential == pytest.approx(out["observed"], rel=1e-12, abs=1e-15)
    assert out["residual"] == pytest.approx(0.0, abs=1e-15)
    assert comps["overlay_effect"] == pytest.approx(
        comps["vol_overlay_effect"]
        + comps["drawdown_overlay_effect"]
        + comps["leverage_cap_effect"]
    )
    assert out["levels"]["net"] == pytest.approx(out["observed"])
    assert out["n_sessions"] == 4
    assert out["regime_off_sessions"] == 1
    assert out["start"] == "2026-01-05"
    assert out["end"] == str(layers["index"][-1].date())
    assert out["arithmetic"]["cost_sum"] == pytest.approx(
        float(layers["cost"].sum())
    )
    assert out["arithmetic"]["net_sum"] == pytest.approx(
        float(layers["net_return"].sum())
    )


def test_per_asset_attribution_contract() -> None:
    layers = _decompose_layers()
    out = twa.per_asset_attribution(layers, slice(0, 4))
    assert set(out["order"]) == {"AAA", "BBB"}
    # Order is by descending absolute gross-by-asset sum.
    gross_sum = (layers["combined"] * layers["asset_ret"]).sum(axis=0)
    expected_order = sorted(
        ["AAA", "BBB"], key=lambda s: -abs(float(gross_sum[s]))
    )
    assert out["order"] == expected_order
    # Telescoped per-asset path contributions sum to the gross path.
    assert sum(out["telescoped"].values()) == pytest.approx(
        out["gross_path_no_cost"], rel=1e-9, abs=1e-12
    )
    assert out["cost_sum"] == pytest.approx(float(layers["cost"].sum()))
    assert out["per_mechanism_sum"].shape[0] == 2
    # Cost mechanism is negative (or zero) per asset.
    assert bool((out["per_mechanism_sum"]["cost"] <= 1e-15).all())


def test_psr_attribution_telescopes_and_deterministic() -> None:
    rng = np.random.default_rng(11)
    returns = rng.normal(0.001, 0.01, 160)
    out = twa.psr_attribution(returns, n_previous=110)
    for rec in ("current", "previous"):
        assert set(out[rec]) == {
            "observed",
            "se",
            "psr",
            "empirical",
            "bootstrap_mean",
        }
        assert 0.0 <= out[rec]["psr"] <= 1.0
        assert 0.0 <= out[rec]["empirical"] <= 1.0
        assert np.isfinite(out[rec]["se"]) and out[rec]["se"] > 0
    # numerator + SE effects telescope to the total PSR change.
    total = out["current"]["psr"] - out["previous"]["psr"]
    assert out["numerator_effect"] + out["se_effect"] == pytest.approx(
        total, rel=1e-12, abs=1e-15
    )
    # Same-seed determinism: a repeat call reproduces the split exactly.
    again = twa.psr_attribution(returns, n_previous=110)
    assert again["current"]["psr"] == pytest.approx(out["current"]["psr"])
    assert again["previous"]["se"] == pytest.approx(out["previous"]["se"])
