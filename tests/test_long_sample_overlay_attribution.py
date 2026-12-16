"""Offline tests for the long-sample overlay attribution helpers.

No network, no data mutation: every test uses synthetic frames or reads the
committed configuration read-only.
"""

import hashlib
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.long_sample_overlay_attribution as tool
from src.evaluation.sharpe import sharpe_ratio


def _weights(rows):
    return pd.DataFrame(
        rows,
        index=pd.date_range("2020-01-01", periods=len(rows), freq="B", tz="UTC"),
        columns=["AAA", "BBB"],
    )


def test_own_cost_net_path_charges_own_turnover():
    weights = _weights([[0.5, 0.5], [0.5, 0.5], [0.25, 0.25]])
    asset_ret = _weights([[0.01, 0.0], [-0.02, 0.01], [0.03, -0.01]])
    path = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.0003)

    gross = [0.005, 0.5 * -0.02 + 0.5 * 0.01, 0.25 * 0.03 + 0.25 * -0.01]
    turnover = [0.0, 0.0, 0.5]
    expected = [g - t * 0.0003 for g, t in zip(gross, turnover)]
    assert np.allclose(path.to_numpy(), expected)


def test_decompose_chain_telescopes_exactly():
    comp = {
        "base": 1.0,
        "gated": 2.0,
        "vol_targeted": 1.5,
        "dd_scaled": 1.5,
        "combined": 1.5,
    }
    result = tool.decompose_chain(comp)
    assert result["effects"]["filter_effect"] == 1.0
    assert result["effects"]["vol_overlay_effect"] == -0.5
    assert result["effects"]["drawdown_overlay_effect"] == 0.0
    assert result["effects"]["gross_exposure_cap_effect"] == 0.0
    assert result["residual"] == 0.0


def test_rolling_compounded_matches_brute_force():
    returns = np.array([0.01, -0.02, 0.005, 0.03, -0.01, 0.002])
    window = 3
    rolled = tool.rolling_compounded(returns, window)
    expected = [
        float(np.prod(1.0 + returns[i : i + window]) - 1.0)
        for i in range(len(returns) - window + 1)
    ]
    assert np.allclose(rolled, expected, atol=1e-15)
    assert len(rolled) == len(returns) - window + 1


def test_percentile_rank_is_inclusive():
    values = np.array([0.0, 1.0, 2.0, 3.0])
    assert tool.percentile_rank(values, 3.0) == 100.0
    assert tool.percentile_rank(values, 0.0) == 25.0
    assert tool.percentile_rank(values, 1.0) == 50.0
    assert tool.percentile_rank(np.array([]), 0.0) != tool.percentile_rank(values, 0.0)


def test_annualised_turnover_matches_manual_sum():
    weights = _weights([[0.5, 0.5], [0.5, 0.5], [0.25, 0.25]])
    turnover = tool.annualised_turnover(weights)
    expected = (0.0 + 0.0 + 0.5) / 3 * 252
    assert abs(turnover - expected) < 1e-12


def test_cost_model_matches_frozen_config():
    with open(tool.CONFIG_CAND) as fh:
        cfg = yaml.safe_load(fh)
    assert float(cfg["cost_model"]["total_round_trip_bps"]) == tool.COST_BPS
    assert tool.COST_PER_UNIT == tool.COST_BPS / 10000.0


def test_layer_chain_metrics_uses_canonical_sharpe():
    net_paths = {
        "base": pd.Series([0.001, -0.002, 0.003, 0.001]),
        "gated": pd.Series([0.001, -0.002, 0.003, 0.001]),
        "vol_targeted": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
        "dd_scaled": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
        "combined": pd.Series([0.0005, -0.001, 0.0015, 0.0005]),
    }
    metrics = tool.layer_chain_metrics(net_paths)
    assert metrics["sharpe"]["base"] == sharpe_ratio(net_paths["base"])
    assert abs(metrics["residual"]) <= 1e-12


def test_compounded_empty_returns_zeroish():
    assert tool.compounded([]) == 0.0
    assert tool.compounded([0.01, -0.01]) == (1.01 * 0.99 - 1.0)


