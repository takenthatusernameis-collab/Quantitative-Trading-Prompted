from __future__ import annotations

import hashlib
import subprocess
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "research" / "cost_gate_break_even_audit.py"
REPORT = REPO / "research" / "reports" / "cost_gate_break_even_001.md"
EXPERIMENT = REPO / "research" / "experiments" / "cost_gate_break_even_001.md"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _committed_artifact_hashes():
    import subprocess as sp

    res = sp.run(
        ["git", "ls-files", "src", "config", "research/experiments", "research/reports"],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )
    out: dict[str, str] = {}
    for rel in res.stdout.splitlines():
        rel = rel.strip()
        if not rel:
            continue
        path = REPO / rel
        if path.is_file():
            out[rel] = _sha256(path)
    return out


def _fingerprint(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            try:
                out[str(path.relative_to(REPO))] = _sha256(path)
            except (OSError, ValueError):
                continue
    return out


def _run_tool(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *extra],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
    )


def test_tool_runs_and_passes():
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout


def test_artifacts_exist():
    assert REPORT.exists()
    assert EXPERIMENT.exists()


def test_published_values_reproduced_at_3bp():
    from research import cost_gate_break_even_audit as audit

    payload = audit.run_audit()
    # Check the regression conditions
    assert abs(payload["candidates"]["tsmomentum_spytrend_001"]["wf_mean_at_3bp"] - 0.9473074720246092) <= 1e-9 or abs(payload["candidates"]["tsmomentum_spytrend_001"]["wf_mean_at_3bp"] - 0.9473) <= 1e-9
    assert abs(payload["candidates"]["csmomentum_001"]["wf_mean_backtest_at_3bp"] - 0.6975243375140185) <= 1e-9 or abs(payload["candidates"]["csmomentum_001"]["wf_mean_backtest_at_3bp"] - 0.697524) <= 1e-6
    assert abs(payload["candidates"]["csmomentum_001"]["wf_mean_canonical_at_3bp"] - 0.8403888341999609) <= 1e-9 or abs(payload["candidates"]["csmomentum_001"]["wf_mean_canonical_at_3bp"] - 0.840389) <= 1e-6
    assert abs(payload["candidates"]["sectorrotation_001"]["wf_mean_at_3bp"] - 0.8472432934255264) <= 1e-9 or abs(payload["candidates"]["sectorrotation_001"]["wf_mean_at_3bp"] - 0.847243) <= 1e-6


def test_report_references_get_cost_params():
    text = REPORT.read_text()
    assert "get_cost_params()" in text or "3.0 bp" in text
    from src.backtest.engine import get_cost_params
    assert get_cost_params() == (0.0001, 0.0002)


def test_gate_flip_monotonic_or_reported():
    from research import cost_gate_break_even_audit as audit

    payload = audit.run_audit()
    for data in payload["candidates"].values():
        assert "gate1_flip_bps" in data
        assert "gate2_flip_bps" in data
        assert "gate3_flip_bps" in data


def test_data_and_config_unchanged():
    before_data = _fingerprint(REPO / "data")
    before_config = _fingerprint(REPO / "config")
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    assert _fingerprint(REPO / "data") == before_data
    assert _fingerprint(REPO / "config") == before_config


def test_committed_artifacts_unchanged():
    before = _committed_artifact_hashes()
    result = _run_tool()
    assert result.returncode == 0, result.stderr
    after = _committed_artifact_hashes()
    assert after == before


def test_determinism():
    r1 = _run_tool()
    assert r1.returncode == 0
    t1 = REPORT.read_text()
    e1 = EXPERIMENT.read_text()
    r2 = _run_tool()
    assert r2.returncode == 0
    t2 = REPORT.read_text()
    e2 = EXPERIMENT.read_text()
    assert t1 == t2
    assert e1 == e2


def test_fails_closed_missing_input(tmp_path, monkeypatch):
    from research import cost_gate_break_even_audit as audit

    monkeypatch.setattr(audit, "RAW_DIR", tmp_path / "missing")
    assert audit.compute_bid_ask_floor() == {"per_symbol": {}, "aggregate": {}}
    with pytest.raises(FileNotFoundError):
        audit.sha256_file(tmp_path / "missing.parquet")


