import hashlib
import inspect
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import research.csmomentum_walkforward_embargo_audit as audit

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "research" / "csmomentum_walkforward_embargo_audit.py"
POLICY = REPO / "config" / "sample_policy.yaml"
REPORT = REPO / "research" / "reports" / "csmomentum_walkforward_embargo_001.md"
EXP = REPO / "research" / "experiments" / "csmomentum_walkforward_embargo_001.md"
RAW_DIR = REPO / "data" / "raw"

COMMITTED_ARTIFACTS = (
    "research/experiments/csmomentum_001_experiment_001.md",
    "research/experiments/csmomentum_baseline_wf_001.md",
    "research/reports/month_end_candidate_reaudit_001.md",
    "research/reports/promotion_feasibility_backtest_001.md",
    "research/reports/csmomentum_common_inception_gate_001.md",
)

SAMPLES = ("union_sample", "common_inception_slice", "common_inception_window")


def sha_tree(root):
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(REPO))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_tool(*args):
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True,
        check=False,
    )


def report_json():
    text = REPORT.read_text()
    block = text.split("```json", 1)[1].split("```", 1)[0]
    return json.loads(block)


@pytest.fixture(scope="module")
def tool_run():
    return run_tool()


def test_tool_overall_pass(tool_run):
    assert tool_run.returncode == 0, tool_run.stderr
    assert "OVERALL: PASS" in tool_run.stdout
    payload = report_json()
    assert payload["overall"] == "PASS"
    assert payload["candidate"] == "csmomentum_001"


@pytest.mark.parametrize(
    "body",
    [
        "schema_version: 1\n",
        "schema_version: 2\ncandidates:\n  csmomentum_001: {}\n",
        "schema_version: 1\ncandidates: {}\n",
        "schema_version: 1\ncandidates:\n  other: {}\n",
        "schema_version: 1\ncandidates:\n  csmomentum_001:\n    rule_id: wrong_rule\n",
    ],
)
def test_fails_closed_bad_policy(tmp_path, body):
    bad = tmp_path / "bad.yaml"
    bad.write_text(body)
    r = run_tool("--policy", str(bad))
    assert r.returncode != 0
    assert "ERROR" in r.stderr + r.stdout


def test_fails_closed_missing_policy(tmp_path):
    r = run_tool("--policy", str(tmp_path / "absent.yaml"))
    assert r.returncode != 0
    assert "ERROR" in r.stderr + r.stdout


def test_anchor_reproduces(tool_run):
    payload = report_json()
    assert payload["anchor"]["matches"] is True
    assert payload["published_design"]["union_sample"]["wf"]["n_folds"] == 48
    assert abs(payload["published_design"]["union_sample"]["wf"]["mean_test_sharpe"] - 0.6975) <= 1e-4


def test_design_a_disjoint_and_published_has_overlap(tool_run):
    payload = report_json()
    # published has overlap
    assert payload["published_design"]["union_sample"]["independence"]["mean_consecutive_overlap_days"] > 0
    # design a is disjoint
    a = payload["design_a_nonoverlapping"]["union_sample"]
    assert a["independence"]["mean_consecutive_overlap_days"] == 0.0
    assert a["independence"]["max_disjoint_test_windows"] == len(a["rows"])


def test_data_and_config_untouched():
    before_data = sha_tree(REPO / "data")
    before_config = sha_tree(REPO / "config")
    r = run_tool()
    assert r.returncode == 0, r.stderr
    assert sha_tree(REPO / "data") == before_data
    assert sha_tree(REPO / "config") == before_config


def test_committed_artifacts_untouched():
    before = {rel: sha_file(REPO / rel) for rel in COMMITTED_ARTIFACTS}
    r = run_tool()
    assert r.returncode == 0, r.stderr
    after = {rel: sha_file(REPO / rel) for rel in COMMITTED_ARTIFACTS}
    assert after == before


def test_two_runs_identical():
    r1 = run_tool()
    assert r1.returncode == 0
    content1 = REPORT.read_text()
    exp1 = EXP.read_text()
    r2 = run_tool()
    assert r2.returncode == 0
    assert REPORT.read_text() == content1
    assert EXP.read_text() == exp1


# --- Synthetic unit tests (no subprocess, no canonical writes) ---


def test_frozen_constants_and_paths():
    assert audit.CANDIDATE_ID == "csmomentum_001"
    assert audit.SAMPLES == (
        "union_sample",
        "common_inception_slice",
        "common_inception_window",
    )
    assert audit.PUBLISHED_UNION_WF == {
        "n_folds": "48",
        "mean_test_sharpe": "0.6975",
        "mean_test_sharpe_canonical": "0.8404",
        "median_test_sharpe": "0.6179",
        "pct_positive_sharpe": "0.7917",
        "total_test_trades": "400",
    }
    assert audit.FORBIDDEN_UNION_WF == {
        "legacy_calendar_path": "0.6868",
        "daily_rerank_path": "0.6928",
    }
    assert audit.CONFIG_CAND.name == "csmomentum_candidate_001.yaml"
    assert audit.POLICY_DEFAULT.name == "sample_policy.yaml"
    assert audit.OUT_REPORT.name == "csmomentum_walkforward_embargo_001.md"
    assert audit.OUT_EXP.name == "csmomentum_walkforward_embargo_001.md"
    assert audit.OUT_REPORT.parent.name == "reports"
    assert audit.OUT_EXP.parent.name == "experiments"


