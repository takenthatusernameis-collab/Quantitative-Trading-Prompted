"""Hermetic tests for research/drift_invariant_check.py.

The check encodes the three falsification conditions of
``research/reports/drift_decision_20261118.md`` §7. These tests build small
synthetic states so each condition is exercised in both directions without
touching the committed paper-trading record.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.drift_invariant_check as dic
from research.drift_invariant_check import (
    DEFAULT_WINDOW,
    check_artifact_agreement,
    check_flag_reproduction,
    check_turnover_regime_coupling,
)
from src.evaluation.drift import sharpe_persistence
from src.evaluation.sharpe import sharpe_ratio

THRESHOLD = 0.5


def _history(exposures: list[float], turnovers: list[float]) -> list[dict]:
    n = len(exposures)
    dates = [f"2026-01-{i + 1:02d}" for i in range(n)]
    returns = [(-0.002 if i % 2 else -0.001) for i in range(n)]
    return [
        {
            "date": dates[i],
            "nav": 100000.0,
            "daily_return": returns[i],
            "turnover": turnovers[i],
            "regime_exposure": exposures[i],
        }
        for i in range(n)
    ]


def _state(exposures: list[float], turnovers: list[float]) -> dict:
    history = _history(exposures, turnovers)
    dates = [row["date"] for row in history]
    returns = [row["daily_return"] for row in history]
    last, prev = history[-1], history[-2]
    recent = np.asarray(returns[-DEFAULT_WINDOW:])
    flags: dict = {
        "high_turnover": {
            "value": last["turnover"],
            "threshold": THRESHOLD,
            "date": last["date"],
        },
        "low_rolling_sharpe": {
            "value": sharpe_ratio(recent),
            "threshold": 0.5,
            "date": last["date"],
            "persistence_days": int(
                sharpe_persistence(dates, returns)["streak_days"]
            ),
        },
    }
    if prev["regime_exposure"] != last["regime_exposure"]:
        flags["regime_flip"] = {
            "from": prev["regime_exposure"],
            "to": last["regime_exposure"],
            "date": last["date"],
        }
        flags["regime_persistence_low"] = {
            "value": 1,
            "threshold": 5,
            "date": last["date"],
        }
    return {
        "run_history": history,
        "drift_flags": flags,
        "cumulative_dates": dates,
        "cumulative_returns": returns,
        "previous_regime_exposure": last["regime_exposure"],
        "regime_persistence_days": 1 if "regime_flip" in flags else 2,
    }


def test_coupling_passes_on_regime_transition_day() -> None:
    history = _history([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    assert check_turnover_regime_coupling(history, THRESHOLD) == []


def test_coupling_flags_high_turnover_without_transition() -> None:
    history = _history([1.0, 1.0, 1.0], [0.01, 0.01, 0.51])
    violations = check_turnover_regime_coupling(history, THRESHOLD)
    assert len(violations) == 1
    assert "without a regime transition" in violations[0]


def test_flag_reproduction_passes_on_consistent_state() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    assert check_flag_reproduction(state, THRESHOLD) == []


def test_flag_reproduction_detects_wrong_turnover() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["high_turnover"]["value"] = 0.123
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("high_turnover" in item for item in violations)


def test_flag_reproduction_detects_missing_regime_flip() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    del state["drift_flags"]["regime_flip"]
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("regime_flip" in item for item in violations)


def test_flag_reproduction_detects_wrong_sharpe() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["low_rolling_sharpe"]["value"] = 9.99
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("low_rolling_sharpe" in item for item in violations)


def test_artifact_agreement_detects_exposure_mismatch(tmp_path: Path) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "spy_price": np.nan,
          "regime_exposure": 1.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    violations = check_artifact_agreement(state, tmp_path)
    assert any("artifact exposure" in item for item in violations)


def test_artifact_agreement_detects_nonzero_weights_at_zero_exposure(
    tmp_path: Path,
) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "spy_price": np.nan,
          "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    # The committed positions artifacts are long-format: one row per symbol with
    # a single `weight` column (src/simulation/paper_trading.py:500-503). The
    # check must fire on that schema, not only on a hypothetical `weight_*` one.
    pd.DataFrame(
        [{"symbol": "A", "weight": 0.25, "date": state["run_history"][-1]["date"]},
         {"symbol": "B", "weight": 0.25, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    violations = check_artifact_agreement(state, tmp_path)
    assert any("zero exposure" in item for item in violations)


def test_artifact_agreement_passes_when_weights_are_zero_at_zero_exposure(
    tmp_path: Path,
) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "spy_price": np.nan,
          "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [{"symbol": "A", "weight": 0.0, "date": state["run_history"][-1]["date"]},
         {"symbol": "B", "weight": 0.0, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    assert check_artifact_agreement(state, tmp_path) == []


def test_coupling_empty_and_single_history_pass() -> None:
    assert check_turnover_regime_coupling([], THRESHOLD) == []
    single = _history([1.0], [0.99])
    assert check_turnover_regime_coupling(single, THRESHOLD) == []


def test_coupling_threshold_is_strict_and_missing_fields_default() -> None:
    at_threshold = _history([1.0, 1.0], [0.01, THRESHOLD])
    assert check_turnover_regime_coupling(at_threshold, THRESHOLD) == []
    bare = [
        {"date": "2026-01-01"},
        {"date": "2026-01-02", "turnover": None},
    ]
    assert check_turnover_regime_coupling(bare, THRESHOLD) == []


def test_coupling_multiple_violations_in_session_order() -> None:
    history = _history([1.0, 1.0, 1.0, 1.0], [0.01, 0.9, 0.8, 0.7])
    violations = check_turnover_regime_coupling(history, THRESHOLD)
    assert len(violations) == 3
    assert [v.split(":")[0] for v in violations] == [
        "2026-01-02",
        "2026-01-03",
        "2026-01-04",
    ]


def test_flag_reproduction_short_history_returns_empty() -> None:
    assert check_flag_reproduction({"run_history": []}, THRESHOLD) == []
    one = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    one["run_history"] = one["run_history"][:1]
    one["drift_flags"]["high_turnover"]["value"] = 9.99
    assert check_flag_reproduction(one, THRESHOLD) == []


def test_flag_reproduction_detects_stale_flag_date() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["high_turnover"]["date"] = "2026-01-01"
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("flag date" in item for item in violations)


def test_flag_reproduction_detects_missing_high_turnover_flag() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    del state["drift_flags"]["high_turnover"]
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("but no flag stored" in item for item in violations)


def test_flag_reproduction_detects_high_turnover_flag_at_low_turnover() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.01])
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("high_turnover" in item for item in violations)


def test_flag_reproduction_detects_wrong_regime_flip_values() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["regime_flip"]["to"] = 1.0
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("regime_flip: stored" in item for item in violations)


def test_flag_reproduction_previous_exposure_mismatch_and_absent() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["previous_regime_exposure"] = 0.99
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("previous_regime_exposure" in item for item in violations)
    del state["previous_regime_exposure"]
    assert check_flag_reproduction(state, THRESHOLD) == []


def test_flag_reproduction_detects_wrong_sharpe_persistence() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["low_rolling_sharpe"]["persistence_days"] += 1
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("stored persistence" in item for item in violations)


def test_flag_reproduction_detects_low_sharpe_flag_above_threshold() -> None:
    dates = ["2026-01-01", "2026-01-02", "2026-01-03"]
    returns = [0.01, 0.011, 0.009]
    sharpe = sharpe_ratio(np.asarray(returns[-DEFAULT_WINDOW:]))
    assert sharpe >= 0.5
    history = [
        {"date": d, "daily_return": r, "turnover": 0.01, "regime_exposure": 1.0}
        for d, r in zip(dates, returns, strict=True)
    ]
    state = {
        "run_history": history,
        "drift_flags": {
            "low_rolling_sharpe": {
                "value": sharpe,
                "threshold": 0.5,
                "date": dates[-1],
                "persistence_days": int(
                    sharpe_persistence(dates, returns)["streak_days"]
                ),
            }
        },
        "cumulative_dates": dates,
        "cumulative_returns": returns,
        "previous_regime_exposure": 1.0,
        "regime_persistence_days": 2,
    }
    violations = check_flag_reproduction(state, THRESHOLD)
    assert len(violations) == 1
    assert "flag stored but recomputed Sharpe" in violations[0]


def test_flag_reproduction_appends_missing_last_cumulative_return() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["cumulative_dates"] = state["cumulative_dates"][:-1]
    state["cumulative_returns"] = state["cumulative_returns"][:-1]
    assert check_flag_reproduction(state, THRESHOLD) == []


def test_flag_reproduction_detects_bad_regime_persistence_on_flip() -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["regime_persistence_days"] = 5
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("regime_persistence_days:" in item for item in violations)
    state["regime_persistence_days"] = 1
    state["drift_flags"]["regime_persistence_low"]["value"] = 3
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("regime_persistence_low:" in item for item in violations)


def test_artifact_agreement_empty_history_and_missing_regime_file(
    tmp_path: Path,
) -> None:
    assert check_artifact_agreement({"run_history": []}, tmp_path) == [
        "run_history is empty; cannot check artifacts"
    ]
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    violations = check_artifact_agreement(state, tmp_path)
    assert violations == ["missing regime artifact regime_20260103.parquet"]


def test_artifact_agreement_missing_column_and_no_positions_file(
    tmp_path: Path,
) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame([{"date": state["run_history"][-1]["date"]}]).to_parquet(
        tmp_path / f"regime_{stamp}.parquet", index=False
    )
    violations = check_artifact_agreement(state, tmp_path)
    assert any("no regime_exposure column" in item for item in violations)
    # Zero exposure with a matching regime artifact and no positions file passes.
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    assert check_artifact_agreement(state, tmp_path) == []


def test_artifact_agreement_zero_exposure_without_weight_column(
    tmp_path: Path,
) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [{"symbol": "A", "value": 0.25, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    violations = check_artifact_agreement(state, tmp_path)
    assert any("no `weight` column" in item for item in violations)


def test_artifact_agreement_nonzero_exposure_skips_positions_check(
    tmp_path: Path,
) -> None:
    state = _state([1.0, 1.0, 1.0], [0.01, 0.01, 0.01])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "regime_exposure": 1.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [{"symbol": "A", "weight": 0.9, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    assert check_artifact_agreement(state, tmp_path) == []


def test_main_pass_and_fail_paths(tmp_path: Path, monkeypatch, capsys) -> None:
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [{"symbol": "A", "weight": 0.0, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    state_path = tmp_path / "state.yaml"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump({"alert_thresholds": {"signal_turnover_pct": THRESHOLD}})
    )
    monkeypatch.setattr(dic, "STATE_PATH", state_path)
    monkeypatch.setattr(dic, "CONFIG_PATH", config_path)
    monkeypatch.setattr(dic, "PAPER_DIR", tmp_path)
    state_path.write_text(yaml.safe_dump(state))
    assert dic.main() == 0
    out = capsys.readouterr().out
    assert "OK   high turnover implies regime transition" in out
    assert (
        "SUMMARY sessions=3 regime_transitions=1 "
        "high_turnover_sessions=1 threshold=0.5"
    ) in out
    state["drift_flags"]["high_turnover"]["value"] = 0.123
    state_path.write_text(yaml.safe_dump(state))
    assert dic.main() == 1
    out = capsys.readouterr().out
    assert "FAIL stored flags reproduce from state" in out
    assert "high_turnover: stored" in out


def test_artifact_agreement_multiple_regime_rows_uses_last(
    tmp_path: Path,
) -> None:
    """Multiple rows in regime artifact: the check uses the last row's exposure."""
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [
            {"date": state["run_history"][-1]["date"], "regime_exposure": 1.0},
            {"date": state["run_history"][-1]["date"], "regime_exposure": 0.0},
        ]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [{"symbol": "A", "weight": 0.0, "date": state["run_history"][-1]["date"]}]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    violations = check_artifact_agreement(state, tmp_path)
    assert violations == []