def test_rolling_compounded_window_one_identity():
    returns = np.array([0.01, -0.02, 0.03])
    rolled = tool.rolling_compounded(returns, 1)
    assert np.allclose(rolled, returns, atol=1e-15)
    assert len(rolled) == len(returns)


def test_percentile_rank_empty_nan():
    import math
    assert math.isnan(tool.percentile_rank(np.array([]), 1.0))


def test_decompose_chain_residual_zero():
    comp = {"base": 0.05, "gated": 0.04, "vol_targeted": 0.045, "dd_scaled": 0.045, "combined": 0.046}
    out = tool.decompose_chain(comp)
    assert abs(out["residual"]) <= 1e-15
    assert abs(sum(out["effects"].values()) + comp["base"] - comp["combined"]) <= 1e-15


def test_distribution_shape_and_bounds():
    vals = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    d = tool.distribution(vals)
    assert d["count"] == 5
    assert d["min"] == 0.0
    assert d["max"] == 4.0
    assert d["negative_fraction"] == 0.0


def test_own_cost_net_path_zero_cost_equals_gross():
    weights = _weights([[0.5, 0.5], [0.25, 0.25]])
    asset_ret = _weights([[0.01, 0.0], [0.02, -0.01]])
    path = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.0)
    gross = (weights * asset_ret).sum(axis=1)
    assert np.allclose(path.to_numpy(), gross.to_numpy())


def test_layer_chain_metrics_window_slice():
    net_paths = {
        "base": pd.Series([0.001, -0.002, 0.003, 0.001, 0.002]),
        "gated": pd.Series([0.001, -0.002, 0.003, 0.001, 0.002]),
        "vol_targeted": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
        "dd_scaled": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
        "combined": pd.Series([0.0005, -0.001, 0.0015, 0.0005, 0.001]),
    }
    m = tool.layer_chain_metrics(net_paths, window=3)
    assert len(m["compounded"]) == 5
    assert abs(m["residual"]) <= 1e-12


def _synthetic_layer_paths():
    index = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    base = pd.Series([0.01, -0.01, 0.02], index=index)
    return {
        "base": base,
        "gated": base * 2,
        "vol_targeted": base * 0.5,
        "dd_scaled": base * 0.5,
        "combined": base * 0.25,
    }


def _report_ctx(**overrides):
    full = {
        "compounded": {name: 0.01 * (i + 1) for i, name in enumerate(tool.LAYER_ORDER)},
        "sharpe": {name: 0.1 * (i + 1) for i, name in enumerate(tool.LAYER_ORDER)},
        "max_drawdown": {name: -0.01 * (i + 1) for i, name in enumerate(tool.LAYER_ORDER)},
        "effects": {
            "filter_effect": 0.01,
            "vol_overlay_effect": -0.002,
            "drawdown_overlay_effect": 0.0,
            "gross_exposure_cap_effect": 0.0,
        },
        "residual": 0.0,
    }
    trailing = {
        "compounded": {**full["compounded"], "executed": -0.005},
        "sharpe": {**full["sharpe"], "executed": -0.2},
    }
    stats = {
        "count": 2,
        "mean": 0.001,
        "median": 0.001,
        "p05": -0.001,
        "p95": 0.003,
        "min": -0.001,
        "max": 0.003,
        "negative_fraction": 0.5,
    }
    rolling = {
        "vol_overlay_effect": {"stats": stats, "trailing": -0.001, "percentile_rank": 25.0}
    }
    ctx = {
        "config": SimpleNamespace(
            universe=("AAA", "BBB"), commission_bps=2.0, slippage_bps=1.0
        ),
        "sample_start": "2020-01-01",
        "sample_end": "2020-01-03",
        "n_sessions": 3,
        "reproduces_paper_record": True,
        "record_diff": 0.0,
        "continuity_ok": True,
        "continuity_diffs": {"observed": 0.0},
        "backtest_reproduced": True,
        "backtest_sharpe": 0.5646255767978904,
        "backtest_dd": -0.6224126346564325,
        "backtest_net": pd.Series(
            [0.01, -0.01], index=pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
        ),
        "read_only_ok": True,
        "common_sessions": 2,
        "l0_diff": 0.0,
        "l0_comp_backtest": 0.0,
        "l0_comp_simulation": 0.0,
        "full": full,
        "turnover": {name: 1.0 for name in tool.LAYER_ORDER},
        "rolling": rolling,
        "trailing": trailing,
        "f1": True,
        "f2": True,
        "f3": False,
        "decision": "synthetic decision text",
        "l0_trailing_sharpe": 0.3,
        "executed_trailing_sharpe": -0.2,
    }
    ctx.update(overrides)
    return ctx


