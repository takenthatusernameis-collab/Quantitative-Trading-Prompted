"""Cycle 940: tests for the repository-wide bootstrap seed audit."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import bootstrap_seed_audit as audit
from research.bootstrap_seed_audit import (
    CANDIDATE_EVALUATOR_GLOB,
    REPORTS_DIR,
    SCAN_ROOTS,
    TARGETS,
    _is_target,
    _python_files,
    _seed_state,
    _site_rows,
    main,
    render_experiment,
    render_report,
    run_checks,
    scan,
)


def _classify(source: str) -> list[bool]:
    """Classify every audited call in a python snippet."""
    tree = ast.parse(source)
    states: list[bool] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name not in TARGETS:
            continue
        states.append(_seed_state(node, TARGETS[name])[0])
    return states


def test_a_seeded_call_is_recognised():
    assert _classify("compute_dsr(x, n_configs=1, seed=42)") == [True]
    assert _classify("compute_psr(x, sr_target=0.0, n_bootstrap=10, block_size=22, seed=7)") == [True]
    assert _classify("block_bootstrap_sharpe(x, n_samples=10, block_size=22, seed=7)") == [True]


def test_an_unseeded_call_is_recognised():
    assert _classify("compute_dsr(x, n_configs=1)") == [False]
    assert _classify("compute_psr(x, sr_target=0.0, n_bootstrap=10, block_size=22)") == [False]
    assert _classify("block_bootstrap_sharpe(x, n_samples=10, block_size=22)") == [False]


def test_an_explicit_none_seed_counts_as_unseeded():
    assert _classify("compute_dsr(x, n_configs=1, seed=None)") == [False]


def test_the_scan_finds_the_bootstrap_call_sites():
    result = scan()
    assert result["call_sites"], "no bootstrap call site was found"
    assert not result["parse_errors"], result["parse_errors"]
    files = {site["file"] for site in result["call_sites"]}
    assert "research/liquidity_001_evaluation.py" in files
    assert "research/leadlag_001_evaluation.py" in files


def test_every_candidate_evaluator_seeds_its_bootstrap():
    """The gate: a candidate evaluator must never publish an unseeded statistic."""
    result = scan()
    assert result["offending_evaluators"] == []
    checks = {check["name"]: check for check in run_checks(result)}
    assert checks["candidate_evaluators_seed_every_bootstrap"]["pass"] is True


def test_the_candidate_evaluator_glob_covers_the_published_evaluators():
    evaluators = sorted(
        path.name for path in REPO_ROOT.glob(CANDIDATE_EVALUATOR_GLOB)
    )
    for name in (
        "leadlag_001_evaluation.py",
        "liquidity_001_evaluation.py",
        "pairs_001_evaluation.py",
        "reversal_001_evaluation.py",
    ):
        assert name in evaluators


def test_the_scan_is_deterministic():
    first = scan()
    second = scan()
    assert first == second


def _first_call(source: str) -> ast.Call:
    tree = ast.parse(source)
    return next(node for node in ast.walk(tree) if isinstance(node, ast.Call))


def _classify_full(source: str) -> tuple[str | None, bool, str]:
    node = _first_call(source)
    name = _is_target(node)
    if name is None:
        return None, False, ""
    seeded, expression = _seed_state(node, TARGETS[name])
    return name, seeded, expression


def test_frozen_targets_paths_and_roots_are_pinned():
    assert audit.CYCLE == "940"
    assert TARGETS == {
        "compute_dsr": {"seed_index": 5, "required": 2},
        "compute_psr": {"seed_index": 4, "required": 1},
        "block_bootstrap_sharpe": {"seed_index": 3, "required": 1},
    }
    assert SCAN_ROOTS == ("research", "src")
    assert CANDIDATE_EVALUATOR_GLOB == "research/*_evaluation.py"
    assert REPORTS_DIR == REPO_ROOT / "research" / "reports"
    assert audit.EXPERIMENTS_DIR == REPO_ROOT / "research" / "experiments"
    assert audit.OUT_REPORT == REPORTS_DIR / "bootstrap_seed_audit_001.md"
    assert audit.OUT_EXP == audit.EXPERIMENTS_DIR / "bootstrap_seed_audit_001.md"


def test_is_target_recognises_bare_and_attribute_calls_only():
    assert _is_target(_first_call("compute_dsr(x)")) == "compute_dsr"
    assert _is_target(_first_call("mod.compute_psr(x)")) == "compute_psr"
    assert _is_target(_first_call("obj.block_bootstrap_sharpe(x)")) == "block_bootstrap_sharpe"
    assert _is_target(_first_call("other(x)")) is None
    assert _is_target(_first_call("mod.other(x)")) is None
    assert _is_target(_first_call("funcs[0](x)")) is None
    assert _is_target(_first_call("get()(x)")) is None


def test_seed_state_positional_seed_slots_for_each_target():
    assert _classify_full("compute_psr(x, 0.0, 10, 22, 7)") == ("compute_psr", True, "7")
    assert _classify_full("compute_psr(x, 0.0, 10, 22, None)") == ("compute_psr", False, "None")
    assert _classify_full("compute_psr(x, 0.0, 10, 22)") == ("compute_psr", False, "")
    assert _classify_full("compute_dsr(x, 2, 1.5, 252, 100, 42)") == ("compute_dsr", True, "42")
    assert _classify_full("compute_dsr(x, 2, 1.5, 252, 100)") == ("compute_dsr", False, "")
    assert _classify_full("block_bootstrap_sharpe(x, 10, 22, 7)") == (
        "block_bootstrap_sharpe",
        True,
        "7",
    )
    assert _classify_full("block_bootstrap_sharpe(x, 10, 22)") == (
        "block_bootstrap_sharpe",
        False,
        "",
    )


def test_seed_state_keyword_takes_precedence_over_positional():
    # a seed= keyword is consulted before the positional seed slot
    assert _classify_full("compute_psr(x, 0, 1, 2, 99, seed=None)") == (
        "compute_psr",
        False,
        "None",
    )
    assert _classify_full("compute_psr(x, 0, 1, 2, None, seed=5)") == (
        "compute_psr",
        True,
        "5",
    )


def test_seed_state_preserves_expression_and_zero_false_are_seeded():
    assert _classify_full("compute_psr(x, seed=SEED_VAR)") == ("compute_psr", True, "SEED_VAR")
    assert _classify_full("compute_psr(x, seed=1+2)") == ("compute_psr", True, "1 + 2")
    assert _classify_full("compute_psr(x, seed=0)") == ("compute_psr", True, "0")
    assert _classify_full("compute_psr(x, seed=False)") == ("compute_psr", True, "False")
    assert _classify_full("compute_psr(x, seed=None)") == ("compute_psr", False, "None")


def test_seed_state_double_star_kwargs_seed_is_not_detected():
    assert _classify_full("compute_psr(x, **{'seed': 5})") == ("compute_psr", False, "")
    assert _classify_full("compute_psr(x, seed=5, **kw)") == ("compute_psr", True, "5")


def test_run_checks_branches_on_synthetic_result():
    failing = {
        "call_sites": [1, 2],
        "unseeded": [1],
        "candidate_evaluators": ["a"],
        "offending_evaluators": ["x.py", "y.py"],
        "parse_errors": ["e"],
    }
    checks = {c["name"]: c for c in run_checks(failing)}
    assert [c["name"] for c in run_checks(failing)] == [
        "repository_parses",
        "candidate_evaluators_seed_every_bootstrap",
        "bootstrap_call_sites_found",
    ]
    assert checks["repository_parses"]["pass"] is False
    assert checks["candidate_evaluators_seed_every_bootstrap"]["pass"] is False
    assert checks["candidate_evaluators_seed_every_bootstrap"]["detail"] == (
        "unseeded bootstrap in x.py, y.py"
    )
    assert checks["bootstrap_call_sites_found"]["detail"] == "2 bootstrap call sites scanned"

    empty = {
        "call_sites": [],
        "unseeded": [],
        "candidate_evaluators": [],
        "offending_evaluators": [],
        "parse_errors": [],
    }
    checks = {c["name"]: c for c in run_checks(empty)}
    assert checks["repository_parses"]["pass"] is True
    assert checks["candidate_evaluators_seed_every_bootstrap"]["pass"] is True
    assert checks["bootstrap_call_sites_found"]["pass"] is False
    assert checks["bootstrap_call_sites_found"]["detail"] == "0 bootstrap call sites scanned"


def test_site_rows_render_seeded_unseeded_and_none_seed():
    rows = _site_rows(
        [
            {"file": "a.py", "line": 3, "function": "compute_psr", "seeded": True, "seed": "42"},
            {"file": "b.py", "line": 1, "function": "compute_dsr", "seeded": False, "seed": ""},
            {"file": "c.py", "line": 9, "function": "compute_psr", "seeded": False, "seed": "None"},
        ]
    )
    assert rows == [
        "| `a.py:3` | `compute_psr` | seeded | `42` |",
        "| `b.py:1` | `compute_dsr` | **unseeded** | (none) |",
        "| `c.py:9` | `compute_psr` | **unseeded** | `None` |",
    ]


def _fake_result(unseeded: list[dict]) -> dict:
    seeded_site = {
        "file": "research/ok.py",
        "line": 1,
        "function": "compute_psr",
        "seeded": True,
        "seed": "7",
    }
    return {
        "call_sites": [seeded_site, *unseeded],
        "unseeded": unseeded,
        "candidate_evaluators": ["research/ok_evaluation.py"],
        "offending_evaluators": [],
        "parse_errors": [],
    }


def test_render_report_counts_checks_and_unseeded_section():
    unseeded_site = {
        "file": "research/legacy.py",
        "line": 5,
        "function": "compute_dsr",
        "seeded": False,
        "seed": "",
    }
    result = _fake_result([unseeded_site])
    report = render_report(result, run_checks(result))
    assert report.startswith("# Report: bootstrap seed audit (bootstrap_seed_audit)\n")
    assert "| Bootstrap call sites scanned | 2 |" in report
    assert "| Seeded call sites | 1 |" in report
    assert "| Unseeded call sites | 1 |" in report
    assert "| Candidate evaluators audited | 1 |" in report
    assert "| `repository_parses` | PASS |" in report
    assert "## Unseeded call sites (findings)" in report
    assert "| `research/legacy.py:5` | `compute_dsr` | **unseeded** | (none) |" in report
    assert report == render_report(result, run_checks(result))
    assert report.endswith("\n")

    clean = _fake_result([])
    clean_report = render_report(clean, run_checks(clean))
    assert "## Unseeded call sites (findings)" not in clean_report
    assert "| Seeded call sites | 1 |" in clean_report


def test_render_experiment_counts_and_check_lines():
    unseeded_site = {
        "file": "research/legacy.py",
        "line": 5,
        "function": "compute_dsr",
        "seeded": False,
        "seed": "",
    }
    result = _fake_result([unseeded_site])
    checks = run_checks(result)
    experiment = render_experiment(result, checks)
    assert experiment.startswith("# Experiment: bootstrap seed audit (bootstrap_seed_audit)\n")
    assert "| Bootstrap call sites scanned | 2 |" in experiment
    assert "| Unseeded call sites | 1 |" in experiment
    assert "| Seeded call sites |" not in experiment
    assert "- `repository_parses`: PASS -- every python file under research/ and src/ parses" in experiment
    assert "python research/bootstrap_seed_audit.py" in experiment
    assert experiment == render_experiment(result, checks)

    failing_checks = [{"name": "repository_parses", "pass": False, "detail": "boom"}]
    assert "- `repository_parses`: **FAIL** -- boom" in render_experiment(result, failing_checks)


def test_python_files_are_sorted_scoped_and_exclude_pycache():
    files = _python_files()
    assert files == sorted(files)
    assert files
    assert all(path.suffix == ".py" for path in files)
    assert all(path.relative_to(REPO_ROOT).parts[0] in SCAN_ROOTS for path in files)
    assert all("__pycache__" not in path.parts for path in files)
    assert REPO_ROOT / "research" / "bootstrap_seed_audit.py" in files
    assert any(
        path.relative_to(REPO_ROOT).parts[0] == "src" for path in files
    )


def test_scan_result_shape_sorting_and_partitions():
    result = scan()
    assert set(result) == {
        "call_sites",
        "unseeded",
        "candidate_evaluators",
        "offending_evaluators",
        "parse_errors",
    }
    sites = result["call_sites"]
    assert sites == sorted(sites, key=lambda s: (s["file"], s["line"], s["function"]))
    assert result["unseeded"] == [s for s in sites if not s["seeded"]]
    assert len(sites) == len(result["unseeded"]) + sum(1 for s in sites if s["seeded"])
    assert result["candidate_evaluators"] == sorted(result["candidate_evaluators"])
    assert set(result["offending_evaluators"]) <= set(result["candidate_evaluators"])
    assert set(result["offending_evaluators"]) <= {s["file"] for s in result["unseeded"]}
    for site in sites:
        assert set(site) == {"file", "line", "function", "seeded", "seed"}
        assert site["function"] in TARGETS
        assert isinstance(site["seeded"], bool)
        assert isinstance(site["seed"], str)


def test_main_without_write_prints_lines_and_returns_status(monkeypatch, capsys):
    passing = _fake_result([])
    monkeypatch.setattr(audit, "scan", lambda: passing)
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "OVERALL: PASS" in out
    assert "CHECK|repository_parses|PASS|" in out
    assert "CALL_SITES|1" in out
    assert "UNSEEDED|0" in out
    assert "REPORT|(not written: no --write)" in out
    assert "EXPERIMENT|(not written: no --write)" in out

    failing = _fake_result(
        [
            {
                "file": "research/bad_evaluation.py",
                "line": 2,
                "function": "compute_psr",
                "seeded": False,
                "seed": "",
            }
        ]
    )
    failing["offending_evaluators"] = ["research/bad_evaluation.py"]
    monkeypatch.setattr(audit, "scan", lambda: failing)
    assert main([]) == 1
    out = capsys.readouterr().out
    assert "OVERALL: FAIL" in out
    assert "CHECK|candidate_evaluators_seed_every_bootstrap|FAIL|" in out
    assert "UNSEEDED_SITE|research/bad_evaluation.py:2|compute_psr" in out


def test_main_with_write_writes_rendered_files_to_tmp(monkeypatch, tmp_path, capsys):
    result = _fake_result([])
    monkeypatch.setattr(audit, "scan", lambda: result)
    reports_dir = tmp_path / "reports"
    experiments_dir = tmp_path / "experiments"
    out_report = reports_dir / "bootstrap_seed_audit_001.md"
    out_exp = experiments_dir / "bootstrap_seed_audit_001.md"
    monkeypatch.setattr(audit, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(audit, "EXPERIMENTS_DIR", experiments_dir)
    monkeypatch.setattr(audit, "OUT_REPORT", out_report)
    monkeypatch.setattr(audit, "OUT_EXP", out_exp)
    assert main(["--write"]) == 0
    checks = run_checks(result)
    assert out_report.read_text() == render_report(result, checks)
    assert out_exp.read_text() == render_experiment(result, checks)
    out = capsys.readouterr().out
    assert f"REPORT|{out_report}" in out
    assert f"EXPERIMENT|{out_exp}" in out