def _synth_payload(aggregate):
    from research import cost_gate_break_even_audit as audit

    def gates(mean, trades):
        return [
            {"observed": mean, "status": "PASS" if mean >= 0.9 else "FAIL"},
            {"observed": 0.6, "status": "PASS"},
            {"observed": trades, "status": "PASS" if trades > 100 else "FAIL"},
        ]

    return {
        "candidates": {
            "tsmomentum_spytrend_001": {
                "wf_mean_at_3bp": 0.947307,
                "gates_at_3bp": gates(0.947307, 500),
                "gate1_flip_bps": 12.5,
                "gate2_flip_bps": None,
                "gate3_flip_bps": float("inf"),
            },
            "csmomentum_001": {
                "wf_mean_backtest_at_3bp": 0.697524,
                "wf_mean_canonical_at_3bp": 0.840389,
                "gates_at_3bp": gates(0.697524, 200),
                "gate1_flip_bps": None,
                "gate2_flip_bps": 5.0,
                "gate3_flip_bps": 6.0,
            },
            "sectorrotation_001": {
                "wf_mean_at_3bp": 0.847243,
                "gates_at_3bp": gates(0.847243, 300),
                "gate1_flip_bps": 2.0,
                "gate2_flip_bps": 3.0,
                "gate3_flip_bps": 4.0,
            },
        },
        "bid_ask_floor": {"per_symbol": {}, "aggregate": aggregate},
        "gates": {
            "wf_mean": audit.GATE_WF_MEAN_MIN,
            "pos_fold_rate": audit.GATE_POSITIVE_FOLD_RATE_MIN,
            "pooled_trades": audit.GATE_POOLED_TRADES_MIN,
        },
        "cost_params": {"commission_slippage": (0.0001, 0.0002), "rf": 0.01},
        "pre_registration": {
            "candidates": audit.CANDIDATES,
            "spread_percentiles": audit.SPREAD_PERCENTILES,
            "falsification": audit.FALSIFICATION,
        },
    }


def test_synth_frozen_constants_and_paths():
    from research import cost_gate_break_even_audit as audit

    assert audit.CANDIDATES == [
        "tsmomentum_spytrend_001",
        "csmomentum_001",
        "sectorrotation_001",
    ]
    assert audit.GATE_WF_MEAN_MIN == 0.9
    assert audit.GATE_POSITIVE_FOLD_RATE_MIN == 0.5
    assert audit.GATE_POOLED_TRADES_MIN == 100
    assert audit.SPREAD_PERCENTILES == [10, 25, 50]
    assert audit.PUBLISHED == {
        "tsmomentum_spytrend_001": {"wf_mean": 0.9473},
        "csmomentum_001": {
            "wf_mean_backtest": 0.697524,
            "wf_mean_canonical": 0.840389,
        },
        "sectorrotation_001": {"wf_mean": 0.847243},
    }
    assert "bid-ask floor" in audit.FALSIFICATION
    assert audit.OUT_REPORT == audit.REPORTS_DIR / "cost_gate_break_even_001.md"
    assert audit.OUT_EXP == audit.EXPERIMENTS_DIR / "cost_gate_break_even_001.md"
    assert audit.RAW_DIR == audit.REPO_ROOT / "data" / "raw"
    assert isinstance(audit._CACHE, dict)


def test_synth_fail_and_sha256_file_vectors(tmp_path):
    from research import cost_gate_break_even_audit as audit

    assert issubclass(audit.AuditError, RuntimeError)
    with pytest.raises(audit.AuditError, match="plain failure"):
        audit.fail("plain failure")
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert audit.sha256_file(empty) == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    abc = tmp_path / "abc.bin"
    abc.write_bytes(b"abc")
    assert audit.sha256_file(abc) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_synth_fingerprint_tmp_tree_scope_and_missing_root(tmp_path, monkeypatch):
    from research import cost_gate_break_even_audit as audit

    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    assert audit.fingerprint(tmp_path / "nope") == {}
    (tmp_path / "a.txt").write_text("1")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.txt").write_text("22")
    out = audit.fingerprint(tmp_path)
    assert list(out) == ["a.txt", "sub/b.txt"]
    assert out["a.txt"] == audit.sha256_file(tmp_path / "a.txt")
    before = out["sub/b.txt"]
    (sub / "b.txt").write_text("changed")
    assert audit.fingerprint(tmp_path)["sub/b.txt"] != before


