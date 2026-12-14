"""Regression guard for research/sharpe_convention_audit.py.

That script is the read-only audit cited by the monitoring/governance reports
(``monitoring_cycle_861``, ``rolling_63d_gate_refresh_001``,
``go_no_go_evaluation_002``, ``psr_feasibility_001``) as reproducing every
published Sharpe/PSR number from the committed state alone, including the
promotion-gate table imported from ``config/promotion_gates.yaml``. It had no
test coverage at all, so a regression in its legacy (pre-Cycle-861) estimator
or in its pinned baseline constants could silently rewrite the historical
numbers those reports quote. These tests pin, on synthetic series only:

- ``legacy_safe_sharpe`` closed form (arithmetic, 2% rf) and its fail-closed
  ``None`` on degenerate input (len < 2, zero/NaN std);
- ``legacy_bootstrap_sharpe`` determinism under the pinned seed;
- ``legacy_mixed_psr`` / ``canonical_psr`` result contracts (keys, ranges,
  geometric vs canonical observed Sharpe);
- the pinned constants the published numbers depend on.

The tests never read the canonical state, never write anything, and never
touch ``data/raw`` or the network.
"""

from __future__ import annotations

import inspect
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import sharpe_convention_audit as audit
from src.evaluation.sharpe import sharpe_ratio


def _series(n: int = 120, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0.001, 0.01, n)


def test_legacy_safe_sharpe_matches_closed_form() -> None:
    sample = np.array([0.01, -0.005, 0.02, 0.0, -0.01, 0.015] * 4)
    expected = (sample.mean() - 0.02 / 252.0) * 252 / (
        sample.std(ddof=1) * math.sqrt(252)
    )
    assert audit.legacy_safe_sharpe(sample) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    "sample",
    [
        np.array([]),
        np.array([0.01]),
        np.full(10, 0.01),
        np.array([0.01, np.nan, -0.01]),
    ],
)
def test_legacy_safe_sharpe_fails_closed_on_degenerate_input(sample) -> None:
    assert audit.legacy_safe_sharpe(sample) is None


def test_legacy_bootstrap_sharpe_deterministic_under_seed() -> None:
    returns = _series()
    first = audit.legacy_bootstrap_sharpe(returns, n_samples=50, seed=audit.PSR_SEED)
    second = audit.legacy_bootstrap_sharpe(returns, n_samples=50, seed=audit.PSR_SEED)
    assert len(first) == 50
    assert np.all(np.isfinite(first))
    assert np.array_equal(first, second)


def test_legacy_mixed_psr_uses_geometric_numerator() -> None:
    returns = _series()
    result = audit.legacy_mixed_psr(returns)
    ann_return = float((1.0 + returns).prod() ** (252 / len(returns)) - 1.0)
    ann_vol = float(np.std(returns, ddof=1)) * math.sqrt(252)
    assert set(result) == {
        "sharpe_observed",
        "sharpe_se",
        "psr_normal",
        "psr_empirical",
    }
    assert result["sharpe_observed"] == pytest.approx(
        (ann_return - 0.02) / ann_vol, rel=1e-12
    )
    assert result["sharpe_se"] > 0
    assert 0.0 <= result["psr_normal"] <= 1.0
    assert 0.0 <= result["psr_empirical"] <= 1.0


def test_canonical_psr_uses_canonical_observed_sharpe() -> None:
    returns = _series()
    result = audit.canonical_psr(returns)
    assert result["sharpe_observed"] == pytest.approx(sharpe_ratio(returns), rel=1e-12)
    assert result["sharpe_se"] > 0
    assert 0.0 <= result["psr_normal"] <= 1.0
    assert 0.0 <= result["psr_empirical"] <= 1.0
    assert result["ci_lower"] <= result["bootstrap_mean"] <= result["ci_upper"] or (
        result["ci_lower"] <= result["ci_upper"]
    )


def test_pinned_baseline_constants() -> None:
    # Published PSR/promotion numbers in the cited reports depend on these
    # exact values; a silent change rewrites history without any code error.
    assert audit.BACKTEST_TARGET == 1.4178
    assert audit.PSR_SEED == 20240101
    assert audit.BOOTSTRAP_SAMPLES == 1000
    assert audit.BLOCK_SIZE == 22


def test_legacy_safe_sharpe_near_constant_std_below_threshold() -> None:
    # std > 0 but < 1e-12 triggers the near-degenerate guard (line ~70)
    sample = np.array([0.01, 0.01 + 5e-13])
    assert audit.legacy_safe_sharpe(sample) is None


