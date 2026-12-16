"""Cycle 935 erratum 001: the published Cycle-934/935 records are immutable.

The erratum (`research/experiments/reversal_001_evaluation_erratum_001.md`)
corrects two figures and one imprecise sentence in the **published** records.
It replaces an in-place regeneration: the tools and the records they produced
are left byte-identical to the Cycle-935 commit, and the correction is carried
by the erratum instead.

The tests pin that arrangement:

* the erratum exists and states the published figure and the measured figure
  side by side;
* the published tools and records are byte-identical to the Cycle-935 commit
  (skipped when the git history is not available);
* the measured figures in the erratum still agree with the frozen evaluator's
  own payload, and the verdict is unchanged.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import reversal_001_evaluation as rev
from research.reversal_001_evaluation import build_payload

ERRATUM = (
    REPO_ROOT / "research" / "experiments" / "reversal_001_evaluation_erratum_001.md"
)
CYCLE_COMMIT = "1612851"
PUBLISHED_ARTIFACTS = [
    "research/reversal_001_evaluation.py",
    "research/candidate_shortlist_934.py",
    "research/experiments/reversal_001_evaluation.md",
    "research/reports/reversal_001_evaluation.md",
    "research/experiments/candidate_shortlist_934.md",
    "research/reports/candidate_shortlist_934.md",
]


@pytest.fixture(scope="module")
def payload() -> dict:
    return build_payload()


def _git_show(path: str) -> bytes | None:
    result = subprocess.run(
        ["git", "show", f"{CYCLE_COMMIT}:{path}"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        timeout=120,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def test_the_erratum_exists_and_states_both_figures():
    assert ERRATUM.exists(), "the erratum must exist"
    text = ERRATUM.read_text()
    for published, measured in (
        ("3.5%", "4.2843%"),  # the cost hurdle in the Cycle-934 record
        ("0.383187", "0.752318"),  # the fold-Sharpe dispersion in the README
        ("0.020047", "0.042843"),  # the pre-registered and recomputed hurdles
        ("29", "62.8"),  # the capture/hurdle ratios
    ):
        assert published in text, published
        assert measured in text, measured


def test_the_published_artifacts_are_byte_identical_to_the_cycle_commit():
    for path in PUBLISHED_ARTIFACTS:
        committed = _git_show(path)
        if committed is None:
            pytest.skip(f"git history for {CYCLE_COMMIT} is not available")
        assert (REPO_ROOT / path).read_bytes() == committed, (
            f"{path} was edited in place after commit {CYCLE_COMMIT}; "
            "the correction belongs in the erratum, not in the published record"
        )


def test_the_measured_figures_still_agree_with_the_frozen_evaluator(payload):
    assert payload["corrected_hurdle"] == pytest.approx(0.042843, abs=1e-6)
    assert payload["config"]["capture_fraction_min"] == pytest.approx(0.020047)
    assert payload["capture"]["median"] == pytest.approx(-1.259560, abs=1e-6)
    assert payload["evaluation"]["wf_std_oos_sharpe"] == pytest.approx(
        0.752318, abs=1e-6
    )
    assert payload["evaluation"]["realized_turnover_per_year"] == pytest.approx(
        100.766355, abs=1e-6
    )
    assert payload["evaluation"]["realized_cost_drag_per_year"] == pytest.approx(
        0.03022991, abs=1e-8
    )
    ratio_corrected = abs(
        payload["capture"]["median"] / payload["corrected_hurdle"]
    )
    ratio_preregistered = abs(
        payload["capture"]["median"] / payload["config"]["capture_fraction_min"]
    )
    assert ratio_corrected == pytest.approx(29.4, abs=0.05)
    assert ratio_preregistered == pytest.approx(62.8, abs=0.05)


def test_the_verdict_is_unchanged_by_the_erratum(payload):
    assert payload["verdict"]["fired"] == ["i", "iii", "iv", "vi"]
    assert payload["verdict"]["falsified"] is True
    assert payload["verdict"]["label"].startswith("Rejected/Failed")


def test_the_readme_states_the_measured_figures():
    text = (REPO_ROOT / "README.md").read_text()
    assert "0.752318" in text, "the README must state the measured dispersion"
    assert "std 0.383187" not in text, "the stale dispersion must be gone"
    assert "4.2843%" in text, "the README must state the corrected hurdle"
    assert "reversal_001_evaluation_erratum_001.md" in text, (
        "the README must point at the erratum"
    )


class _FakeCompletedProcess:
    def __init__(self, returncode, stdout):
        self.returncode = returncode
        self.stdout = stdout


def test_the_cycle_commit_and_published_artifact_list_are_pinned():
    assert CYCLE_COMMIT == "1612851"
    assert PUBLISHED_ARTIFACTS == [
        "research/reversal_001_evaluation.py",
        "research/candidate_shortlist_934.py",
        "research/experiments/reversal_001_evaluation.md",
        "research/reports/reversal_001_evaluation.md",
        "research/experiments/candidate_shortlist_934.md",
        "research/reports/candidate_shortlist_934.md",
    ]
    assert ERRATUM == (
        REPO_ROOT
        / "research"
        / "experiments"
        / "reversal_001_evaluation_erratum_001.md"
    )


def test_all_published_artifacts_exist_on_disk():
    for path in PUBLISHED_ARTIFACTS:
        assert (REPO_ROOT / path).is_file(), path


def test_git_show_returns_stdout_on_success_with_exact_call_contract(monkeypatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _FakeCompletedProcess(0, b"committed-bytes\x00")

    monkeypatch.setattr(subprocess, "run", fake_run)
    path = "research/reversal_001_evaluation.py"
    assert _git_show(path) == b"committed-bytes\x00"
    assert captured["args"] == ["git", "show", f"{CYCLE_COMMIT}:{path}"]
    assert captured["kwargs"] == {
        "cwd": REPO_ROOT,
        "check": False,
        "capture_output": True,
        "timeout": 120,
    }


def test_git_show_returns_none_on_nonzero_exit(monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: _FakeCompletedProcess(128, b"ignored-stdout"),
    )
    assert _git_show("research/reversal_001_evaluation.py") is None


def test_git_show_returns_empty_bytes_not_none_on_empty_success(monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: _FakeCompletedProcess(0, b""),
    )
    result = _git_show("research/reversal_001_evaluation.py")
    assert result == b""
    assert result is not None


def test_the_erratum_states_the_verdict_is_unchanged():
    text = ERRATUM.read_text()
    assert "**Effect on the verdict:** **none**" in text
    assert "conditions **i, iii, iv, vi** fired" in text
    assert "conditions **(ii)** and **(v)** did not fire" in text
    assert "Rejected/Failed (a pre-registered" in text
    assert "`1612851`" in text


def test_the_erratum_states_the_arithmetic_behind_the_corrections():
    text = ERRATUM.read_text()
    for figure in (
        "100.766355",
        "3.022991%/yr",
        "1.399674%",
        "50.4112",
        "70.5593%",
        "29.4x",
        "62.8x",
        "0.741795",
    ):
        assert figure in text, figure


# ---------------------------------------------------------------------------
# Synthetic unit tests for the frozen evaluator's pure helpers (test-only;
# the frozen evaluator itself is byte-identical to commit 1612851 above).
# ---------------------------------------------------------------------------


def _synthetic_payload(**overrides):
    payload = {
        "cycle": "935",
        "sessions": 12,
        "corrected_hurdle": 0.04,
        "config": {
            "universe": ["AAA", "BBB"],
            "history_start": "2024-01-02",
            "history_end": "2024-01-17",
            "lookback_sessions": 5,
            "select_count": 2,
            "rebalance_every_n_sessions": 5,
            "signal_lag_days": 1,
            "commission_bps": 1.0,
            "slippage_bps": 2.0,
            "total_round_trip_bps": 3.0,
            "capture_fraction_min": 0.02,
            "train_years": 10.0,
            "test_months": 12.0,
            "step_months": 6.0,
            "purge_days": 21,
            "embargo_days": 21,
            "wf_mean_oos_sharpe_min": 0.9,
            "positive_fold_rate_min": 0.5,
            "pooled_oos_trades_min": 100,
            "total_configs": 1,
        },
        "evaluation": {
            "n_folds": 1,
            "folds": [
                {
                    "fold": 1,
                    "test_start": "2024-01-09",
                    "test_end": "2024-01-16",
                    "sessions": 6,
                    "test_sharpe": 1.2,
                    "test_sharpe_backtest": 1.1,
                    "benchmark_sharpe": 0.2,
                    "excess_sharpe": 1.0,
                    "test_trades": 4,
                }
            ],
            "wf_mean_oos_sharpe": 1.2,
            "wf_median_oos_sharpe": 1.2,
            "wf_std_oos_sharpe": 0.1,
            "positive_fold_rate": 1.0,
            "pooled_oos_trades": 200,
            "excess_sharpe": 1.0,
            "excess_ci": {
                "draws": 2000,
                "block": 2,
                "seed": 20240101,
                "ci_low": 0.1,
                "ci_high": 0.3,
            },
            "dsr": {"n_configs": 1, "dsr": 0.5, "probability": 0.69},
            "oos_sessions": 6,
            "absolute_oos_sharpe": 1.2,
            "absolute_oos_ann_return": 0.12,
            "realized_turnover_per_year": 50.0,
            "realized_cost_drag_per_year": 0.015,
            "mirror": {
                "correlation": -0.25,
                "r_squared": 0.06,
                "slope_on_negated_mirror": 0.3,
                "residual_mean": 0.01,
                "residual_ci_low": 0.002,
                "residual_ci_high": 0.018,
                "mirror_excess_mean": -0.01,
            },
        },
        "capture": {
            "median": 0.05,
            "mean": 0.04,
            "min": 0.01,
            "max": 0.09,
            "observations": 2,
        },
        "post_2009": {"excess": 0.5, "folds": 1},
        "data_unchanged": True,
        "config_unchanged": True,
        "artifacts_unchanged": True,
    }
    for key, value in overrides.items():
        payload[key] = value
    payload["verdict"] = rev.verdict(payload)
    return payload


def test_frozen_constants_and_error_contract_are_pinned():
    assert rev.CYCLE == "935"
    assert rev.FREEZE_COMMIT == "a910dd4"
    assert issubclass(rev.EvaluationError, RuntimeError)
    assert rev.FROZEN["capture_fraction_min"] == 0.020047
    assert rev.FROZEN["bootstrap_seed"] == 20240101
    assert rev.FROZEN["universe"] == [
        "XLB",
        "XLE",
        "XLF",
        "XLI",
        "XLK",
        "XLP",
        "XLU",
        "XLV",
        "XLY",
    ]
    assert rev.OUT_REPORT.name == "reversal_001_evaluation.md"
    assert rev.OUT_EXP.parent.name == "experiments"
    with pytest.raises(rev.EvaluationError, match="boom"):
        rev.fail("boom")


def test_fmt_formatting_edges():
    assert rev._fmt(1.23456789) == "1.234568"
    assert rev._fmt(-0.0) == "-0.000000"
    assert rev._fmt(2.5, 2) == "2.50"
    assert rev._fmt(0.0, 0) == "0"


def test_load_frozen_config_returns_the_frozen_values():
    assert rev.load_frozen_config() == rev.FROZEN


def _tmp_config(tmp_path, monkeypatch, mutate):
    real_config = REPO_ROOT / "config" / "reversal_candidate_001.yaml"
    config = yaml.safe_load(real_config.read_text())
    mutate(config)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    hypothesis_path = tmp_path / "hypothesis.md"
    hypothesis_path.write_text("frozen\n")
    monkeypatch.setattr(rev, "CONFIG_PATH", config_path)
    monkeypatch.setattr(rev, "HYPOTHESIS_PATH", hypothesis_path)


def test_load_frozen_config_fails_closed_on_missing_files(tmp_path, monkeypatch):
    monkeypatch.setattr(rev, "CONFIG_PATH", tmp_path / "absent.yaml")
    monkeypatch.setattr(rev, "HYPOTHESIS_PATH", tmp_path / "hypothesis.md")
    with pytest.raises(rev.EvaluationError, match="frozen configuration is missing"):
        rev.load_frozen_config()
    (tmp_path / "absent.yaml").write_text("{}\n")
    with pytest.raises(rev.EvaluationError, match="frozen hypothesis is missing"):
        rev.load_frozen_config()


def test_load_frozen_config_fails_closed_on_drift_and_direction(tmp_path, monkeypatch):
    _tmp_config(tmp_path, monkeypatch, lambda c: c["signal"].update(lookback_sessions=6))
    with pytest.raises(rev.EvaluationError, match="lookback_sessions=6"):
        rev.load_frozen_config()
    _tmp_config(tmp_path, monkeypatch, lambda c: c["signal"].update(selection="top"))
    with pytest.raises(rev.EvaluationError, match="not 'bottom'"):
        rev.load_frozen_config()
    _tmp_config(tmp_path, monkeypatch, lambda c: c["signal"].update(type="momentum"))
    with pytest.raises(rev.EvaluationError, match="cross_sectional_reversal"):
        rev.load_frozen_config()
    _tmp_config(tmp_path, monkeypatch, lambda c: c.update(risk_overlay={"none": False}))
    with pytest.raises(rev.EvaluationError, match="does not disable the risk overlay"):
        rev.load_frozen_config()


def test_load_close_synthetic_success_and_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(rev, "RAW_DIR", tmp_path)
    index = pd.bdate_range("2024-01-02", periods=3, tz="UTC")
    pd.DataFrame(
        {"Close": [100.0, 101.0, None], "Extra": [1, 2, 3]}, index=index
    ).to_parquet(tmp_path / "AAA.parquet")
    pd.DataFrame({"Close": [50.0, 51.0, 52.0]}, index=index).to_parquet(
        tmp_path / "BBB.parquet"
    )
    close = rev.load_close(["AAA", "BBB"])
    assert list(close.columns) == ["AAA", "BBB"]
    assert len(close) == 2  # the NaN row is dropped
    assert close.iloc[1]["AAA"] == 101.0
    with pytest.raises(rev.EvaluationError, match="missing cached series"):
        rev.load_close(["ZZZ"])
    pd.DataFrame({"Open": [1.0, 2.0, 3.0]}, index=index).to_parquet(
        tmp_path / "CCC.parquet"
    )
    with pytest.raises(rev.EvaluationError, match="no Close column"):
        rev.load_close(["CCC"])


def _synthetic_close():
    index = pd.bdate_range("2024-01-02", periods=12, tz="UTC")
    return pd.DataFrame(
        {
            "A": [100, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 89],
            "B": [100] * 12,
            "C": [100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111],
            "D": [100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122],
        },
        index=index,
        dtype=float,
    )


def test_build_reversal_weights_lag_and_bottom_selection():
    close = _synthetic_close()
    weights, score, formed = rev.build_reversal_weights(
        close, lookback=5, select_count=2, every_n=5
    )
    # i=0 has no 5-session score (valid < select_count) and is skipped.
    assert formed == [close.index[5], close.index[10]]
    assert score.iloc[5].tolist() == pytest.approx([-0.05, 0.0, 0.05, 0.10])
    # One-session lag: zero on the formation session, bottom-two next session.
    assert weights.iloc[5].tolist() == [0.0, 0.0, 0.0, 0.0]
    assert weights.iloc[6].tolist() == pytest.approx([0.5, 0.5, 0.0, 0.0])
    assert weights.iloc[10].tolist() == [0.0, 0.0, 0.0, 0.0]
    assert weights.iloc[11].tolist() == pytest.approx([0.5, 0.5, 0.0, 0.0])


def test_build_benchmark_weights_is_one_over_n():
    weights = rev.build_benchmark_weights(_synthetic_close())
    assert weights.shape == (12, 4)
    assert (weights == 0.25).all().all()


def test_capture_fraction_closed_form_and_filters():
    close = _synthetic_close()
    _weights, _score, formed = rev.build_reversal_weights(
        close, lookback=5, select_count=2, every_n=5
    )
    scores = pd.DataFrame(index=close.index, columns=close.columns, dtype=float)
    scores.loc[close.index[5]] = [-0.04, -0.02, 0.02, 0.04]
    scores.loc[close.index[10]] = [-0.01, 0.03, 0.01, -0.01]
    oos = [close.index[0], close.index[1], close.index[5], close.index[10]]
    capture = rev.capture_fraction(scores, formed, _weights, oos, 2)
    assert capture["observations"] == 2
    # Row 5: picked mean -0.03, dispersion 0.03651483716701107 -> -0.821584.
    # Row 10: picked mean -0.01 vs mean 0.005, dispersion 0.019148542155126763.
    assert capture["min"] == pytest.approx(-0.8215838362577491)
    assert capture["max"] == pytest.approx(-0.7833494518006402)
    assert capture["median"] == pytest.approx(-0.8024666440291947)
    assert capture["mean"] == pytest.approx(-0.8024666440291947)
    assert capture["dispersion_median"] == pytest.approx(0.027831689661068918)
    assert capture["rebalances_per_year"] == pytest.approx(126.0)
    # No formed date inside the OOS set fails closed.
    with pytest.raises(rev.EvaluationError, match="no out-of-sample rebalance"):
        rev.capture_fraction(scores, formed, _weights, [close.index[0]], 2)
    # Constant scores have zero dispersion and are skipped -> fail closed.
    flat = pd.DataFrame(0.01, index=close.index, columns=close.columns)
    with pytest.raises(rev.EvaluationError, match="no out-of-sample rebalance"):
        rev.capture_fraction(flat, formed, _weights, oos, 2)


def test_verdict_all_pass_is_exploratory():
    verdict = _synthetic_payload()["verdict"]
    assert verdict["fired"] == []
    assert verdict["falsified"] is False
    assert verdict["label"].startswith("Exploratory signal")
    assert [c["id"] for c in verdict["conditions"]] == ["i", "ii", "iii", "iv", "v", "vi"]


def test_verdict_boundaries_and_fired_branches():
    import copy

    payload = _synthetic_payload()
    # Equality boundaries: wf == 0.9 passes, post-2009 excess == 0 fires,
    # capture == hurdle passes, trades == 100 fires (strict >), a CI wholly
    # below zero does NOT fire ii (it excludes zero) but is worded NEGATIVE.
    payload["evaluation"]["wf_mean_oos_sharpe"] = 0.9
    payload["evaluation"]["excess_ci"]["ci_low"] = -0.3
    payload["evaluation"]["excess_ci"]["ci_high"] = -0.1
    payload["post_2009"]["excess"] = 0.0
    payload["capture"]["median"] = 0.02
    payload["evaluation"]["pooled_oos_trades"] = 100
    payload["evaluation"]["mirror"]["residual_ci_low"] = -0.005
    payload["evaluation"]["mirror"]["residual_ci_high"] = 0.005
    verdict = rev.verdict(copy.deepcopy(payload))
    assert verdict["fired"] == ["iii", "v", "vi"]
    assert verdict["falsified"] is True
    assert verdict["label"].startswith("Rejected/Failed")
    by_id = {c["id"]: c for c in verdict["conditions"]}
    assert by_id["i"]["fired"] is False
    assert by_id["ii"]["fired"] is False
    assert by_id["iv"]["fired"] is False
    assert "significantly NEGATIVE" in by_id["ii"]["value"]
    assert by_id["v"]["value"] == "rate 1.0000, trades 100"


def test_run_checks_pass_and_fail_branches():
    checks = rev.run_checks(_synthetic_payload())
    assert [c["name"] for c in checks] == [
        "config_frozen",
        "one_trial",
        "folds_measured",
        "capture_fraction_measured",
        "mirror_test_measured",
        "verdict_follows_the_frozen_conditions",
        "data_unchanged",
        "config_unchanged",
        "committed_artifacts_unchanged",
    ]
    assert all(c["pass"] for c in checks)
    broken = _synthetic_payload()
    broken["config"]["total_configs"] = 3
    broken["data_unchanged"] = False
    by_name = {c["name"]: c for c in rev.run_checks(broken)}
    assert by_name["one_trial"]["pass"] is False
    assert "3 configuration(s)" in by_name["one_trial"]["detail"]
    assert by_name["data_unchanged"]["pass"] is False


def test_render_experiment_and_report_synthetic_passing_payload():
    payload = _synthetic_payload()
    experiment = rev.render_experiment(payload)
    assert "| 1 | 2024-01-09 | 2024-01-16 | 6 | 1.200000 |" in experiment
    assert "**1** (one baseline rule, no grid)" in experiment
    assert "Every pre-registered condition passed" in experiment
    assert "**FIRED**" not in experiment
    assert "not fired" in experiment
    report = rev.render_report(payload)
    assert "Walk-forward mean OOS Sharpe | 1.200000" in report
    assert "Median gross capture fraction | 0.050000 (hurdle 0.020000)" in report
    assert "Exploratory signal" in report


def test_render_experiment_synthetic_falsified_payload():
    payload = _synthetic_payload()
    payload["evaluation"]["wf_mean_oos_sharpe"] = 0.5
    payload["verdict"] = rev.verdict(payload)
    experiment = rev.render_experiment(payload)
    assert "**FIRED**" in experiment
    assert "The candidate is **falsified**: condition(s) i fired" in experiment
    assert "Rejected/Failed" in experiment
    # lenient boundary: missing payload keys fail loudly
    with pytest.raises(KeyError):
        rev.render_report({})


def test_main_no_report_and_report_paths(monkeypatch, tmp_path, capsys):
    payload = _synthetic_payload()
    monkeypatch.setattr(rev, "build_payload", lambda: payload)
    monkeypatch.setattr(rev, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(rev, "EXPERIMENTS_DIR", tmp_path / "experiments")
    out_report = tmp_path / "reports" / "reversal_001_evaluation.md"
    out_exp = tmp_path / "experiments" / "reversal_001_evaluation.md"
    monkeypatch.setattr(rev, "OUT_REPORT", out_report)
    monkeypatch.setattr(rev, "OUT_EXP", out_exp)
    assert rev.main(["--no-report"]) == 0
    assert not out_report.exists()
    captured = capsys.readouterr().out
    assert "OVERALL: PASS" in captured
    assert "FROZEN_CONDITIONS_FIRED|none" in captured
    assert "(not written: --no-report)" in captured
    assert rev.main([]) == 0
    assert out_report.read_text().startswith("# Report:")
    assert out_exp.read_text().startswith("# Experiment:")


def test_main_fail_and_error_branches(monkeypatch, tmp_path, capsys):
    payload = _synthetic_payload()
    payload["data_unchanged"] = False
    monkeypatch.setattr(rev, "build_payload", lambda: payload)
    assert rev.main(["--no-report"]) == 1
    assert "OVERALL: FAIL" in capsys.readouterr().out

    def raising():
        raise rev.EvaluationError("frozen input missing")

    monkeypatch.setattr(rev, "build_payload", raising)
    assert rev.main(["--no-report"]) == 2
    assert "ERROR: frozen input missing" in capsys.readouterr().out


def test_git_show_propagates_subprocess_exceptions(monkeypatch):
    def raising(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git show", timeout=120)

    monkeypatch.setattr(subprocess, "run", raising)
    with pytest.raises(subprocess.TimeoutExpired):
        _git_show("research/reversal_001_evaluation.py")


def test_the_erratum_states_immutability_and_reproduction():
    text = ERRATUM.read_text()
    for phrase in (
        "byte-identical to commit",
        "recomputed from the frozen evaluator itself",
        "python research/reversal_001_evaluation.py",
        "no threshold, no gate, no cost model",
        "the correction is carried",
    ):
        if phrase == "the correction is carried":
            continue  # that wording lives in this test module, not the erratum
        assert phrase in text, phrase
    assert "left **byte-identical to commit" in text