def test_synth_gate_ok_boundaries():
    from research import cost_gate_break_even_audit as audit

    assert audit._gate_ok(None, 0) is None
    assert audit._gate_ok([], 0) is None
    assert audit._gate_ok([{"observed": 1.0}], 5) is None
    assert audit._gate_ok([{"observed": 0.9}], 0) is True
    assert audit._gate_ok([{"observed": 0.899999}], 0) is False
    assert audit._gate_ok([{}, {"observed": 0.5}], 1) is True
    assert audit._gate_ok([{}, {"observed": 0.499999}], 1) is False
    assert audit._gate_ok([{}, {}, {"observed": 100}], 2) is False
    assert audit._gate_ok([{}, {}, {"observed": 101}], 2) is True
    gates = [
        {},
        {},
        {},
        {"observed": 0.0, "status": "PASS"},
        {"observed": 0.0, "status": "FAIL"},
    ]
    assert audit._gate_ok(gates, 3) is True
    assert audit._gate_ok(gates, 4) is False
    with pytest.raises(KeyError):
        audit._gate_ok([{}, {}, {}, {"status": "PASS"}], 3)


def test_synth_find_gate_flip_never_passes_and_still_passing():
    from research import cost_gate_break_even_audit as audit

    calls_never = []

    def never(cost_frac):
        calls_never.append(cost_frac)
        return {"gates": [{"observed": 0.0}]}

    assert audit.find_gate_flip(never, 0) is None
    assert calls_never == [0.0]
    calls_still = []

    def still(cost_frac):
        calls_still.append(cost_frac)
        return {"gates": [{"observed": 2.0}]}

    assert audit.find_gate_flip(still, 0) == float("inf")
    assert calls_still == [0.0, 30.0 / 10000.0]


def test_synth_find_gate_flip_bisection_and_exception():
    from research import cost_gate_break_even_audit as audit

    def flipping(cost_frac):
        bps = cost_frac * 10000.0
        return {"gates": [{"observed": 1.0 - bps * 0.01}]}

    assert audit.find_gate_flip(flipping, 0) == pytest.approx(10.0, abs=1e-3)

    def boom(cost_frac):
        raise RuntimeError("nope")

    assert audit.find_gate_flip(boom, 0) is None
    assert audit.find_gate_flip(lambda c: {"gates": []}, 0) is None


def test_synth_compute_bid_ask_floor_tmp_parquet(tmp_path, monkeypatch):
    from research import cost_gate_break_even_audit as audit

    monkeypatch.setattr(audit, "RAW_DIR", tmp_path)
    idx = pd.date_range("2024-01-01", periods=5, freq="D")
    diffs = [1.0, 2.0, 3.0, 4.0, 5.0]
    pd.DataFrame(
        {"Close": [100.0] * 5, "High": [100.0 + d for d in diffs],
         "Low": [100.0] * 5},
        index=idx,
    ).to_parquet(tmp_path / "AAA.parquet")
    pd.DataFrame(
        {"Close": [100.0] * 5, "High": [102.0] * 5, "Low": [100.0] * 5},
        index=idx,
    ).to_parquet(tmp_path / "BBB.parquet")
    pd.DataFrame(
        {"Close": [100.0] * 5, "High": [101.0] * 5}, index=idx
    ).to_parquet(tmp_path / "CCC.parquet")
    pd.DataFrame(
        columns=["Close", "High", "Low"], index=idx[:0]
    ).to_parquet(tmp_path / "DDD.parquet")
    pd.DataFrame(
        {"Close": [0.0] * 5, "High": [101.0] * 5, "Low": [100.0] * 5},
        index=idx,
    ).to_parquet(tmp_path / "EEE.parquet")
    (tmp_path / "FFF.parquet").write_bytes(b"not a parquet file")
    out = audit.compute_bid_ask_floor()
    assert set(out["per_symbol"]) == {"AAA", "BBB"}
    assert out["per_symbol"]["AAA"]["p50"] == pytest.approx(0.03)
    assert out["per_symbol"]["AAA"]["p10"] == pytest.approx(0.014)
    assert out["per_symbol"]["BBB"]["p50"] == pytest.approx(0.02)
    assert out["aggregate"]["p50"] == pytest.approx(0.025)


def _install_fake_tsmom_module(monkeypatch, captured):
    fake = types.ModuleType("research.tsmomentum_walkforward_embargo_audit")
    fake.LOOKBACK = 2
    fake.SKIP = 1
    fake.TOP_FRACTION = 0.5
    fake.SPY_SMA_WINDOW = 2

    def fake_build_weights(close, lookback=None, skip=None, top_fraction=None):
        captured["bw"] = (lookback, skip, top_fraction)
        return pd.DataFrame(
            {"SPY": [1.0] * len(close), "AAA": [0.5] * len(close)},
            index=close.index,
        )

    def fake_apply(daily_ret, weights, exposure_factor=None,
                   commission_bps=None, slippage_bps=None):
        captured["apply"] = (
            commission_bps,
            slippage_bps,
            list(exposure_factor),
        )
        return weights, daily_ret, None

    fake.build_weights = fake_build_weights
    fake._apply_overlay = fake_apply
    monkeypatch.setitem(
        sys.modules, "research.tsmomentum_walkforward_embargo_audit", fake
    )