def test_artifact_agreement_mixed_position_weights_flags_nonzero(
    tmp_path: Path,
) -> None:
    """At zero exposure, any non-zero weight must flag even if others are zero."""
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    stamp = state["run_history"][-1]["date"].replace("-", "")
    pd.DataFrame(
        [{"date": state["run_history"][-1]["date"], "regime_exposure": 0.0}]
    ).to_parquet(tmp_path / f"regime_{stamp}.parquet", index=False)
    pd.DataFrame(
        [
            {"symbol": "A", "weight": 0.0, "date": state["run_history"][-1]["date"]},
            {"symbol": "B", "weight": 0.25, "date": state["run_history"][-1]["date"]},
        ]
    ).to_parquet(tmp_path / f"positions_{stamp}.parquet", index=False)
    violations = check_artifact_agreement(state, tmp_path)
    assert any("zero exposure" in item for item in violations)


def test_flag_reproduction_stale_regime_persistence_low_date(
    tmp_path: Path,
) -> None:
    """Stale date on regime_persistence_low flag must be detected."""
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    state["drift_flags"]["regime_persistence_low"]["date"] = "2026-01-01"
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("flag date" in item and "regime_persistence_low" in item for item in violations)


def test_coupling_consecutive_high_turnover_no_transition() -> None:
    """Multiple consecutive high-turnover days without transition each produce a violation."""
    history = _history([1.0, 1.0, 1.0, 1.0, 1.0], [0.01, 0.6, 0.7, 0.8, 0.9])
    violations = check_turnover_regime_coupling(history, THRESHOLD)
    assert len(violations) == 4
    assert [v.split(":")[0] for v in violations] == [
        "2026-01-02",
        "2026-01-03",
        "2026-01-04",
        "2026-01-05",
    ]


def test_flag_reproduction_regime_persistence_low_validated_on_flip() -> None:
    """regime_persistence_low flag value is validated only on regime flip days."""
    state = _state([1.0, 1.0, 0.0], [0.01, 0.01, 0.51])
    # On flip day, persistence should be 1
    state["drift_flags"]["regime_persistence_low"]["value"] = 5
    violations = check_flag_reproduction(state, THRESHOLD)
    assert any("regime_persistence_low: flipped session stored value" in item for item in violations)
    # Correct value should pass
    state["drift_flags"]["regime_persistence_low"]["value"] = 1
    violations = check_flag_reproduction(state, THRESHOLD)
    assert not any("regime_persistence_low" in item for item in violations)