def test_frozen_constants_and_layer_order_pinned():
    assert tool.WINDOW == 63
    assert tool.COST_BPS == 3.0
    assert tool.COST_PER_UNIT == 0.0003
    assert tool.RESIDUAL_TOL == 1e-12
    assert tool.CONTINUITY_TOL == 1e-7
    assert tool.SHARPE_TOL == 1e-12
    assert tool.LAYER_ORDER == ["base", "gated", "vol_targeted", "dd_scaled", "combined"]
    assert list(tool.LAYER_LABEL) == tool.LAYER_ORDER
    assert tool.LAYER_LABEL["base"] == "L0 raw signal"
    assert tool.LAYER_LABEL["combined"] == "L4 + gross-exposure cap (executed)"
    assert tool.CYCLE_862_WINDOW_END == "2026-10-16"
    assert tool.PUBLISHED_BACKTEST["session_count"] == 8487
    assert tool.PUBLISHED_BACKTEST["label_start_date"] == "2004-11-18"
    assert set(tool.CYCLE_862_TRAILING) == {
        "gross_signal_return",
        "filter_effect",
        "vol_overlay_effect",
        "drawdown_overlay_effect",
        "leverage_cap_effect",
        "cost_drag",
        "observed",
    }
    assert tool.CONFIG_CAND.name == "simulation_candidate_001.yaml"
    assert tool.STATE_PATH.name == "paper_trading_state.yaml"
    assert tool.REPORT_PATH.name == "long_sample_overlay_attribution_001.md"


