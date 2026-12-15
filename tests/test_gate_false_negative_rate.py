"""Offline tests for the promotion-gate false-negative-rate helpers.

No network, no data mutation: every test uses synthetic series.
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.gate_false_negative_rate as tool


def test_rolling_sharpe_matches_direct_computation():
    rng = np.random.default_rng(20240101)
    returns = rng.normal(0.0004, 0.009, size=200)
    values = tool.rolling_sharpe_values(returns, window=63)
    assert values.size == returns.size - 63 + 1
    manual = [
        float(np.mean(returns[i : i + 63]) * 252 / (np.std(returns[i : i + 63], ddof=1) * np.sqrt(252)))
        for i in range(returns.size - 62)
    ]
    assert np.allclose(values, manual, atol=1e-9)


def test_zero_dispersion_windows_score_zero():
    returns = np.zeros(100)
    values = tool.rolling_sharpe_values(returns, window=63)
    assert np.all(values == 0.0)
    assert tool.zero_dispersion_windows(returns, window=63) == returns.size - 62


def test_failure_rate_counts_strictly_below():
    values = np.array([0.0, 0.5, 0.9, 1.5])
    payload = tool.failure_rate(values, 0.9)
    assert payload["failures"] == 2
    assert abs(payload["rate"] - 0.5) < 1e-12
    assert payload["effective_independent_windows"] == values.size / tool.WINDOW


def test_failure_rate_standard_error_shrinks_with_n():
    values = np.concatenate([np.zeros(50), np.ones(950)])
    payload = tool.failure_rate(values, 0.9)
    assert payload["failures"] == 50
    assert payload["stderr_independent_window_approx"] > 0.0
    assert payload["effective_independent_windows"] == values.size / tool.WINDOW


def test_percentile_rank_is_inclusive():
    values = np.array([-1.0, 0.0, 1.0, 2.0])
    assert tool.percentile_rank(values, 2.0) == 100.0
    assert tool.percentile_rank(values, -1.0) == 25.0


def test_distribution_reports_expected_fields():
    payload = tool.distribution(np.array([1.0, 2.0, 3.0, 4.0]))
    for key in ("count", "mean", "sd", "min", "p01", "p05", "p25", "median", "p75", "p95", "p99", "max"):
        assert key in payload
    assert payload["count"] == 4
    assert abs(payload["mean"] - 2.5) < 1e-12
    assert abs(payload["median"] - 2.5) < 1e-12


def test_rolling_sharpe_values_nonfinite_inputs_map_to_zero():
    returns = np.array([0.01, np.nan, -0.02, 0.03, 0.0, 0.4])
    values = tool.rolling_sharpe_values(returns, window=2)
    assert values.size == 5
    assert values[0] == 0.0
    assert values[1] == 0.0
    assert np.all(np.isfinite(values[2:]))


def test_rolling_sharpe_values_window_longer_than_input_is_empty():
    values = tool.rolling_sharpe_values(np.array([0.01, -0.02, 0.03]), window=5)
    assert values.size == 0


def test_rolling_sharpe_values_accepts_list_and_custom_window():
    series = [0.01, -0.02, 0.03, 0.0, 0.4]
    from_list = tool.rolling_sharpe_values(series, window=2)
    from_array = tool.rolling_sharpe_values(np.array(series), window=2)
    assert from_list.size == 4
    assert np.allclose(from_list, from_array)


def test_zero_dispersion_windows_custom_window():
    constant = np.ones(10)
    assert tool.zero_dispersion_windows(constant, window=4) == constant.size - 3
    varying = np.array([0.1, -0.1, 0.2, -0.2, 0.05, -0.05, 0.3, -0.3, 0.1, -0.1])
    assert tool.zero_dispersion_windows(varying, window=4) == 0


def test_failure_rate_empty_input_is_nan():
    payload = tool.failure_rate(np.array([]), 0.9)
    assert payload["failures"] == 0
    assert math.isnan(payload["rate"])
    assert math.isnan(payload["stderr_independent_window_approx"])
    assert math.isnan(payload["effective_independent_windows"])


def test_percentile_rank_empty_returns_nan():
    with pytest.warns(RuntimeWarning):
        assert math.isnan(tool.percentile_rank(np.array([]), 1.0))


def test_distribution_single_value_sd_is_nan():
    with pytest.warns(RuntimeWarning):
        payload = tool.distribution(np.array([1.0]))
    assert payload["count"] == 1
    assert math.isnan(payload["sd"])


def test_frozen_constants_and_paths_are_pinned():
    assert tool.WINDOW == 63
    assert tool.GATE_THRESHOLD == 0.9
    assert tool.DRIFT_THRESHOLD == 0.5
    assert tool.INFORMATIVE_FAIL_RATE == 0.10
    assert tool.EXTREME_PERCENTILE == 1.0
    assert tool.TRAILING_GATE_VALUE == -0.21188351222842883
    assert tool.CROSS_CHECK_TOL == 1e-9
    root = Path(__file__).resolve().parent.parent
    assert tool.REPO_ROOT == root
    assert tool.CONFIG_CAND == root / "config" / "simulation_candidate_001.yaml"
    assert tool.CONFIG_GATES == root / "config" / "promotion_gates.yaml"
    assert tool.REPORTS_DIR == root / "research" / "reports"
    assert tool.REPORT_PATH == tool.REPORTS_DIR / "gate_false_negative_rate_001.md"
    assert tool.JSON_PATH == tool.REPORTS_DIR / "gate_false_negative_rate_001.json"


def test_rolling_sharpe_window_equal_to_length_matches_direct():
    returns = np.array([0.01, -0.02, 0.03, 0.0])
    values = tool.rolling_sharpe_values(returns, window=4)
    manual = float(
        np.mean(returns) * 252 / (np.std(returns, ddof=1) * np.sqrt(252))
    )
    assert values.size == 1
    assert values[0] == pytest.approx(manual, rel=1e-12)


def test_rolling_sharpe_custom_window_matches_direct():
    returns = np.array([0.01, -0.02, 0.03, 0.0, 0.4, -0.01, 0.02])
    values = tool.rolling_sharpe_values(returns, window=5)
    manual = [
        float(
            np.mean(returns[i : i + 5])
            * 252
            / (np.std(returns[i : i + 5], ddof=1) * np.sqrt(252))
        )
        for i in range(3)
    ]
    assert values.size == 3
    assert np.allclose(values, manual, atol=1e-9)


def test_rolling_sharpe_window_one_is_zero_with_warning():
    with pytest.warns(RuntimeWarning, match="invalid value"):
        values = tool.rolling_sharpe_values(
            np.array([0.01, -0.02, 0.03]), window=1
        )
    assert np.all(values == 0.0)


def test_rolling_sharpe_window_zero_fails_closed():
    with pytest.raises(ValueError, match="broadcast"):
        tool.rolling_sharpe_values(np.array([0.01, -0.02, 0.03]), window=0)


def test_rolling_sharpe_inf_inputs_map_to_zero_with_warning():
    with pytest.warns(RuntimeWarning):
        values = tool.rolling_sharpe_values(
            np.array([0.01, np.inf, -0.02, 0.03]), window=2
        )
    assert np.all(values == 0.0)


def test_zero_dispersion_mixed_segments_counted():
    series = np.array([0.0, 0.0, 0.0, 0.1, -0.1, 0.0, 0.0])
    assert tool.zero_dispersion_windows(series, window=3) == 1


def test_zero_dispersion_empty_and_window_longer_than_input():
    assert tool.zero_dispersion_windows(np.array([]), window=3) == 0
    assert tool.zero_dispersion_windows(np.array([0.01]), window=5) == 0


def test_zero_dispersion_window_one_warns_and_counts_zero():
    with pytest.warns(RuntimeWarning, match="invalid value"):
        assert tool.zero_dispersion_windows(np.array([0.01, -0.02]), window=1) == 0


def test_zero_dispersion_window_zero_fails_closed():
    with pytest.raises(ValueError, match="broadcast"):
        tool.zero_dispersion_windows(np.array([0.01, -0.02]), window=0)


def test_failure_rate_all_pass_and_all_fail_have_zero_stderr():
    all_pass = tool.failure_rate(np.array([1.0, 2.0]), 0.9)
    assert all_pass["failures"] == 0
    assert all_pass["rate"] == 0.0
    assert all_pass["stderr_independent_window_approx"] == 0.0
    all_fail = tool.failure_rate(np.array([0.0, 0.1]), 0.9)
    assert all_fail["failures"] == 2
    assert all_fail["rate"] == 1.0
    assert all_fail["stderr_independent_window_approx"] == 0.0
    for payload in (all_pass, all_fail):
        assert set(payload) == {
            "threshold",
            "failures",
            "rate",
            "stderr_independent_window_approx",
            "effective_independent_windows",
        }
        assert payload["threshold"] == 0.9


def test_failure_rate_single_list_value_and_custom_threshold():
    payload = tool.failure_rate([0.4], 0.5)
    assert payload["threshold"] == 0.5
    assert payload["failures"] == 1
    assert payload["rate"] == 1.0
    assert payload["effective_independent_windows"] == pytest.approx(1 / 63)


def test_failure_rate_equal_to_threshold_does_not_fail():
    payload = tool.failure_rate(np.array([0.9, 0.9, 0.5]), 0.9)
    assert payload["failures"] == 1
    assert payload["rate"] == pytest.approx(1 / 3)


def test_percentile_rank_below_all_above_all_and_list_input():
    values = np.array([1.0, 2.0])
    assert tool.percentile_rank(values, 0.0) == 0.0
    assert tool.percentile_rank(values, 3.0) == 100.0
    assert tool.percentile_rank([1, 2, 3], 2) == pytest.approx(200 / 3)


def test_distribution_two_values_exact_percentiles():
    payload = tool.distribution(np.array([0.0, 10.0]))
    assert payload["count"] == 2
    assert payload["mean"] == 5.0
    assert payload["sd"] == pytest.approx(float(np.sqrt(50.0)))
    assert payload["min"] == 0.0
    assert payload["max"] == 10.0
    assert payload["median"] == 5.0
    assert payload["p01"] == pytest.approx(0.1)
    assert payload["p25"] == pytest.approx(2.5)
    assert payload["p75"] == pytest.approx(7.5)
    assert payload["p99"] == pytest.approx(9.9)


def test_distribution_list_input():
    payload = tool.distribution([1.0, 2.0, 3.0])
    assert payload["count"] == 3
    assert payload["mean"] == 2.0
    assert payload["sd"] == pytest.approx(1.0)
    assert payload["median"] == 2.0


def test_distribution_empty_fails_closed():
    with pytest.warns(RuntimeWarning), pytest.raises(ValueError, match="zero-size"):
        tool.distribution(np.array([]))


def _synthetic_write_report_ctx(*, g1, g2, g3, reproduced=True, read_only=True):
    executed_values = np.array([0.0, 0.5, 0.9, 1.5])
    raw_values = np.array([1.0, 2.0, 3.0, 4.0])

    def path_payload(values, zero_dispersion):
        return {
            "stats": tool.distribution(values),
            "values": values,
            "drift_estimator_mismatch": 0.0,
            "zero_dispersion_windows": zero_dispersion,
            "failure_0_9": tool.failure_rate(values, tool.GATE_THRESHOLD),
            "failure_0_5": tool.failure_rate(values, tool.DRIFT_THRESHOLD),
            "failure_0_0": tool.failure_rate(values, 0.0),
        }

    return {
        "results": {
            "executed": path_payload(executed_values, 1),
            "raw_signal": path_payload(raw_values, 0),
        },
        "trailing_value": 0.5,
        "trailing_rank": 37.5,
        "trailing_reproduced": reproduced,
        "raw_trailing_value": 1.25,
        "g1": g1,
        "g2": g2,
        "g3": g3,
        "decision": "Synthetic decision text.",
        "read_only_ok": read_only,
        "overall_pass": reproduced and read_only,
        "sample_start": "2000-01-03",
        "sample_end": "2000-01-07",
        "n_sessions": 5,
    }


def _redirect_report_paths(monkeypatch, tmp_path):
    reports = tmp_path / "reports"
    monkeypatch.setattr(tool, "REPORTS_DIR", reports)
    monkeypatch.setattr(tool, "REPORT_PATH", reports / "out.md")
    monkeypatch.setattr(tool, "JSON_PATH", reports / "out.json")
    return reports


def test_write_report_synthetic_passing_conditions(tmp_path, monkeypatch):
    reports = _redirect_report_paths(monkeypatch, tmp_path)
    tool.write_report(_synthetic_write_report_ctx(g1=True, g2=False, g3=False))
    assert reports.is_dir()
    text = (reports / "out.md").read_text()
    assert "# Empirical Null Distribution" in text
    assert "| Sample | 2000-01-03 .. 2000-01-07 (5 sessions) |" in text
    assert "| windows | 4 | 4 |" in text
    assert "| mean | 0.725000 | 2.500000 |" in text
    assert "50.00%" in text
    assert "| zero-dispersion windows | 1 | 0 |" in text
    assert "+0.500000000000" in text
    assert f"{tool.TRAILING_GATE_VALUE:+.12f}" in text
    assert "| Percentile rank in the distribution | 37.50% |" in text
    assert "| Raw-signal trailing value | +1.250000 |" in text
    assert "| G1 |" in text and "**PASS**" in text
    assert text.count("**PASS**") == 1
    assert text.count("**FAIL**") == 3  # G2/G3 rows + G3 wording-defect repeat
    assert "Synthetic decision text." in text
    assert "| Read-only (data/, config/, state) | True |" in text
    raw_json = (reports / "out.json").read_text()
    assert raw_json.endswith("\n")
    payload = json.loads(raw_json)
    assert set(payload) == {"sample", "paths", "trailing", "conditions", "decision"}
    assert payload["sample"] == {
        "start": "2000-01-03",
        "end": "2000-01-07",
        "sessions": 5,
    }
    assert payload["paths"]["executed"]["stats"]["count"] == 4
    assert payload["paths"]["executed"]["zero_dispersion_windows"] == 1
    assert payload["paths"]["raw_signal"]["zero_dispersion_windows"] == 0
    assert payload["paths"]["executed"]["failure_0_9"]["failures"] == 2
    assert payload["paths"]["raw_signal"]["failure_0_0"]["rate"] == 0.0
    assert payload["trailing"] == {
        "executed_value": 0.5,
        "raw_signal_value": 1.25,
        "percentile_rank": 37.5,
    }
    assert payload["conditions"] == {"g1": True, "g2": False, "g3": False}
    assert payload["decision"] == "Synthetic decision text."


def test_write_report_synthetic_failing_conditions(tmp_path, monkeypatch):
    reports = _redirect_report_paths(monkeypatch, tmp_path)
    tool.write_report(
        _synthetic_write_report_ctx(
            g1=False, g2=True, g3=True, reproduced=False, read_only=False
        )
    )
    text = (reports / "out.md").read_text()
    assert text.count("**PASS**") == 3  # G2/G3 rows + G3 wording-defect repeat
    assert text.count("**FAIL**") == 1
    assert "| Trailing window reproduces the live gate value | False" in text
    assert "| Read-only (data/, config/, state) | False |" in text
    payload = json.loads((reports / "out.json").read_text())
    assert payload["conditions"] == {"g1": False, "g2": True, "g3": True}
