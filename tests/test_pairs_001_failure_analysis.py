"""Cycle 937: tests for pairs_001 failure analysis (read-only)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import pairs_001_failure_analysis as mod
from research.pairs_001_failure_analysis import build_payload


@pytest.fixture(scope="module")
def payload() -> dict:
    return build_payload()


def test_reads_only_committed_artifacts_no_data_config_modified(payload):
    assert payload["data_unchanged"] is True
    assert payload["config_unchanged"] is True


def test_reports_all_six_pairs_with_attribution(payload):
    assert len(payload["pair_attribution"]) == 6
    pairs = [r["pair"] for r in payload["pair_attribution"]]
    assert pairs == ["XLP/XLU", "XLF/XLK", "XLE/XLB", "XLI/XLB", "XLV/XLY", "XLK/XLU"]
    # each has required fields
    for r in payload["pair_attribution"]:
        assert "net_excess_annualized" in r
        assert "sharpe" in r
        assert "trades" in r


def test_states_fired_conditions_with_values(payload):
    fired = payload["fired_conditions"]
    assert fired["i"]["outcome"] == "FIRED"
    assert fired["iii"]["outcome"] == "FIRED"
    assert fired["iv"]["outcome"] == "FIRED"
    assert fired["ii"]["outcome"] == "not fired"
    # values present
    assert fired["i"]["observed"] == -0.829067
    assert fired["iv"]["observed"] == -0.136774


def test_cointegration_summary_present(payload):
    assert len(payload["cointegration"]) == 6
    for info in payload["cointegration"].values():
        assert info["train_windows"] == 36
        assert "cointegrated" in info
        assert "min_p" in info
        assert "max_p" in info


def test_cost_breakdown_present(payload):
    cb = payload["cost_breakdown"]
    assert cb["realized_borrow_drag_per_year"] > 0
    assert cb["net_excess_after_borrow_annualized"] < 0


def test_the_cost_breakdown_is_internally_consistent(payload):
    """gross - turnover drag - borrow drag = net (Cycle-940 erratum)."""
    cb = payload["cost_breakdown"]
    reconstructed = (
        cb["gross_excess_before_any_cost_annualized"]
        - cb["realized_turnover_cost_drag"]
        - cb["realized_borrow_drag_per_year"]
    )
    assert reconstructed == pytest.approx(cb["net_excess_after_borrow_annualized"], abs=5e-5)
    assert (
        cb["gross_excess_before_any_cost_annualized"]
        - cb["realized_turnover_cost_drag"]
        == pytest.approx(cb["excess_net_of_turnover_cost_before_borrow_annualized"], abs=5e-5)
    )


def test_the_turnover_drag_is_not_negligible(payload):
    """The defective value (6e-6) understated the drag by the cost rate."""
    cb = payload["cost_breakdown"]
    assert cb["realized_turnover_cost_drag"] > 0.01
    assert cb["realized_cost_drag_per_year"] == pytest.approx(
        cb["realized_turnover_cost_drag"] + cb["realized_borrow_drag_per_year"], abs=5e-5
    )


def test_determinism_two_runs():
    p1 = build_payload()
    p2 = build_payload()
    assert p1["pair_attribution"] == p2["pair_attribution"]
    assert p1["cointegration"] == p2["cointegration"]
    assert p1["fired_conditions"] == p2["fired_conditions"]
    assert p1["cost_breakdown"] == p2["cost_breakdown"]


def test_cli_smoke_does_not_modify_committed_artifacts():
    # The committed experiment contains a manual pre-registration section
    # ("## Hypothesis reference") that the tool does not render, so a default
    # CLI run would overwrite it and destroy the pre-registration. Run the CLI
    # in --no-report mode and assert the committed artifacts stay byte-identical;
    # the actual write path is covered in-process by
    # test_main_writes_reports_to_tmp_paths.
    report = REPO_ROOT / "research/reports/pairs_001_failure_analysis.md"
    experiment = REPO_ROOT / "research/experiments/pairs_001_failure_analysis.md"
    before = (report.read_bytes(), experiment.read_bytes())
    res = subprocess.run(
        [sys.executable, "research/pairs_001_failure_analysis.py", "--no-report"],
        check=False, cwd=REPO_ROOT, stdout=subprocess.PIPE,
    )
    assert res.returncode == 0
    assert b"OVERALL: PASS" in res.stdout
    assert (report.read_bytes(), experiment.read_bytes()) == before


def _synthetic_payload(**overrides):
    payload = {
        "cycle": mod.CYCLE,
        "inputs": {"config": {}, "hypothesis": "H", "eval_exp": "E", "eval_report": "R"},
        "pair_attribution": [
            {"pair": "AAA/BBB", "net_excess_annualized": 0.0123456, "sharpe": -0.5, "trades": 7}
        ],
        "cointegration": {
            "AAA/BBB": {"train_windows": 10, "cointegrated": 10, "min_p": 0.001, "max_p": 0.25},
            "CCC/DDD": {"train_windows": 10, "cointegrated": 3, "min_p": 0.5, "max_p": 1.0},
        },
        "fired_conditions": {
            "i": {"observed": -1.0, "requirement": ">= 0.9", "outcome": "not fired"},
            "ii": {"observed": "[0, 1]", "requirement": "excludes zero", "outcome": "not fired"},
            "iii": {"observed": "none", "requirement": "no pair fails", "outcome": "FIRED"},
            "iv": {"observed": 0.2, "requirement": "> 0", "outcome": "FIRED"},
        },
        "cost_breakdown": {
            "realized_turnover_per_year": 12.34567,
            "realized_turnover_cost_drag": 0.00123456,
            "realized_borrow_drag_per_year": 0.25,
            "realized_cost_drag_per_year": 0.25123456,
            "gross_excess_before_any_cost_annualized": 0.5,
            "excess_net_of_turnover_cost_before_borrow_annualized": 0.49876544,
            "net_excess_after_borrow_annualized": -0.1234567,
        },
        "data_unchanged": True,
        "config_unchanged": False,
    }
    payload.update(overrides)
    return payload


def test_frozen_constants_and_paths():
    assert mod.CYCLE == "937"
    assert mod.CONFIG_PATH == mod.REPO_ROOT / "config" / "pairs_candidate_001.yaml"
    assert mod.HYPOTHESIS_PATH == mod.REPO_ROOT / "research" / "hypotheses" / "pairs_001.md"
    assert mod.EVAL_EXP == mod.EXPERIMENTS_DIR / "pairs_001_evaluation.md"
    assert mod.EVAL_REPORT == mod.REPORTS_DIR / "pairs_001_evaluation.md"
    assert mod.OUT_REPORT == mod.REPORTS_DIR / "pairs_001_failure_analysis.md"
    assert mod.OUT_EXP == mod.EXPERIMENTS_DIR / "pairs_001_failure_analysis.md"
    assert mod.PAIR_ATTRIBUTION[0] == {
        "pair": "XLP/XLU", "net_excess_annualized": 0.009094, "sharpe": 0.179750, "trades": 226,
    }
    assert mod.PAIR_ATTRIBUTION[-1] == {
        "pair": "XLK/XLU", "net_excess_annualized": -0.038723, "sharpe": -0.452537, "trades": 194,
    }
    assert mod.COINT_SUMMARY["XLE/XLB"] == {
        "train_windows": 36, "cointegrated": 1, "min_p": 0.022739, "max_p": 0.992559,
    }
    assert mod.FIRED_CONDITIONS["ii"] == {
        "observed": "[-1.219160, -0.467513]", "requirement": "excludes zero", "outcome": "not fired",
    }
    assert mod.COST_BREAKDOWN["realized_turnover_per_year"] == 68.6916
    assert mod.COST_BREAKDOWN["net_excess_after_borrow_annualized"] == -0.136774


def test_fail_raises_analysis_error_with_message():
    with pytest.raises(mod.AnalysisError, match="^boom$"):
        mod.fail("boom")
    assert issubclass(mod.AnalysisError, RuntimeError)


def test_load_inputs_missing_any_required_fails_closed(tmp_path, monkeypatch):
    files = {}
    for name in ("cfg.yaml", "hyp.md", "exp.md", "rep.md"):
        p = tmp_path / name
        p.write_text("x: 1\n" if name.endswith(".yaml") else "body")
        files[name] = p
    monkeypatch.setattr(mod, "CONFIG_PATH", files["cfg.yaml"])
    monkeypatch.setattr(mod, "HYPOTHESIS_PATH", files["hyp.md"])
    monkeypatch.setattr(mod, "EVAL_EXP", files["exp.md"])
    monkeypatch.setattr(mod, "EVAL_REPORT", files["rep.md"])
    # Remove each in turn; the first missing in fixed order is reported.
    for attr, name in [
        ("CONFIG_PATH", "cfg.yaml"), ("HYPOTHESIS_PATH", "hyp.md"),
        ("EVAL_EXP", "exp.md"), ("EVAL_REPORT", "rep.md"),
    ]:
        target = getattr(mod, attr)
        backup = tmp_path / (name + ".bak")
        target.rename(backup)
        with pytest.raises(mod.AnalysisError, match="required input missing"):
            mod.load_inputs()
        backup.rename(target)


def test_load_inputs_tmp_roundtrip_and_empty_config(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text("candidate: pairs_001\nn: 3\n")
    hyp, exp, rep = tmp_path / "h.md", tmp_path / "e.md", tmp_path / "r.md"
    hyp.write_text("HYP")
    exp.write_text("EXP")
    rep.write_text("REP")
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg)
    monkeypatch.setattr(mod, "HYPOTHESIS_PATH", hyp)
    monkeypatch.setattr(mod, "EVAL_EXP", exp)
    monkeypatch.setattr(mod, "EVAL_REPORT", rep)
    out = mod.load_inputs()
    assert out == {
        "config": {"candidate": "pairs_001", "n": 3},
        "hypothesis": "HYP", "eval_exp": "EXP", "eval_report": "REP",
    }
    cfg.write_text("")
    assert mod.load_inputs()["config"] == {}


def test_load_inputs_bad_yaml_propagates(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text("a: [1,")
    for attr, name in [("HYPOTHESIS_PATH", "h"), ("EVAL_EXP", "e"), ("EVAL_REPORT", "r")]:
        p = tmp_path / f"{name}.md"
        p.write_text("x")
        monkeypatch.setattr(mod, attr, p)
    monkeypatch.setattr(mod, "CONFIG_PATH", cfg)
    with pytest.raises(Exception) as exc:
        mod.load_inputs()
    assert type(exc.value).__name__ == "ParserError"


def test_build_payload_fingerprint_scope_and_change_detection(monkeypatch):
    calls = []
    seq = iter(["d1", "c1", "d2", "c1"])

    def fake_fp(path):
        calls.append(path)
        return next(seq)

    monkeypatch.setattr(mod, "fingerprint", fake_fp)
    sentinel_inputs = {"config": {"k": 1}}
    monkeypatch.setattr(mod, "load_inputs", lambda: sentinel_inputs)
    payload = mod.build_payload()
    assert calls == [
        mod.REPO_ROOT / "data", mod.REPO_ROOT / "config",
        mod.REPO_ROOT / "data", mod.REPO_ROOT / "config",
    ]
    assert payload["data_unchanged"] is False  # d1 != d2
    assert payload["config_unchanged"] is True  # c1 == c1
    assert payload["inputs"] is sentinel_inputs
    assert payload["cycle"] == "937"
    assert payload["pair_attribution"] is mod.PAIR_ATTRIBUTION
    assert payload["cointegration"] is mod.COINT_SUMMARY
    assert payload["fired_conditions"] is mod.FIRED_CONDITIONS
    assert payload["cost_breakdown"] is mod.COST_BREAKDOWN


def test_build_payload_unchanged_both_when_fingerprints_stable(monkeypatch):
    monkeypatch.setattr(mod, "fingerprint", lambda path: "same")
    monkeypatch.setattr(mod, "load_inputs", dict)
    payload = mod.build_payload()
    assert payload["data_unchanged"] is True
    assert payload["config_unchanged"] is True


def test_render_experiment_synthetic_formatting_and_order():
    text = mod.render_experiment(_synthetic_payload())
    assert text.startswith("# Experiment: `pairs_001` failure analysis (pairs_001_failure_analysis)\n")
    assert "**Cycle 937.**" in text
    assert "- Hypothesis: `research/hypotheses/pairs_001.md`" in text
    assert "- Config: `config/pairs_candidate_001.yaml`" in text
    assert "| AAA/BBB | 0.012346 | -0.500000 | 7 |" in text
    assert "| AAA/BBB | 10 | 10 | 0.001000 | 0.250000 |" in text
    assert "| CCC/DDD | 10 | 3 | 0.500000 | 1.000000 |" in text
    # cost formatting: %.4f turnover, %.6% turnover drag, %.4% rest
    assert "| Realized turnover (per year) | 12.3457 units/yr |" in text
    assert "| Realized turnover cost drag | 0.123456%/yr |" in text
    assert "| Realized borrow drag (25 bp x short notional per rebalance) | 25.0000%/yr |" in text
    assert "| Gross excess (before any cost) annualized | 50.0000% |" in text
    assert "| Net excess after borrow annualized | -12.3457% |" in text
    # experiment fired-condition order is i, ii, iii, iv
    idx = [text.index(f"| {k} |") for k in ("i", "ii", "iii", "iv")]
    assert idx == sorted(idx)
    assert "| iii | none | no pair fails | **FIRED** |" in text
    assert "| i | -1.0 | >= 0.9 | **not fired** |" in text
    assert "- data/ unchanged: True" in text
    assert "- config/ unchanged: False" in text
    assert text.endswith("\n")


def test_render_report_synthetic_formatting_fails_and_fired_order():
    text = mod.render_report(_synthetic_payload())
    assert text.startswith("# Report: `pairs_001` failure analysis (pairs_001_failure_analysis)\n")
    assert "| AAA/BBB | 10 | 10 | False | 0.001000 | 0.250000 |" in text
    assert "| CCC/DDD | 10 | 3 | True | 0.500000 | 1.000000 |" in text
    assert "- Turnover: 12.3457 units/yr; turnover cost drag: 0.123456%/yr" in text
    assert "- Borrow: 25.0000%/yr (pre-registered 25 bp per unit short notional per rebalance)" in text
    assert "Net after borrow: -12.3457%/yr" in text
    # report fired-condition order is i, iii, iv, ii (different from experiment)
    idx = [text.index(f"- ({k})") for k in ("i", "iii", "iv", "ii")]
    assert idx == sorted(idx)
    assert "- (iii) no pair fails: observed none → **FIRED**" in text
    assert "- (i) >= 0.9: observed -1.0 → not fired" in text
    assert "```bash\npython research/pairs_001_failure_analysis.py" in text
    assert text.endswith("\n")


def test_render_real_payload_pins(payload):
    exp = mod.render_experiment(payload)
    rep = mod.render_report(payload)
    assert "| XLP/XLU | 0.009094 | 0.179750 | 226 |" in exp
    assert "| XLE/XLB | 36 | 1 | 0.022739 | 0.992559 |" in exp
    assert "| XLP/XLU | 36 | 14 | True | 0.001032 | 0.990904 |" in rep
    assert "| XLK/XLU | 36 | 10 | True | 0.001517 | 0.813088 |" in rep
    assert "- data/ unchanged: True" in exp
    assert "- config/ unchanged: True" in exp


def test_main_no_report_success_sorted_fired(capsys, monkeypatch):
    monkeypatch.setattr(mod, "build_payload", lambda: _synthetic_payload())
    assert mod.main(["--no-report"]) == 0
    out = capsys.readouterr().out
    assert "OVERALL: PASS" in out
    assert "PAIRS_ANALYZED|1" in out
    assert "FIRED|iii,iv" in out  # sorted keys, only FIRED outcomes
    assert "NET_EXCESS_AFTER_BORROW|-0.123457" in out
    assert "REPORT|(not written)" in out
    assert "EXPERIMENT|(not written)" in out


def test_main_no_fired_outcomes_prints_empty_fired(capsys, monkeypatch):
    p = _synthetic_payload()
    for c in p["fired_conditions"].values():
        c["outcome"] = "not fired"
    monkeypatch.setattr(mod, "build_payload", lambda: p)
    assert mod.main(["--no-report"]) == 0
    assert "FIRED|\n" in capsys.readouterr().out


def test_main_writes_reports_to_tmp_paths(tmp_path, capsys, monkeypatch):
    reports = tmp_path / "rep"
    experiments = tmp_path / "exp"
    out_report = reports / "out_rep.md"
    out_exp = experiments / "out_exp.md"
    monkeypatch.setattr(mod, "REPORTS_DIR", reports)
    monkeypatch.setattr(mod, "EXPERIMENTS_DIR", experiments)
    monkeypatch.setattr(mod, "OUT_REPORT", out_report)
    monkeypatch.setattr(mod, "OUT_EXP", out_exp)
    monkeypatch.setattr(mod, "build_payload", lambda: _synthetic_payload())
    assert mod.main([]) == 0
    assert out_report.read_text().startswith("# Report:")
    assert out_exp.read_text().startswith("# Experiment:")
    out = capsys.readouterr().out
    assert f"REPORT|{out_report}" in out
    assert f"EXPERIMENT|{out_exp}" in out


def test_main_analysis_error_returns_2_and_writes_nothing(tmp_path, capsys, monkeypatch):
    out_report = tmp_path / "r.md"
    out_exp = tmp_path / "e.md"
    monkeypatch.setattr(mod, "OUT_REPORT", out_report)
    monkeypatch.setattr(mod, "OUT_EXP", out_exp)

    def boom():
        raise mod.AnalysisError("required input missing: X")

    monkeypatch.setattr(mod, "build_payload", boom)
    assert mod.main([]) == 2
    assert "ERROR: required input missing: X" in capsys.readouterr().out
    assert not out_report.exists()
    assert not out_exp.exists()


def test_main_unexpected_error_propagates(monkeypatch):
    def boom():
        raise RuntimeError("unexpected")

    monkeypatch.setattr(mod, "build_payload", boom)
    with pytest.raises(RuntimeError, match="unexpected"):
        mod.main(["--no-report"])