def test_compute_fold_independence_empty_and_single():
    assert audit.compute_fold_independence([]) == {
        "mean_consecutive_overlap_days": 0.0,
        "max_disjoint_test_windows": 0,
    }
    one = [{"test_start": "2020-01-06", "test_end": "2020-01-17"}]
    out = audit.compute_fold_independence(one)
    assert out == {"mean_consecutive_overlap_days": 0.0,
                   "max_disjoint_test_windows": 1}
    assert isinstance(out["mean_consecutive_overlap_days"], float)
    assert isinstance(out["max_disjoint_test_windows"], int)


def test_compute_fold_independence_overlap_closed_form():
    folds = [
        {"test_start": "2020-01-01", "test_end": "2020-01-31"},
        # 10 calendar days before prev test_end -> overlap 10
        {"test_start": "2020-01-21", "test_end": "2020-02-20"},
        # after prev end -> overlap 0; greedy disjoint = 2 (fold1, fold3)
        {"test_start": "2020-03-02", "test_end": "2020-03-31"},
    ]
    assert audit.compute_fold_independence(folds) == {
        "mean_consecutive_overlap_days": 5.0,
        "max_disjoint_test_windows": 2,
    }


def test_generate_design_a_delegates_positionally(monkeypatch):
    seen = {}

    def fake(*args):
        seen["args"] = args
        return [{"sentinel": 1}]

    monkeypatch.setattr(audit, "generate_walkforward_splits", fake)
    out = audit.generate_design_a_splits(
        "2020-01-01", "2030-01-01", train_years=2.0, test_months=3.0,
        step_months=9.0, purge_days=4, embargo_days=6,
    )
    assert out == [{"sentinel": 1}]
    assert seen["args"] == (
        "2020-01-01", "2030-01-01", 2.0, 3.0, 9.0, 4, 6,
    )


def test_generator_signature_defaults():
    pa = inspect.signature(audit.generate_design_a_splits).parameters
    assert [pa[k].default for k in (
        "train_years", "test_months", "step_months",
        "purge_days", "embargo_days")] == [10.0, 12.0, 12.0, 21, 21]
    pb = inspect.signature(audit.generate_design_b_splits).parameters
    assert [pb[k].default for k in (
        "train_years", "test_months", "purge_days", "embargo_days",
    )] == [10.0, 12.0, 21, 21]
    assert "step_months" not in pb


def test_design_b_empty_and_short_ranges():
    assert audit.generate_design_b_splits("2020-01-10", "2020-01-01") == []
    assert audit.generate_design_b_splits(
        "2020-01-01", "2020-06-01", train_years=1.0, test_months=1.0,
    ) == []
    # Train fits but the 12m test window is truncated -> fold dropped.
    assert audit.generate_design_b_splits(
        "2020-01-01", "2021-06-30", train_years=1.0, test_months=12.0,
        purge_days=0, embargo_days=0,
    ) == []


def test_design_b_closed_form_indices_and_gaps():
    splits = audit.generate_design_b_splits(
        "2020-01-01", "2022-12-31", train_years=1.0, test_months=1.0,
        purge_days=5, embargo_days=7,
    )
    assert len(splits) == 2
    assert splits[0] == {
        "train_start": "2020-01-01", "train_end": "2020-12-17",
        "test_start": "2020-12-25", "test_end": "2021-01-22",
        "train_start_idx": 0, "train_end_idx": 251,
        "test_start_idx": 257, "test_end_idx": 277,
    }
    assert splits[1]["train_start_idx"] == 285
    for prev, nxt in itertools.pairwise(splits):
        # Purge gap between train end and test start; embargo gap before
        # the next train start.
        assert prev["test_start_idx"] - prev["train_end_idx"] - 1 == 5
        assert nxt["train_start_idx"] - prev["test_end_idx"] - 1 == 7


def test_design_b_int_truncation_and_fold_cap():
    splits = audit.generate_design_b_splits(
        "2020-01-01", "2025-12-31", train_years=1.5, test_months=2.5,
        purge_days=3, embargo_days=4,
    )
    # int(1.5*252)=378 train rows (idx 0..377); int(2.5*21)=52 test rows.
    assert splits[0]["train_end_idx"] == 377
    assert splits[0]["test_start_idx"] == 381
    assert splits[0]["test_end_idx"] == 432
    tiny = audit.generate_design_b_splits(
        "2020-01-01", "2023-12-31", train_years=0.004, test_months=0.05,
        purge_days=0, embargo_days=0,
    )
    assert len(tiny) == 201
    assert tiny[0]["train_end_idx"] == 0
    assert tiny[-1]["train_start_idx"] == 400