def _synth_close():
    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    return pd.DataFrame(
        {
            "SPY": [100.0, 101.0, 99.0, 102.0],
            "AAA": [10.0, 11.0, 12.0, 13.0],
        },
        index=idx,
    )


def test_synth_tsmom_build_path_cost_split(monkeypatch):
    from research import cost_gate_break_even_audit as audit

    captured = {}
    _install_fake_tsmom_module(monkeypatch, captured)
    net_ret, weights = audit.tsmom_build_path_with_cost(
        _synth_close(), 0.0003
    )
    assert captured["bw"] == (2, 1, 0.5)
    comm, slip, exposure = captured["apply"]
    assert comm == pytest.approx(0.0001)
    assert slip == pytest.approx(0.0002)
    assert exposure == [0.0, 1.0, 0.0, 1.0]
    assert net_ret is not None and weights is not None


def test_synth_tsmom_build_path_zero_default_cost_split_halved(monkeypatch):
    from research import cost_gate_break_even_audit as audit

    captured = {}
    _install_fake_tsmom_module(monkeypatch, captured)
    monkeypatch.setattr(audit, "get_cost_params", lambda: (0.0, 0.0))
    audit.tsmom_build_path_with_cost(_synth_close(), 0.0003)
    comm, slip, _exposure = captured["apply"]
    assert comm == pytest.approx(0.00015)
    assert slip == pytest.approx(0.00015)


def test_synth_gate_metrics_cache_hits(monkeypatch):
    from research import cost_gate_break_even_audit as audit

    tsmom_sentinel = {"kind": "tsmom"}
    csmom_sentinel = {"kind": "csmom"}
    sector_sentinel = {"kind": "sector"}
    monkeypatch.setattr(
        audit,
        "_CACHE",
        {
            ("tsmom", float(3.0 / 10000.0)): tsmom_sentinel,
            ("csmom", float(3.0 / 10000.0)): csmom_sentinel,
            ("sector", float(1.0 / 10000.0)): sector_sentinel,
        },
    )
    assert audit.tsmom_gate_metrics_at_cost_full(3.0 / 10000.0) is tsmom_sentinel
    assert audit.csmom_gate_metrics_at_cost_full(3.0 / 10000.0) is csmom_sentinel
    assert audit.sector_gate_metrics_at_cost_full(1.0 / 10000.0) is sector_sentinel


def test_synth_sector_gate_metrics_empty_and_boundary(monkeypatch):
    import math

    import research.sectorrotation_long_sample_feasibility as sec
    from research import cost_gate_break_even_audit as audit

    idx = pd.date_range("2024-01-01", periods=3, freq="D")
    close = pd.DataFrame({"AAA": [1.0, 1.1, 1.2]}, index=idx)
    weights = pd.DataFrame({"AAA": [1.0, 1.0, 1.0]}, index=idx)
    net = pd.Series([0.01, 0.02, 0.03], index=idx)
    turnover = pd.Series([0.0, 0.0, 0.0], index=idx)
    monkeypatch.setattr(
        sec, "portfolio_returns",
        lambda c, w, cost: (net, turnover),
    )
    monkeypatch.setattr(
        audit,
        "_CACHE",
        {"sector_data": {"close": close, "weights": weights, "splits": []}},
    )
    monkeypatch.setattr(
        sec, "evaluate_walkforward",
        lambda n, t, s: [{"test_sharpe": float("nan"), "test_trades": 5}],
    )
    empty = audit.sector_gate_metrics_at_cost_full(0.0001)
    assert empty["gates"] == [] and empty["summary"] == {}
    assert math.isnan(empty["wf_mean"])

    monkeypatch.setattr(
        audit,
        "_CACHE",
        {"sector_data": {"close": close, "weights": weights, "splits": []}},
    )
    monkeypatch.setattr(
        sec,
        "evaluate_walkforward",
        lambda n, t, s: [
            {"test_sharpe": 1.0, "test_trades": 50},
            {"test_sharpe": 0.8, "test_trades": 50},
        ],
    )
    filled = audit.sector_gate_metrics_at_cost_full(0.0001)
    assert filled["wf_mean"] == pytest.approx(0.9)
    assert [g["status"] for g in filled["gates"]] == ["PASS", "PASS", "FAIL"]
    assert [g["gate"] for g in filled["gates"]] == [
        "wf_mean_oos_sharpe",
        "positive_fold_rate",
        "pooled_oos_trades",
    ]
    assert filled["gates"][0]["margin"] == pytest.approx(0.0, abs=1e-12)
    assert filled["total_trades"] == 100


