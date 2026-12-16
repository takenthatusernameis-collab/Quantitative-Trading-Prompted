import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from research.csmomentum_sample_gate_audit import (
    _fmt,
    breadth_stats,
    build_gate_table,
    compare_published,
    decimals_of,
    diagnostic_counts,
    max_disjoint_test_windows,
    mean_consecutive_overlap_days,
)

TOOL = REPO / "research" / "csmomentum_sample_gate_audit.py"
POLICY = REPO / "config" / "sample_policy.yaml"
CONFIG_CAND = REPO / "config" / "csmomentum_candidate_001.yaml"
REPORT = REPO / "research" / "reports" / "csmomentum_common_inception_gate_001.md"
RAW_DIR = REPO / "data" / "raw"

COMMITTED_ARTIFACTS = (
    "research/experiments/csmomentum_001_experiment_001.md",
    "research/experiments/csmomentum_baseline_wf_001.md",
    "research/reports/month_end_candidate_reaudit_001.md",
    "research/reports/promotion_feasibility_backtest_001.md",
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
        [sys.executable, str(TOOL), *args], check=False, capture_output=True, text=True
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
    assert all(c["pass"] for c in payload["checks"])
    assert payload["gate_scale"] == "backtest_sharpe_ratio"


@pytest.mark.parametrize(
    "body",
    [
        "schema_version: 1\n",
        "schema_version: 2\ncandidates:\n  csmomentum_001: {}\n",
        "schema_version: 1\ncandidates: {}\n",
        "schema_version: 1\ncandidates:\n  other: {}\n",
        "schema_version: 1\ncandidates:\n  csmomentum_001:\n    rule_id: wrong_rule\n",
        (
            "schema_version: 1\ncandidates:\n  csmomentum_001:\n"
            "    rule_id: common_inception_fully_populated\n"
            "    long_sample_diagnostic:\n      evaluation_sample: union_sample\n"
        ),
        (
            "schema_version: 1\ncandidates:\n  csmomentum_001:\n"
            "    rule_id: common_inception_fully_populated\n"
            "    common_inception: '2006-02-06'\n"
        ),
        (
            "schema_version: 1\ncandidates:\n  csmomentum_001:\n"
            "    rule_id: common_inception_fully_populated\n"
            "    long_sample_diagnostic:\n      evaluation_sample: common_inception_slice\n"
            "      publish_alongside: [union_sample]\n"
        ),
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


def test_fails_closed_when_the_policy_universe_differs_from_the_candidate(tmp_path):
    """A well-formed policy that names a different universe must not be accepted."""
    import yaml

    pol = yaml.safe_load(POLICY.read_text())
    pol["candidates"]["csmomentum_001"]["universe"] = ["SPY", "QQQ"]
    mismatched = tmp_path / "mismatched.yaml"
    mismatched.write_text(yaml.safe_dump(pol))
    r = run_tool("--policy", str(mismatched))
    assert r.returncode != 0
    assert "ERROR" in r.stderr + r.stdout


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


def test_common_inception_is_rederived_from_the_raw_cache():
    import pandas as pd
    import yaml

    cand = yaml.safe_load(CONFIG_CAND.read_text())
    first_dates = []
    for sym in cand["universe"]:
        df = pd.read_parquet(RAW_DIR / f"{sym}.parquet")
        first_dates.append(pd.Timestamp(pd.to_datetime(df.index).min()))
    expected = max(first_dates).date().isoformat()

    r = run_tool()
    assert r.returncode == 0, r.stderr
    payload = report_json()
    assert payload["common_inception"] == expected
    # every symbol's first date is published with its cache fingerprint
    for sym in cand["universe"]:
        info = payload["raw_cache_fingerprint"]["per_symbol"][sym]
        assert info["sha256"] == sha_file(RAW_DIR / f"{sym}.parquet")
        assert info["first_date"] == payload["raw_cache_fingerprint"]["per_symbol"][sym][
            "first_date"
        ]


def test_reproduces_the_committed_config_faithful_record(tool_run):
    """The reproduction anchor: research/reports/month_end_candidate_reaudit_001.md."""
    payload = report_json()
    anchor = payload["reproduction_anchor"]
    assert anchor["matches"] is True
    observed = {row["metric"]: row["observed"] for row in anchor["rows"]}
    assert observed["n_folds"] == 48
    assert observed["mean_test_sharpe"] == pytest.approx(0.6975, abs=1e-4)
    assert observed["mean_test_sharpe_canonical"] == pytest.approx(0.8404, abs=1e-4)
    assert observed["median_test_sharpe"] == pytest.approx(0.6179, abs=1e-4)
    assert observed["pct_positive_sharpe"] == pytest.approx(0.7917, abs=1e-4)
    assert observed["total_test_trades"] == 400
    assert all(row["match"] for row in anchor["rows"])


def test_does_not_produce_the_legacy_or_daily_values(tool_run):
    payload = report_json()
    assert payload["forbidden_values"], "the forbidden values must be published"
    for row in payload["forbidden_values"]:
        assert row["produced"] is False
    mean = payload["samples"]["union_sample"]["walk_forward"]["mean_test_sharpe"]
    assert mean != pytest.approx(0.6868, abs=1e-4)
    assert mean != pytest.approx(0.6928, abs=1e-4)


def test_three_samples_publish_their_gate_table(tool_run):
    payload = report_json()
    for name in SAMPLES:
        sample = payload["samples"][name]
        wf = sample["walk_forward"]
        assert wf["n_folds"] > 0
        assert len(wf["folds"]) == wf["n_folds"]
        assert wf["mean_test_sharpe"] == pytest.approx(
            sum(f["test_sharpe"] for f in wf["folds"]) / wf["n_folds"], abs=1e-9
        )
        gates = {g["gate"]: g for g in sample["gates"]}
        assert set(gates) == {
            "wf_mean_oos_sharpe",
            "positive_fold_rate",
            "pooled_oos_trades",
            "plateau",
        }
        assert gates["plateau"]["status"] == "NOT EVALUATED"
        assert gates["plateau"]["observed"] is None
        assert gates["plateau"]["reason"].strip()
        assert sample["decision"]["label"]
        assert len(sample["fold_diagnostics"]) == wf["n_folds"]


def test_the_decision_does_not_move_on_any_sample(tool_run):
    payload = report_json()
    for name in SAMPLES:
        sample = payload["samples"][name]
        gates = {g["gate"]: g for g in sample["gates"]}
        assert gates["wf_mean_oos_sharpe"]["status"] == "FAIL"
        assert gates["positive_fold_rate"]["status"] == "PASS"
        assert gates["pooled_oos_trades"]["status"] == "PASS"
        assert sample["decision"]["label"] == "Rejected/Failed"
        assert sample["decision"]["falsified"] is True


def test_the_evaluation_window_ends_at_the_frozen_test_end(tool_run):
    import yaml

    cand = yaml.safe_load(CONFIG_CAND.read_text())
    test_end = str(cand["evaluation"]["splits"]["test_end"])
    payload = report_json()
    for name in SAMPLES:
        assert payload["samples"][name]["end_date"] == test_end


def test_two_runs_agree_bit_for_bit(tool_run):
    first_bytes = REPORT.read_bytes()
    first_stdout = tool_run.stdout
    second = run_tool()
    assert second.returncode == 0, second.stderr
    assert REPORT.read_bytes() == first_bytes
    assert second.stdout == first_stdout


def test_changed_paths_names_added_removed_and_modified():
    """The FAIL-path diagnostic must name exactly what changed.

    A read-only audit that writes nothing under data/ or config/ must be able to
    distinguish its own (non-existent) write from a concurrent external write by
    naming the changed paths, so a spurious FAIL is diagnosable rather than
    ambiguous. This exercises the pure helper used on that path.
    """
    sys.path.insert(0, str(REPO))
    from research.csmomentum_sample_gate_audit import changed_paths

    before = {
        "data/a.parquet": "h1",
        "data/b.parquet": "h2",
        "data/gone.parquet": "h3",
    }
    after = {
        "data/a.parquet": "h1",  # unchanged -> excluded
        "data/b.parquet": "h2-changed",  # modified -> included
        "data/new.parquet": "h4",  # added -> included
    }
    assert changed_paths(before, after) == ["data/b.parquet", "data/gone.parquet", "data/new.parquet"]
    assert changed_paths(before, before) == []


def test_decimals_of_counts_digits_after_decimal():
    assert decimals_of("0.6975") == 4
    assert decimals_of("1.5") == 1
    assert decimals_of("1") == 0
    assert decimals_of("1.0") == 1
    assert decimals_of("100") == 0


def test_max_disjoint_test_windows_empty_single_and_greedy():
    assert max_disjoint_test_windows([]) == 0
    assert (
        max_disjoint_test_windows(
            [{"test_start": "2026-01-01", "test_end": "2026-01-10"}]
        )
        == 1
    )
    disjoint = [
        {"test_start": "2026-01-01", "test_end": "2026-01-10"},
        {"test_start": "2026-01-11", "test_end": "2026-01-20"},
        {"test_start": "2026-01-21", "test_end": "2026-01-30"},
    ]
    assert max_disjoint_test_windows(disjoint) == 3
    overlapping = [
        {"test_start": "2026-01-01", "test_end": "2026-01-15"},
        {"test_start": "2026-01-10", "test_end": "2026-01-25"},
        {"test_start": "2026-01-20", "test_end": "2026-01-30"},
    ]
    assert max_disjoint_test_windows(overlapping) == 2


def test_mean_consecutive_overlap_days_empty_single_overlap_and_none():
    assert mean_consecutive_overlap_days([]) == 0.0
    assert (
        mean_consecutive_overlap_days(
            [{"test_start": "2026-01-01", "test_end": "2026-01-10"}]
        )
        == 0.0
    )
    overlap = [
        {"test_start": "2026-01-01", "test_end": "2026-01-15"},
        {"test_start": "2026-01-10", "test_end": "2026-01-25"},
    ]
    assert mean_consecutive_overlap_days(overlap) == 5.0
    none = [
        {"test_start": "2026-01-01", "test_end": "2026-01-10"},
        {"test_start": "2026-01-15", "test_end": "2026-01-25"},
    ]
    assert mean_consecutive_overlap_days(none) == 0.0


def test_breadth_stats_empty_mixed_and_all_above_fallback():
    empty = pd.Series([], dtype=int)
    assert breadth_stats(empty) == {
        "sessions": 0,
        "sessions_with_zero_selectable_assets": 0,
    }
    idx = pd.date_range("2026-01-01", periods=5)
    s = pd.Series([0, 3, 5, 10, 2], index=idx)
    st = breadth_stats(s)
    assert st["sessions"] == 5
    assert st["opening_breadth"] == 0
    assert st["breadth_min"] == 0
    assert st["breadth_median"] == 3.0
    assert st["breadth_max"] == 10
    assert st["sessions_with_zero_selectable_assets"] == 1
    assert st["sessions_below_fallback"] == 3
    assert st["first_session_below_fallback"] == "2026-01-01"
    assert st["last_session_below_fallback"] == "2026-01-05"
    assert st["first_session_with_a_selectable_asset"] == "2026-01-02"
    all_above = pd.Series([5, 6, 7], index=idx[:3])
    st = breadth_stats(all_above)
    assert st["sessions_below_fallback"] == 0
    assert st["sessions_with_zero_selectable_assets"] == 0


def test_diagnostic_counts_empty_and_populated():
    assert diagnostic_counts([]) == {"folds": 0}
    diag = [
        {
            "train_end_assets_valid_momentum": 3,
            "train_min_assets_valid_momentum": 2,
            "test_start_assets_valid_momentum": 4,
            "test_min_assets_valid_momentum": 4,
            "test_sessions_in_sample": 5,
            "test_sessions_below_fallback": 5,
        },
        {
            "train_end_assets_valid_momentum": 6,
            "train_min_assets_valid_momentum": 6,
            "test_start_assets_valid_momentum": 6,
            "test_min_assets_valid_momentum": 6,
            "test_sessions_in_sample": 5,
            "test_sessions_below_fallback": 0,
        },
    ]
    out = diagnostic_counts(diag)
    assert out["folds"] == 2
    assert out["folds_with_train_end_breadth_below_fallback"] == 1
    assert out["folds_with_train_window_breadth_below_fallback"] == 1
    assert out["folds_with_test_window_breadth_below_fallback"] == 1
    assert out["folds_entirely_below_fallback_in_test"] == 1
    assert out["min_train_end_assets_valid_momentum"] == 3
    assert out["min_test_start_assets_valid_momentum"] == 4
    assert out["min_test_min_assets_valid_momentum"] == 4


def test_build_gate_table_pass_fail_boundaries_and_plateau():
    gate_cfg = {
        "wf_mean_oos_sharpe_min": 0.9,
        "positive_fold_rate_min": 0.5,
        "pooled_oos_trades_min": 100,
        "plateau_fraction_min": 0.66,
    }
    wf = {"mean_test_sharpe": 0.95, "pct_positive_sharpe": 0.8, "total_test_trades": 200}
    gates = build_gate_table(wf, gate_cfg)
    assert {g["gate"]: g["status"] for g in gates} == {
        "wf_mean_oos_sharpe": "PASS",
        "positive_fold_rate": "PASS",
        "pooled_oos_trades": "PASS",
        "plateau": "NOT EVALUATED",
    }
    wf = {"mean_test_sharpe": 0.9, "pct_positive_sharpe": 0.5, "total_test_trades": 101}
    gates = build_gate_table(wf, gate_cfg)
    assert gates[0]["status"] == "PASS"
    assert gates[1]["status"] == "PASS"
    assert gates[2]["status"] == "PASS"
    wf = {"mean_test_sharpe": 0.89, "pct_positive_sharpe": 0.49, "total_test_trades": 99}
    gates = build_gate_table(wf, gate_cfg)
    assert gates[0]["status"] == "FAIL"
    assert gates[1]["status"] == "FAIL"
    assert gates[2]["status"] == "FAIL"
    plat = next(g for g in gates if g["gate"] == "plateau")
    assert plat["status"] == "NOT EVALUATED"
    assert plat["observed"] is None
    assert plat["reason"]


def test_compare_published_match_tolerance_and_decimals():
    r = compare_published(0.6975, "0.6975")
    assert r["match"] is True
    assert r["decimals"] == 4
    assert r["tolerance"] == 1e-4
    assert r["abs_diff"] == 0.0
    r = compare_published(0.6976, "0.6975")
    assert r["match"] is True
    r = compare_published(0.69761, "0.6975")
    assert r["match"] is False
    r = compare_published(48, "48")
    assert r["match"] is True
    assert r["decimals"] == 0
    assert r["tolerance"] == 1.0


def test_fmt_none_nan_and_formatting():
    import math

    assert _fmt(None) == "n/a"
    assert _fmt(float("nan")) == "nan"
    assert _fmt(0.6975, ".4f") == "0.6975"
    assert _fmt(1.5, ".2f") == "1.50"
    assert _fmt(math.inf) == "inf"
