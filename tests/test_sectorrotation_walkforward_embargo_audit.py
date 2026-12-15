import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import research.sectorrotation_walkforward_embargo_audit as mod


def test_run():
    r = subprocess.run([sys.executable, "research/sectorrotation_walkforward_embargo_audit.py"], cwd=REPO, capture_output=True, text=True, check=True)
    assert "OVERALL: PASS" in r.stdout


def test_artifacts_exist():
    assert (REPO / "research/reports/sectorrotation_walkforward_embargo_001.md").exists()
    assert (REPO / "research/experiments/sectorrotation_walkforward_embargo_001.md").exists()


def test_determinism():
    subprocess.run([sys.executable, "research/sectorrotation_walkforward_embargo_audit.py"], cwd=REPO, capture_output=True, text=True, check=True)
    h1 = (REPO / "research/reports/sectorrotation_walkforward_embargo_001.md").read_text()
    subprocess.run([sys.executable, "research/sectorrotation_walkforward_embargo_audit.py"], cwd=REPO, capture_output=True, text=True, check=True)
    h2 = (REPO / "research/reports/sectorrotation_walkforward_embargo_001.md").read_text()
    assert h1 == h2


def test_frozen_anchor_and_paths():
    assert mod.PUBLISHED_WF_MEAN == 0.847243
    assert mod.OUT_REPORT == REPO / "research" / "reports" / "sectorrotation_walkforward_embargo_001.md"
    assert mod.OUT_EXP == REPO / "research" / "experiments" / "sectorrotation_walkforward_embargo_001.md"


def test_mean_consecutive_overlap_closed_form():
    rows = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-09", "test_end": "2020-01-20"},
        {"test_start": "2020-01-21", "test_end": "2020-01-31"},
    ]
    assert mod.mean_consecutive_overlap_days(rows) == 0.5


def test_mean_consecutive_overlap_short_and_no_overlap():
    assert mod.mean_consecutive_overlap_days([]) == 0.0
    single = [{"test_start": "2020-01-01", "test_end": "2020-01-10"}]
    assert mod.mean_consecutive_overlap_days(single) == 0.0
    disjoint = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-11", "test_end": "2020-01-20"},
    ]
    boundary = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-10", "test_end": "2020-01-12"},
    ]
    assert mod.mean_consecutive_overlap_days(disjoint) == 0.0
    assert mod.mean_consecutive_overlap_days(boundary) == 0.0


def test_max_disjoint_greedy_boundary_and_empty():
    assert mod.max_disjoint([]) == 0
    rows = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-09", "test_end": "2020-01-20"},
        {"test_start": "2020-01-21", "test_end": "2020-01-31"},
    ]
    assert mod.max_disjoint(rows) == 2
    all_disjoint = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-11", "test_end": "2020-01-20"},
        {"test_start": "2020-01-21", "test_end": "2020-01-31"},
    ]
    assert mod.max_disjoint(all_disjoint) == 3
    boundary = [
        {"test_start": "2020-02-01", "test_end": "2020-02-10"},
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-10", "test_end": "2020-01-20"},
    ]
    assert mod.max_disjoint(boundary) == 2
    nested = [
        {"test_start": "2020-01-01", "test_end": "2020-01-31"},
        {"test_start": "2020-01-02", "test_end": "2020-01-03"},
        {"test_start": "2020-02-01", "test_end": "2020-02-02"},
    ]
    assert mod.max_disjoint(nested) == 2


def test_design_a_splits_delegation_contract(monkeypatch):
    seen = {}

    def fake_generate(start, end, train_years, test_months, step_months, purge_days, embargo_days):
        seen["args"] = (start, end, train_years, test_months, step_months, purge_days, embargo_days)
        return [{"sentinel": True}]

    monkeypatch.setattr(mod, "generate_walkforward_splits", fake_generate)
    cfg = {"train_years": "2", "test_months": "6.5", "purge_days": "3", "embargo_days": "5"}
    result = mod.design_a_splits("2020-01-01", "2021-01-01", cfg)
    assert result == [{"sentinel": True}]
    assert seen["args"] == ("2020-01-01", "2021-01-01", 2.0, 6.5, 12.0, 3, 5)