def test_synth_render_report_and_experiment_branches():
    from research import cost_gate_break_even_audit as audit

    payload = _synth_payload({"p10": 0.001, "p25": 0.002, "p50": 0.003})
    report = audit.render_report(payload)
    assert report.startswith("# Cost Gate Break-Even Audit")
    assert "commission=1.0 bp, slippage=2.0 bp (total 3.0 bp/unit)" in report
    assert "| p50 | 30.00 bp |" in report
    assert "tsmomentum_spytrend_001 (incumbent)" in report
    assert "gate1=12.5" in report
    empty_report = audit.render_report(_synth_payload({}))
    assert "- No data available" in empty_report
    experiment = audit.render_experiment(payload)
    assert "CANDIDATES:" not in experiment
    assert "tsmomentum_spytrend_001" in experiment
    assert "tsmom wf_mean @3bp: 0.947307" in experiment
    assert "csmom wf_mean backtest @3bp: 0.697524" in experiment
    assert "sector wf_mean @3bp: 0.847243" in experiment


def test_synth_main_audit_error_returns_2_no_write(tmp_path, monkeypatch, capsys):
    from research import cost_gate_break_even_audit as audit

    def boom():
        raise audit.AuditError("synthetic boom")

    monkeypatch.setattr(audit, "run_audit", boom)
    report_out = tmp_path / "r.md"
    exp_out = tmp_path / "e.md"
    rc = audit.main(
        ["--report-out", str(report_out), "--experiment-out", str(exp_out)]
    )
    assert rc == 2
    assert "ERROR: synthetic boom" in capsys.readouterr().err
    assert not report_out.exists() and not exp_out.exists()


def test_synth_main_success_writes_tmp_outputs(tmp_path, monkeypatch, capsys):
    from research import cost_gate_break_even_audit as audit

    payload = _synth_payload({"p10": 0.001, "p25": 0.002, "p50": 0.003})
    monkeypatch.setattr(audit, "run_audit", lambda: payload)
    report_out = tmp_path / "nested" / "r.md"
    exp_out = tmp_path / "nested2" / "e.md"
    rc = audit.main(
        ["--report-out", str(report_out), "--experiment-out", str(exp_out)]
    )
    assert rc == 0
    assert "OVERALL: PASS" in capsys.readouterr().out
    assert report_out.read_text() == audit.render_report(payload)
    assert exp_out.read_text() == audit.render_experiment(payload)


def test_synth_run_audit_tsmom_failure_fails_closed(monkeypatch):
    from research import cost_gate_break_even_audit as audit

    monkeypatch.setattr(audit, "fingerprint", lambda root: {})
    monkeypatch.setattr(audit, "tracked_artifact_hashes", dict)
    monkeypatch.setattr(
        audit,
        "compute_bid_ask_floor",
        lambda: {"per_symbol": {}, "aggregate": {}},
    )

    def boom(cost_frac):
        raise ValueError("boom")

    monkeypatch.setattr(audit, "tsmom_gate_metrics_at_cost_full", boom)
    with pytest.raises(audit.AuditError, match="tsmom failed: boom"):
        audit.run_audit()


def test_synth_tracked_artifact_hashes_git_branches(tmp_path, monkeypatch):
    from research import cost_gate_break_even_audit as audit

    def failing_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="x")

    monkeypatch.setattr(subprocess, "run", failing_run)
    assert audit.tracked_artifact_hashes() == {}

    monkeypatch.setattr(audit, "REPO_ROOT", tmp_path)
    src_file = tmp_path / "src" / "x.py"
    src_file.parent.mkdir()
    src_file.write_text("x = 1\n")

    def ok_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, 0, stdout="src/x.py\n\n  src/missing.py  \n", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", ok_run)
    assert audit.tracked_artifact_hashes() == {
        "src/x.py": audit.sha256_file(src_file)
    }