@pytest.mark.parametrize("n_samples", [1, 5])
def test_legacy_bootstrap_sharpe_all_degenerate_pads_to_count(n_samples: int) -> None:
    # every bootstrap block is constant -> legacy_safe_sharpe returns None ->
    # the padding branch extends the result list to n_samples entries
    result = audit.legacy_bootstrap_sharpe(np.full(50, 0.01), n_samples=n_samples)
    assert len(result) == n_samples
    assert all(v is None for v in result)


def test_legacy_safe_sharpe_negative_mean_closed_form() -> None:
    sample = np.array([-0.02, -0.01, -0.03, -0.02, -0.01, -0.025])
    rf_daily = 0.02 / 252.0
    expected = (sample.mean() - rf_daily) * 252 / (
        sample.std(ddof=1) * math.sqrt(252)
    )
    result = audit.legacy_safe_sharpe(sample)
    assert result == pytest.approx(expected, rel=1e-12)
    assert result < 0


# --- synthetic extensions (corrective 338: completes imports added by 337) ---


def test_state_and_config_path_pins() -> None:
    assert audit.STATE_PATH == (
        REPO_ROOT / "data" / "processed" / "paper_trading_state.yaml"
    )
    assert audit.CONFIG_PATH == REPO_ROOT / "config" / "paper_trading_config.yaml"
    sig = inspect.signature(audit.legacy_bootstrap_sharpe)
    assert sig.parameters["n_samples"].default == 1000
    assert sig.parameters["block_size"].default == 22
    assert sig.parameters["seed"].default == 20240101
    assert inspect.signature(audit.report_record).parameters["is_current"].default is False


def test_legacy_safe_sharpe_accepts_list_input() -> None:
    sample = [0.01, -0.005, 0.02, 0.0]
    assert audit.legacy_safe_sharpe(sample) == pytest.approx(  # type: ignore[arg-type]
        audit.legacy_safe_sharpe(np.array(sample))
    )


def test_legacy_bootstrap_partial_padding_uses_full_series_value(monkeypatch) -> None:
    calls = {"n": 0}

    def fake(_sample):
        calls["n"] += 1
        # 4 bootstrap draws: 1 valid, 3 None -> valid fraction 0.25 < 0.5,
        # so padding evaluates legacy_safe_sharpe(full array) once => 3.0.
        return 2.0 if calls["n"] == 1 else (None if calls["n"] <= 4 else 3.0)

    monkeypatch.setattr(audit, "legacy_safe_sharpe", fake)
    result = audit.legacy_bootstrap_sharpe(_series(50), n_samples=4, seed=1)
    assert result.tolist() == [2.0, 3.0, 3.0, 3.0]
    assert calls["n"] == 5


def test_load_state_round_trip_and_empty_yaml(tmp_path, monkeypatch) -> None:
    target = tmp_path / "state.yaml"
    target.write_text(yaml.safe_dump({"cumulative_returns": [0.01], "x": 2}))
    monkeypatch.setattr(audit, "STATE_PATH", target)
    assert audit.load_state() == {"cumulative_returns": [0.01], "x": 2}
    target.write_text("")
    assert audit.load_state() == {}


def test_truncated_state_slices_all_fields(monkeypatch) -> None:
    fake = SimpleNamespace(
        cumulative_returns=[0.1] * 5,
        cumulative_dates=[f"2026-01-0{i}" for i in range(5)],
        cumulative_pnl=[1.0] * 5,
        run_history=[{"n": i} for i in range(5)],
    )
    monkeypatch.setattr(
        audit.PaperTradingState,
        "from_yaml",
        classmethod(lambda cls, path: fake),
    )
    state = {
        "cumulative_returns": [0.1, 0.2, 0.3],
        "cumulative_dates": ["2026-01-01", "2026-01-02", "2026-01-03"],
        "cumulative_pnl": [10.0, 20.0, 30.0],
        "run_history": [{"a": 1}, {"a": 2}, {"a": 3}],
    }
    out = audit.truncated_state(state, 2)
    assert out.cumulative_returns == [0.1, 0.2]
    assert out.cumulative_dates == ["2026-01-01", "2026-01-02"]
    assert out.cumulative_pnl == [10.0, 20.0]
    assert out.run_history == [{"a": 1}, {"a": 2}]


def _fake_psrs(monkeypatch):
    canon = {
        "sharpe_observed": 0.5, "sharpe_se": 0.2, "psr_normal": 0.6,
        "psr_empirical": 0.55, "bootstrap_mean": 0.45,
        "ci_lower": 0.1, "ci_upper": 0.9,
    }
    legacy = {
        "sharpe_observed": 0.4, "sharpe_se": 0.25,
        "psr_normal": 0.4, "psr_empirical": 0.3,
    }
    monkeypatch.setattr(audit, "canonical_psr", lambda r: dict(canon))
    monkeypatch.setattr(audit, "legacy_mixed_psr", lambda r: dict(legacy))
    return canon, legacy