def test_design_b_splits_closed_form_with_purge_and_embargo():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 1, "embargo_days": 1}
    assert mod.design_b_splits("2020-01-01", "2020-01-31", cfg) == [
        {"train_start": "2020-01-01", "train_end": "2020-01-02", "test_start": "2020-01-06", "test_end": "2020-01-07"},
        {"train_start": "2020-01-09", "train_end": "2020-01-10", "test_start": "2020-01-14", "test_end": "2020-01-15"},
        {"train_start": "2020-01-17", "train_end": "2020-01-20", "test_start": "2020-01-22", "test_end": "2020-01-23"},
        {"train_start": "2020-01-27", "train_end": "2020-01-28", "test_start": "2020-01-30", "test_end": "2020-01-31"},
    ]


def test_design_b_splits_zero_purge_embargo_stride():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 0, "embargo_days": 0}
    assert mod.design_b_splits("2020-01-01", "2020-01-15", cfg) == [
        {"train_start": "2020-01-01", "train_end": "2020-01-02", "test_start": "2020-01-03", "test_end": "2020-01-06"},
        {"train_start": "2020-01-07", "train_end": "2020-01-08", "test_start": "2020-01-09", "test_end": "2020-01-10"},
    ]


def test_design_b_splits_empty_and_too_short():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 1, "embargo_days": 1}
    assert mod.design_b_splits("2020-01-10", "2020-01-01", cfg) == []
    assert mod.design_b_splits("2020-01-01", "2020-01-02", cfg) == []


# ---------------------------------------------------------------------------
# Synthetic unit tests for design_b_splits / mean_consecutive_overlap_days /
# max_disjoint edge cases (pure functions; tmp/monkeypatch only, no network,
# no canonical cache/state/data read or write)
# ---------------------------------------------------------------------------


def test_design_b_splits_stops_at_200_fold_guard():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 0, "embargo_days": 0}
    splits = mod.design_b_splits("2010-01-01", "2030-12-31", cfg)
    assert len(splits) == 200
    starts = [s["train_start"] for s in splits]
    assert starts == sorted(starts)
    assert len(set(starts)) == 200


def test_design_b_splits_train_window_larger_than_range_returns_empty():
    cfg = {"train_years": 50, "test_months": 0.1, "purge_days": 0, "embargo_days": 0}
    assert mod.design_b_splits("2020-01-01", "2020-01-31", cfg) == []


def test_design_b_splits_purge_pushes_test_beyond_range_returns_empty():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 400, "embargo_days": 0}
    assert mod.design_b_splits("2020-01-01", "2020-01-31", cfg) == []


def test_mean_consecutive_overlap_days_positive_overlap():
    rows = [
        {"test_start": "2020-01-01", "test_end": "2020-01-10"},
        {"test_start": "2020-01-05", "test_end": "2020-01-15"},
        {"test_start": "2020-01-08", "test_end": "2020-01-20"},
    ]
    assert mod.mean_consecutive_overlap_days(rows) == 6.0


def test_max_disjoint_all_overlapping_returns_one():
    rows = [
        {"test_start": "2020-01-01", "test_end": "2020-01-31"},
        {"test_start": "2020-01-05", "test_end": "2020-01-10"},
        {"test_start": "2020-01-15", "test_end": "2020-01-25"},
    ]
    assert mod.max_disjoint(rows) == 1


def test_design_a_splits_passthrough_coerces_cfg_values(monkeypatch):
    seen = {}

    def fake_generate(start, end, train_years, test_months, step_months, purge_days, embargo_days):
        seen["args"] = (train_years, test_months, step_months, purge_days, embargo_days)
        return [{"s": 1}]

    monkeypatch.setattr(mod, "generate_walkforward_splits", fake_generate)
    cfg = {"train_years": "2", "test_months": "6.5", "purge_days": "3", "embargo_days": "5"}
    assert mod.design_a_splits("2020-01-01", "2021-01-01", cfg) == [{"s": 1}]
    assert seen["args"] == (2.0, 6.5, 12.0, 3, 5)


def test_design_b_splits_no_business_days_returns_empty():
    cfg = {"train_years": 0.01, "test_months": 0.1, "purge_days": 0, "embargo_days": 0}
    assert mod.design_b_splits("2020-01-04", "2020-01-05", cfg) == []