def test_sha256_file_empty_multichunk_and_fail_closed(tmp_path):
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert (
        tool.sha256_file(empty)
        == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    big = tmp_path / "big.bin"
    data = b"x" * ((1 << 20) + 5)
    big.write_bytes(data)
    assert tool.sha256_file(big) == hashlib.sha256(data).hexdigest()
    with pytest.raises(IsADirectoryError):
        tool.sha256_file(tmp_path)
    with pytest.raises(FileNotFoundError):
        tool.sha256_file(tmp_path / "missing.bin")


def test_fingerprint_sorted_existing_only_relative_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(tool, "REPO_ROOT", tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("b")
    (tmp_path / "a.txt").write_text("a")
    missing = tmp_path / "missing.txt"
    result = tool.fingerprint([tmp_path / "sub" / "b.txt", missing, tmp_path / "a.txt"])
    assert list(result) == ["a.txt", "sub/b.txt"]
    assert result["a.txt"] == hashlib.sha256(b"a").hexdigest()
    assert result["sub/b.txt"] == hashlib.sha256(b"b").hexdigest()
    assert tool.fingerprint([missing]) == {}


def test_fingerprint_outside_repo_root_fails_closed(monkeypatch, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    monkeypatch.setattr(tool, "REPO_ROOT", root)
    with pytest.raises(ValueError):
        tool.fingerprint([outside])
    assert tool.fingerprint([tmp_path / "root" / "missing.txt"]) == {}


def test_read_only_targets_sorted_globs_and_state_last(monkeypatch, tmp_path):
    raw = tmp_path / "raw"
    config_dir = tmp_path / "config"
    raw.mkdir()
    config_dir.mkdir()
    for name in ("b.parquet", "a.parquet"):
        (raw / name).write_bytes(b"")
    (raw / "ignore.txt").write_bytes(b"")
    for name in ("y.yaml", "x.yaml"):
        (config_dir / name).write_text("")
    (config_dir / "ignore.yml").write_text("")
    state = tmp_path / "state.yaml"
    state.write_text("")
    monkeypatch.setattr(tool, "RAW_DIR", raw)
    monkeypatch.setattr(tool, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(tool, "STATE_PATH", state)
    assert tool.read_only_targets() == [
        raw / "a.parquet",
        raw / "b.parquet",
        config_dir / "x.yaml",
        config_dir / "y.yaml",
        state,
    ]
    empty_raw = tmp_path / "empty_raw"
    empty_config = tmp_path / "empty_config"
    empty_raw.mkdir()
    empty_config.mkdir()
    monkeypatch.setattr(tool, "RAW_DIR", empty_raw)
    monkeypatch.setattr(tool, "CONFIG_DIR", empty_config)
    assert tool.read_only_targets() == [state]


def test_compounded_series_total_loss_and_single():
    assert tool.compounded(pd.Series([0.1, -0.1])) == 1.1 * 0.9 - 1.0
    assert tool.compounded([-1.0, 0.5]) == -1.0
    assert tool.compounded([0.05]) == pytest.approx(0.05)
    assert tool.compounded(np.array([0.02, 0.02])) == 1.02 * 1.02 - 1.0


def test_own_cost_net_path_default_cost_and_first_row_free():
    import inspect

    default = inspect.signature(tool.own_cost_net_path).parameters["cost_per_unit"].default
    assert default == tool.COST_PER_UNIT == 0.0003
    weights = _weights([[1.0, 1.0], [0.0, 0.0]])
    asset_ret = _weights([[0.01, 0.01], [0.05, 0.05]])
    path = tool.own_cost_net_path(weights, asset_ret)
    assert path.iloc[0] == pytest.approx(0.02)
    assert path.iloc[1] == pytest.approx(-2.0 * 0.0003)


def test_own_cost_net_path_negative_weights_closed_form():
    weights = _weights([[-0.5, 0.25], [-0.5, -0.25]])
    asset_ret = _weights([[0.02, 0.04], [0.02, -0.04]])
    path = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.001)
    gross = [-0.5 * 0.02 + 0.25 * 0.04, -0.5 * 0.02 + -0.25 * -0.04]
    turnover = [0.0, 0.5]
    expected = [g - t * 0.001 for g, t in zip(gross, turnover)]
    assert np.allclose(path.to_numpy(), expected)


def test_rolling_compounded_window_edges_and_fail_closed():
    returns = np.array([0.01, 0.02])
    assert np.allclose(tool.rolling_compounded(returns, 2), [1.01 * 1.02 - 1.0])
    assert len(tool.rolling_compounded(returns, 5)) == 0
    assert np.allclose(tool.rolling_compounded([0.01, -0.01], 1), [0.01, -0.01])
    with pytest.raises(ValueError):
        tool.rolling_compounded(returns, 0)


def test_percentile_rank_bounds_duplicates_and_nan_target():
    values = np.array([1.0, 1.0, 2.0])
    assert tool.percentile_rank(values, 1.0) == pytest.approx(200.0 / 3.0)
    assert tool.percentile_rank(values, 0.0) == 0.0
    assert tool.percentile_rank(values, 99.0) == 100.0
    assert tool.percentile_rank([2.0], 2.0) == 100.0
    assert tool.percentile_rank([2.0], 1.0) == 0.0
    assert tool.percentile_rank(values, float("nan")) == 0.0


def test_decompose_chain_missing_layer_fails_and_extra_ignored():
    comp = {name: 0.0 for name in tool.LAYER_ORDER}
    comp["extra"] = 9.0
    result = tool.decompose_chain(comp)
    assert list(result["effects"]) == [
        "filter_effect",
        "vol_overlay_effect",
        "drawdown_overlay_effect",
        "gross_exposure_cap_effect",
    ]
    assert result["residual"] == 0.0
    for missing in ("gated", "combined"):
        broken = dict(comp)
        del broken[missing]
        with pytest.raises(KeyError):
            tool.decompose_chain(broken)


def test_layer_chain_metrics_keys_closed_forms_and_constant_sharpe():
    metrics = tool.layer_chain_metrics(_synthetic_layer_paths())
    assert list(metrics) == ["compounded", "sharpe", "max_drawdown", "effects", "residual"]
    assert metrics["compounded"]["base"] == pytest.approx(1.01 * 0.99 * 1.02 - 1.0)
    assert metrics["compounded"]["gated"] == pytest.approx(1.02 * 0.98 * 1.04 - 1.0)
    assert metrics["max_drawdown"]["base"] == pytest.approx(-0.01, abs=1e-12)
    assert abs(metrics["residual"]) <= 1e-12
    constant = {
        name: pd.Series([0.01, 0.01, 0.01]) for name in tool.LAYER_ORDER
    }
    constant_metrics = tool.layer_chain_metrics(constant)
    assert constant_metrics["sharpe"]["base"] == 0.0
    assert constant_metrics["compounded"]["base"] == pytest.approx(1.01**3 - 1.0)


def test_layer_chain_metrics_window_beyond_length_equals_full():
    paths = _synthetic_layer_paths()
    full = tool.layer_chain_metrics(paths)
    oversized = tool.layer_chain_metrics(paths, window=99)
    assert oversized["compounded"] == full["compounded"]
    sliced = tool.layer_chain_metrics(paths, window=2)
    assert sliced["compounded"]["base"] == pytest.approx(0.99 * 1.02 - 1.0)


def test_annualised_turnover_window_slice_and_degenerate():
    weights = _weights([[0.5, 0.5], [0.5, 0.5], [0.0, 0.0]])
    assert tool.annualised_turnover(weights, window=2) == pytest.approx(126.0)
    assert tool.annualised_turnover(weights, window=99) == pytest.approx(
        tool.annualised_turnover(weights)
    )
    assert tool.annualised_turnover(_weights([[0.5, 0.5]])) == 0.0
    assert tool.annualised_turnover(_weights([[0.5, 0.5], [0.5, 0.5]])) == 0.0
    assert math.isnan(tool.annualised_turnover(weights.iloc[0:0]))


def test_distribution_single_two_value_and_key_order():
    single = tool.distribution(np.array([-0.05]))
    assert list(single) == [
        "count",
        "mean",
        "median",
        "p05",
        "p95",
        "min",
        "max",
        "negative_fraction",
    ]
    assert single["count"] == 1
    assert single["mean"] == single["median"] == single["p05"] == -0.05
    assert single["negative_fraction"] == 1.0
    two = tool.distribution([0.0, 1.0])
    assert two["mean"] == two["median"] == 0.5
    assert two["p05"] == pytest.approx(0.05)
    assert two["p95"] == pytest.approx(0.95)
    mixed = tool.distribution(np.array([-1.0, 0.0, 1.0]))
    assert mixed["negative_fraction"] == pytest.approx(1.0 / 3.0)


def test_distribution_empty_fails_closed():
    with pytest.raises(IndexError):
        tool.distribution(np.array([]))


def test_layer_net_paths_cost_from_config_and_executed_reindex():
    index = pd.date_range("2020-01-01", periods=3, freq="B", tz="UTC")
    asset_ret = pd.DataFrame(
        [[0.01, 0.0], [0.0, 0.02], [-0.01, 0.01]], index=index, columns=["AAA", "BBB"]
    )
    weights = pd.DataFrame(
        [[0.5, 0.5], [0.25, 0.25], [0.0, 0.0]], index=index, columns=["AAA", "BBB"]
    )
    layers = {name: weights for name in tool.LAYER_ORDER}
    layers["asset_ret"] = asset_ret
    layers["index"] = index
    layers["net_return"] = pd.Series(
        [0.001, 0.002, 999.0], index=[index[1], index[2], index[0] + pd.Timedelta(days=30)]
    )
    config = SimpleNamespace(commission_bps=10.0, slippage_bps=10.0)
    paths = tool.layer_net_paths(layers, config)
    expected_base = tool.own_cost_net_path(weights, asset_ret, cost_per_unit=0.002)
    assert np.allclose(paths["base"].to_numpy(), expected_base.to_numpy())
    assert list(paths) == [*tool.LAYER_ORDER, "executed"]
    executed = paths["executed"]
    assert list(executed.index) == list(index)
    assert math.isnan(executed.iloc[0])
    assert executed.iloc[1] == 0.001
    assert executed.iloc[2] == 0.002
    broken = dict(layers)
    del broken["gated"]
    with pytest.raises(KeyError):
        tool.layer_net_paths(broken, config)


def test_long_sample_layers_wiring(monkeypatch):
    calls = {}
    sentinel_sim = object()
    sentinel_layers = object()
    index = pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
    close = pd.DataFrame([[100.0, 50.0], [110.0, 45.0]], index=index, columns=["AAA", "BBB"])

    def fake_run_simulation(config, start, end):
        calls["sim"] = (config, start, end)
        return sentinel_sim

    def fake_load_market_data(symbols, start, end):
        calls["load"] = (symbols, start, end)
        return close, object()

    def fake_build_layers(sim, asset_ret, config):
        calls["build"] = (sim, asset_ret, config)
        return sentinel_layers

    monkeypatch.setattr(tool, "run_simulation", fake_run_simulation)
    monkeypatch.setattr(tool, "_load_market_data", fake_load_market_data)
    monkeypatch.setattr(tool, "build_layers", fake_build_layers)
    config = SimpleNamespace(
        history_start="2000-01-01", universe=("AAA", "BBB")
    )
    sim, layers = tool.long_sample_layers(config, "2020-01-02")
    assert sim is sentinel_sim
    assert layers is sentinel_layers
    assert calls["sim"] == (config, "2000-01-01", "2020-01-02")
    assert calls["load"] == (["AAA", "BBB"], "2000-01-01", "2020-01-02")
    assert calls["build"][0] is sentinel_sim
    assert calls["build"][2] is config
    assert np.allclose(
        calls["build"][1].to_numpy(), close.pct_change().to_numpy(), equal_nan=True
    )


def test_write_report_synthetic_writes_markdown_and_json(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    report_path = reports / "long_sample_overlay_attribution_001.md"
    monkeypatch.setattr(tool, "REPORTS_DIR", reports)
    monkeypatch.setattr(tool, "REPORT_PATH", report_path)
    tool.write_report(_report_ctx())
    assert reports.is_dir()
    markdown = report_path.read_text()
    assert "| Sample (simulation engine) | 2020-01-01 .. 2020-01-03 (3 sessions) |" in markdown
    assert "| Universe | AAA, BBB |" in markdown
    assert "| Cost model | 3.0 bp per unit of weight change |" in markdown
    assert "| filter_effect | +1.000000% |" in markdown
    assert "| executed (paper record path) | -0.500000% | -0.200000 |" in markdown
    assert "**Decision (pre-registered rule):** synthetic decision text" in markdown
    f1_line = next(line for line in markdown.splitlines() if line.startswith("| F1 |"))
    f3_line = next(line for line in markdown.splitlines() if line.startswith("| F3 |"))
    assert "**PASS**" in f1_line
    assert "**FAIL**" in f3_line
    json_path = reports / "long_sample_overlay_attribution_001.json"
    raw_json = json_path.read_text()
    assert raw_json.endswith("\n")
    payload = json.loads(raw_json)
    assert list(payload) == sorted(payload)
    assert payload["sample"] == {"start": "2020-01-01", "end": "2020-01-03", "sessions": 3}
    assert payload["falsification"] == {"f1": True, "f2": True, "f3": False}
    assert payload["full"]["residual"] == 0.0
    assert payload["rolling"]["vol_overlay_effect"]["stats"]["count"] == 2
    assert payload["trailing"]["sharpe"]["executed"] == -0.2


def test_write_report_fail_branches_and_missing_ctx_fails_closed(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    report_path = reports / "out.md"
    monkeypatch.setattr(tool, "REPORTS_DIR", reports)
    monkeypatch.setattr(tool, "REPORT_PATH", report_path)
    tool.write_report(_report_ctx(f1=False, f2=False, f3=True))
    markdown = report_path.read_text()
    for label in ("F1", "F2"):
        line = next(item for item in markdown.splitlines() if item.startswith(f"| {label} |"))
        assert "**FAIL**" in line
    f3_line = next(item for item in markdown.splitlines() if item.startswith("| F3 |"))
    assert "**PASS**" in f3_line
    fresh_reports = tmp_path / "fresh"
    fresh_path = fresh_reports / "out.md"
    monkeypatch.setattr(tool, "REPORTS_DIR", fresh_reports)
    monkeypatch.setattr(tool, "REPORT_PATH", fresh_path)
    broken = _report_ctx()
    del broken["full"]
    with pytest.raises(KeyError):
        tool.write_report(broken)
    assert not fresh_path.exists()