def test_report_record_stored_flag_current_only(capsys, monkeypatch) -> None:
    returns = _series(80)
    dates = [f"2026-01-{i + 1:02d}" for i in range(80)]
    stored = float(audit.sharpe_ratio(returns[-63:]))
    state = {"drift_flags": {"low_rolling_sharpe": {"value": stored}}}
    _fake_psrs(monkeypatch)
    out = audit.report_record("label", returns, dates, state, is_current=True)
    text = capsys.readouterr().out
    assert "stored low_rolling_sharpe flag" in text
    assert "equals canonical trailing 63d: True" in text
    assert "scale-consistent sensitivity" in text
    assert out["canonical_full"] == pytest.approx(float(audit.sharpe_ratio(returns)))
    assert out["canonical_roll"] == pytest.approx(stored)
    # Non-current record never prints the stored flag.
    audit.report_record("label", returns, dates, state, is_current=False)
    assert "stored low_rolling_sharpe" not in capsys.readouterr().out


def test_report_record_no_stored_flag_when_absent(capsys, monkeypatch) -> None:
    returns = _series(80)
    dates = [f"2026-01-{i + 1:02d}" for i in range(80)]
    _fake_psrs(monkeypatch)
    out = audit.report_record("label", returns, dates, {}, is_current=True)
    assert "stored low_rolling_sharpe flag" not in capsys.readouterr().out
    assert set(out) == {
        "canonical", "legacy", "canonical_full", "canonical_roll",
        "backtest_scale_roll",
    }


def test_report_gates_prints_and_builds_config(capsys, monkeypatch) -> None:
    captured = {}
    gate = SimpleNamespace(name="psr", value=0.7, threshold=0.9, pass_fail="FAIL")
    result = SimpleNamespace(
        gates=[gate], psr_zone="strong", failed_gates=1,
        decision="NO_GO", sharpe_convention="canonical_v1",
    )

    def fake_eval(state, config, go_no_go_config=None):
        captured.update(state=state, config=config, gng=go_no_go_config)
        return result

    monkeypatch.setattr(audit, "evaluate_go_no_go", fake_eval)
    cfg = SimpleNamespace(
        go_no_go_min_days=126, go_no_go_target_sharpe=0.9,
        go_no_go_max_dd_threshold=0.2,
    )
    sentinel_cfg = object()
    audit.report_gates("lbl", sentinel_cfg, cfg)  # type: ignore[arg-type]
    text = capsys.readouterr().out
    assert "psr_zone=strong failed_gates=1" in text
    assert "decision: NO_GO" in text and "sharpe_convention: canonical_v1" in text
    assert captured["state"] is sentinel_cfg and captured["config"] is cfg
    assert captured["gng"].min_days == 126
    assert captured["gng"].target_sharpe == 0.9
    assert captured["gng"].max_dd_threshold == 0.2


def test_main_composition_and_444_split(capsys, monkeypatch) -> None:
    returns = [0.01] * 3 + [0.02] * 2  # 3 sessions <= 2026-10-09
    dates = ["2026-10-08", "2026-10-09", "2026-10-09", "2026-10-10", "2026-10-11"]
    state = {
        "cumulative_returns": returns, "cumulative_dates": dates,
        "last_run_date": "2026-10-11",
    }
    calls = []
    monkeypatch.setattr(audit, "load_state", lambda: state)
    monkeypatch.setattr(
        audit, "report_record",
        lambda label, r, d, s, is_current=False: calls.append(
            ("record", label, len(r), len(d), is_current)
        ),
    )
    monkeypatch.setattr(
        audit, "report_gates", lambda label, s, c: calls.append(("gates", label))
    )
    monkeypatch.setattr(
        audit, "truncated_state", lambda s, n: calls.append(("trunc", n)) or "TRUNC"
    )
    monkeypatch.setattr(
        audit.PaperTradingConfig, "from_paper_config_yaml",
        classmethod(lambda cls, p: ("cfg", p)),
    )
    monkeypatch.setattr(
        audit.PaperTradingState, "from_yaml",
        classmethod(lambda cls, p: ("state", p)),
    )
    assert audit.main() == 0
    text = capsys.readouterr().out
    assert "Sharpe convention audit (read-only)" in text
    assert calls[0][0] == "record" and calls[0][2:] == (5, 5, True)
    assert ("gates", "committed record") in calls
    assert ("trunc", 3) in calls
    assert any(c[0] == "record" and c[2:] == (3, 3, False) for c in calls)
    assert ("gates", "444-session record") in calls
