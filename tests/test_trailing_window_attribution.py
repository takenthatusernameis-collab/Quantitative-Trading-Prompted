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


def test_sha256_file_missing_fails_closed_and_empty_vector(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        twa.sha256_file(tmp_path / "missing.bin")
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert twa.sha256_file(empty) == hashlib.sha256(b"").hexdigest()


def test_load_state_missing_fails_closed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(twa, "STATE_PATH", tmp_path / "missing.yaml")
    with pytest.raises(FileNotFoundError):
        twa.load_state()


def test_repository_fingerprint_scope_and_sensitivity(
    tmp_path: Path, monkeypatch
) -> None:
    raw = tmp_path / "raw"
    sub = raw / "nested"
    sub.mkdir(parents=True)
    state = tmp_path / "state.yaml"
    state.write_text("run_history: []\n")
    (raw / "b.parquet").write_bytes(b"b")
    (raw / "a.parquet").write_bytes(b"a")
    (raw / "notes.txt").write_bytes(b"ignored")
    (sub / "nested.parquet").write_bytes(b"nested ignored")
    monkeypatch.setattr(twa, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(twa, "STATE_PATH", state)
    monkeypatch.setattr(twa, "RAW_DIR", raw)
    fp = twa.repository_fingerprint()
    assert list(fp) == ["state.yaml", "raw/a.parquet", "raw/b.parquet"]
    assert fp["raw/a.parquet"] == hashlib.sha256(b"a").hexdigest()
    assert fp["state.yaml"] == twa.sha256_file(state)
    (raw / "a.parquet").write_bytes(b"mutated")
    assert twa.repository_fingerprint()["raw/a.parquet"] != fp["raw/a.parquet"]


def test_compounded_edge_closed_forms() -> None:
    assert twa.compounded([-1.0]) == pytest.approx(-1.0)
    assert twa.compounded([0.5, 0.5]) == pytest.approx(1.25)
    assert twa.compounded([-0.5, 1.0]) == pytest.approx(0.0)
    assert isinstance(twa.compounded([0.01]), float)


def _sim_with_trade_log(trade_log: pd.DataFrame):
    idx = pd.bdate_range("2026-01-05", periods=4)
    symbols = ["AAA", "BBB"]
    daily = pd.DataFrame(
        {
            "regime_exposure": [1.0, 1.0, 1.0, 1.0],
            "vol_scale": [1.0, 1.0, 1.0, 1.0],
            "dd_scale": [1.0, 1.0, 1.0, 1.0],
            "cost": [0.0, 0.0, 0.0, 0.0],
            "turnover": [0.0, 0.0, 0.0, 0.0],
            "net_return": [0.0, 0.0, 0.0, 0.0],
        },
        index=idx,
    )
    base = pd.DataFrame(
        [[0.5, 0.5], [0.5, 0.5], [0.5, 0.5], [0.5, 0.5]], index=idx, columns=symbols
    )
    sim = SimpleNamespace(
        daily=daily,
        base_weights=base,
        weights=base.copy(),
        trade_log=trade_log,
    )
    config = SimpleNamespace(universe=symbols)
    asset_ret = pd.DataFrame(0.01, index=idx, columns=symbols)
    return idx, symbols, twa.build_layers(sim, asset_ret, config)


def test_build_layers_trade_log_pivot_sums_per_symbol() -> None:
    empty = pd.DataFrame(columns=["date", "symbol", "cost"])
    idx, symbols, _ = _sim_with_trade_log(empty)
    _, _, layers = _sim_with_trade_log(
        pd.DataFrame(
            {
                "date": [idx[0], idx[0], idx[2], idx[0] + pd.Timedelta(days=30)],
                "symbol": ["AAA", "AAA", "BBB", "AAA"],
                "cost": [0.001, 0.002, 0.004, 9.0],
            }
        )
    )
    cost = layers["cost_per_symbol"]
    assert list(cost.columns) == symbols
    assert list(cost.index) == list(idx)
    assert float(cost.loc[idx[0], "AAA"]) == pytest.approx(0.003)
    assert float(cost.loc[idx[2], "BBB"]) == pytest.approx(0.004)
    assert float(cost.to_numpy().sum()) == pytest.approx(0.007)


def test_build_layers_reindexes_and_fills_missing_rows() -> None:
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
    # base_weights lacks the last day; weights has an extra trailing day.
    base = pd.DataFrame(
        [[0.6, 0.4], [0.6, 0.4], [0.5, 0.5]], index=idx[:3], columns=symbols
    )
    extra = idx.append(pd.DatetimeIndex([idx[-1] + pd.Timedelta(days=1)]))
    weights = pd.DataFrame(
        [[0.54, 0.36]] * 4 + [[9.0, 9.0]], index=extra, columns=symbols
    )
    # asset_ret lacks the second day.
    asset_ret = pd.DataFrame(
        [[0.02, -0.01], [-0.01, 0.02], [0.01, 0.01]],
        index=idx.take([0, 2, 3]),
        columns=symbols,
    )
    sim = SimpleNamespace(
        daily=daily, base_weights=base, weights=weights, trade_log=pd.DataFrame()
    )
    layers = twa.build_layers(sim, asset_ret, SimpleNamespace(universe=symbols))
    assert list(layers["index"]) == list(idx)
    assert float(layers["base"].iloc[-1].sum()) == 0.0
    assert layers["combined"].shape == (4, 2)
    assert float(layers["combined"].iloc[-1, 0]) == pytest.approx(0.54)
    assert float(layers["asset_ret"].iloc[1].sum()) == 0.0
    assert float(layers["r_signal"].iloc[1]) == 0.0
    assert float(layers["net_return"].iloc[0]) == pytest.approx(0.009)


def test_build_layers_layer_returns_closed_form() -> None:
    _, _, layers = _fake_sim_and_layers()
    for name, weights in (
        ("r_signal", layers["base"]),
        ("r_filter", layers["gated"]),
        ("r_vol", layers["vol_targeted"]),
        ("r_dd", layers["dd_scaled"]),
        ("r_gross", layers["combined"]),
    ):
        expected = (weights * layers["asset_ret"]).sum(axis=1)
        assert np.allclose(expected.to_numpy(), layers[name].to_numpy())
        assert list(layers[name].index) == list(layers["index"])
    pd.testing.assert_frame_equal(
        layers["dd_scaled"], layers["vol_targeted"].mul(layers["dd_scale"], axis=0)
    )


def test_decompose_window_subwindow_closed_form() -> None:
    layers = _decompose_layers()
    out = twa.decompose_window(layers, slice(1, 3))
    assert list(out["components"]) == [
        "gross_signal_return",
        "filter_effect",
        "vol_overlay_effect",
        "drawdown_overlay_effect",
        "leverage_cap_effect",
        "cost_drag",
        "overlay_effect",
    ]
    assert out["n_sessions"] == 2
    assert out["regime_off_sessions"] == 1
    assert out["start"] == str(layers["index"][1].date())
    assert out["end"] == str(layers["index"][2].date())
    assert out["vol_scale_mean"] == pytest.approx(0.65)
    assert out["dd_scale_min"] == pytest.approx(0.9)
    assert out["turnover_sum"] == pytest.approx(0.2)
    assert out["levels"]["signal"] == pytest.approx(
        twa.compounded(layers["r_signal"].iloc[1:3])
    )
    assert out["levels"]["net"] == pytest.approx(twa.compounded(layers["net_return"].iloc[1:3]))
    assert out["arithmetic"]["signal_sum"] == pytest.approx(
        float(layers["r_signal"].iloc[1:3].sum())
    )
    assert out["arithmetic"]["vol_scaled_sum"] == pytest.approx(
        float(layers["r_vol"].iloc[1:3].sum())
    )
    assert out["arithmetic"]["cost_sum"] == pytest.approx(0.002)


def test_decompose_window_empty_slice_fails_closed() -> None:
    layers = _decompose_layers()
    with pytest.raises(IndexError):
        twa.decompose_window(layers, slice(0, 0))


def test_per_asset_mechanisms_telescope_to_combined() -> None:
    empty = pd.DataFrame(columns=["date", "symbol", "cost"])
    idx, symbols, _ = _sim_with_trade_log(empty)
    _, _, layers = _sim_with_trade_log(
        pd.DataFrame(
            {
                "date": [idx[0], idx[2]],
                "symbol": ["AAA", "BBB"],
                "cost": [0.003, 0.004],
            }
        )
    )
    out = twa.per_asset_attribution(layers, slice(0, 4))
    mechanisms = out["per_mechanism_sum"]
    assert list(mechanisms.index) == symbols
    gross_by_asset = (layers["combined"] * layers["asset_ret"]).sum(axis=0)
    non_cost = mechanisms[
        ["signal", "filter", "vol_overlay", "drawdown_overlay", "leverage_cap"]
    ].sum(axis=1)
    assert np.allclose(non_cost.to_numpy(), gross_by_asset.to_numpy())
    assert float(mechanisms.loc["AAA", "cost"]) == pytest.approx(-0.003)
    assert float(mechanisms.loc["BBB", "cost"]) == pytest.approx(-0.004)
    assert out["cost_sum"] == pytest.approx(0.0)
    expected_net_path = twa.compounded(
        (layers["combined"] * layers["asset_ret"]).sum(axis=1).to_numpy()
        - layers["cost"].to_numpy()
    )
    assert out["net_path"] == pytest.approx(expected_net_path)
    assert out["gross_path_no_cost"] == pytest.approx(
        twa.compounded(gross_by_asset_per_session(layers))
    )
    assert list(out["window_index"]) == list(idx)
    assert out["per_session"]["gross_by_asset"].shape == (4, 2)
    assert out["per_session"]["signal_by_asset"].shape == (4, 2)


def gross_by_asset_per_session(layers: dict):
    return (layers["combined"] * layers["asset_ret"]).sum(axis=1).to_numpy()


def test_psr_attribution_degenerate_zero_se_branch(monkeypatch) -> None:
    monkeypatch.setattr(
        twa, "block_bootstrap_sharpe", lambda *a, **k: np.full(20, 2.0)
    )
    monkeypatch.setattr(twa, "sharpe_ratio", lambda arr: 1.5)
    out = twa.psr_attribution(np.arange(20, dtype=float), n_previous=10)
    for rec in ("current", "previous"):
        assert out[rec]["se"] == 0.0
        assert out[rec]["psr"] == 1.0
        assert out[rec]["empirical"] == pytest.approx(1.0)
        assert out[rec]["bootstrap_mean"] == pytest.approx(2.0)
    assert out["numerator_effect"] == 0.0
    assert out["se_effect"] == 0.0
    assert out["interaction"] == 0.0
    monkeypatch.setattr(twa, "sharpe_ratio", lambda arr: 1.0)
    below = twa.psr_attribution(np.arange(20, dtype=float), n_previous=10)
    assert below["current"]["psr"] == 0.0
    assert below["current"]["empirical"] == pytest.approx(1.0)


def _scratch_state():
    dates = ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"]
    cum = [0.01, 0.02, 0.03, 0.04]
    nav = (100000.0 * np.cumprod(1.0 + np.asarray(cum))).tolist()
    history = [
        {
            "date": d,
            "nav": nav[i],
            "daily_return": cum[i],
            "turnover": 0.1,
            "vol_scale": 1.0,
            "dd_scale": 1.0,
            "regime_exposure": 0.0 if i == 1 else 1.0,
        }
        for i, d in enumerate(dates)
    ]
    state = {
        "cumulative_returns": cum,
        "cumulative_pnl": [0.0] * 4,
        "run_history": history,
    }
    market = pd.DataFrame(
        {"close": [1.0] * 4},
        index=pd.DatetimeIndex(pd.to_datetime(dates, utc=True)),
    )
    return dates, cum, nav, state, market


def test_scratch_replay_with_fake_daily_update(monkeypatch) -> None:
    dates, cum, nav, state, market = _scratch_state()
    window_dates = dates[-2:]
    planned = [
        {
            "daily_return": 0.03,
            "turnover": 0.1,
            "vol_scale": 1.0,
            "dd_scale": 1.0,
            "regime_exposure": 1.0,
            "positions": {},
        },
        {
            "daily_return": 0.041,
            "turnover": 0.15,
            "vol_scale": 1.02,
            "dd_scale": 0.99,
            "regime_exposure": 0.0,
            "positions": {},
        },
    ]
    navs = [nav[2], nav[3] + 10.0]
    calls: list[dict] = []

    def fake_update(config, scratch_state, market_data=None):
        step = len(calls)
        calls.append(
            {
                "cum": list(scratch_state.cumulative_returns),
                "last": scratch_state.last_run_date,
                "prev_regime": scratch_state.previous_regime_exposure,
                "nav_in": scratch_state.current_nav,
                "state_path": config.state_path,
                "market_max": str(market_data.index.max().date()),
            }
        )
        return (
            SimpleNamespace(
                current_nav=navs[step],
                cumulative_returns=scratch_state.cumulative_returns,
                last_run_date=scratch_state.last_run_date,
                previous_regime_exposure=scratch_state.previous_regime_exposure,
            ),
            planned[step],
        )

    monkeypatch.setattr(twa, "run_daily_paper_update", fake_update)
    monkeypatch.setattr(
        twa,
        "replace",
        lambda obj, **kw: SimpleNamespace(**{**vars(obj), **kw}),
    )
    result = twa.scratch_replay(
        state, dates, window_dates, market, SimpleNamespace(universe=["AAA"])
    )
    assert [r["date"] for r in result["records"]] == window_dates
    assert calls[0]["cum"] == cum[:2]
    assert calls[0]["last"] == dates[1]
    assert calls[0]["prev_regime"] == 0.0
    assert calls[0]["nav_in"] == pytest.approx(nav[1])
    assert calls[0]["market_max"] == window_dates[0]
    assert calls[1]["market_max"] == window_dates[1]
    expected_diff = {
        "nav": 10.0,
        "daily_return": 0.001,
        "turnover": 0.05,
        "vol_scale": 0.02,
        "dd_scale": 0.01,
        "regime_exposure": 1.0,
    }
    for key, value in expected_diff.items():
        assert result["max_abs_diff"][key] == pytest.approx(value), key
    assert result["nav_start_diff"] == pytest.approx(0.0)
    assert result["nav_end_diff"] == pytest.approx(10.0)
    assert result["nav_growth_diff"] == pytest.approx(10.0)
    assert result["state_path"] == calls[0]["state_path"]
    assert not Path(result["scratch_dir"]).exists()


def test_scratch_replay_cleans_up_on_update_failure(monkeypatch) -> None:
    dates, _, _, state, market = _scratch_state()
    seen: dict = {}

    def boom(config, scratch_state, market_data=None):
        seen["scratch_dir"] = str(Path(config.state_path).parent)
        raise RuntimeError("synthetic replay failure")

    monkeypatch.setattr(twa, "run_daily_paper_update", boom)
    monkeypatch.setattr(
        twa,
        "replace",
        lambda obj, **kw: SimpleNamespace(**{**vars(obj), **kw}),
    )
    with pytest.raises(RuntimeError, match="synthetic replay failure"):
        twa.scratch_replay(
            state, dates, dates[-1:], market, SimpleNamespace(universe=["AAA"])
        )
    assert not Path(seen["scratch_dir"]).exists()
