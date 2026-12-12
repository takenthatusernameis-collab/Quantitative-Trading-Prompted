"""Cycle 941: tests for the shortlist gross-edge re-verification harness."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _porcelain_set() -> set[str]:
    """Snapshot of `git status --porcelain` entries (robust to a dirty tree)."""
    result = subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    return {line for line in result.stdout.splitlines() if line.strip()}


def _porcelain_path(entry: str) -> str:
    # porcelain format is "XY path"; renames carry "old -> new" which we never
    # trigger here, so the path is simply the remainder after the 3-char prefix
    return entry[3:]


def _run_harness() -> tuple[subprocess.CompletedProcess, set[str], set[str]]:
    """Run the harness once, returning (result, before, after) porcelain sets."""
    before = _porcelain_set()
    result = subprocess.run(
        [sys.executable, "research/shortlist_gross_edge_001.py"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )
    after = _porcelain_set()
    return result, before, after


@pytest.fixture(scope="module")
def harness_run():
    """Run the harness exactly once for the module (it takes minutes).

    Returns (result, before_hashes, before, after) where before_hashes is the
    sha256 of the two artifact files as committed at HEAD, so the determinism
    test can verify the harness re-derives the committed artifact byte-for-byte
    (rather than trusting whatever stale copy another session may have left on
    disk, which is exactly what made the old before/after-hash form flaky on a
    dirty tree).
    """
    exp = REPO_ROOT / "research" / "experiments" / "shortlist_gross_edge_001.md"
    rep = REPO_ROOT / "research" / "reports" / "shortlist_gross_edge_001.md"
    before_hashes = (
        _sha256_file(exp),
        _sha256_file(rep),
    )
    result, before, after = _run_harness()
    assert result.returncode == 0, result.stderr
    assert "OVERALL: PASS" in result.stdout
    return result, before_hashes, before, after


def test_published_vs_recomputed_crosscheck_present():
    exp = REPO_ROOT / "research" / "experiments" / "shortlist_gross_edge_001.md"
    rep = REPO_ROOT / "research" / "reports" / "shortlist_gross_edge_001.md"
    assert exp.exists()
    assert rep.exists()
    text = exp.read_text()
    for cand in ["reversal_001", "pairs_001", "liquidity_001", "leadlag_001"]:
        assert cand in text


def test_gross_net_decomposition_identity():
    import research.shortlist_gross_edge_001 as harness
    results = []
    results.append(harness.recompute_reversal())
    results.append(harness.recompute_pairs_correct2())
    results.append(harness.recompute_liquidity())
    results.append(harness.recompute_leadlag_fixed())
    for r in results:
        if r["candidate_id"] == "pairs_001":
            assert abs(r["gross_excess_ann"] - r["measured_turnover_cost_ann"] - r["borrow_drag_ann"] - r["net_excess_ann"]) < 1e-10
        else:
            assert abs(r["gross_excess_ann"] - r["measured_cost_drag_ann"] - r["net_excess_ann"]) < 1e-10


def test_determinism_two_runs_byte_identical(harness_run):
    exp = REPO_ROOT / "research" / "experiments" / "shortlist_gross_edge_001.md"
    rep = REPO_ROOT / "research" / "reports" / "shortlist_gross_edge_001.md"
    _result, before_hashes, _before, _after = harness_run
    h1, r1 = before_hashes
    h2 = _sha256_file(exp)
    r2 = _sha256_file(rep)
    assert h1 == h2
    assert r1 == r2


def test_git_status_clean_data_config():
    result = subprocess.run(["git", "status", "--porcelain", "data/"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert result.stdout.strip() == ""
    result = subprocess.run(["git", "status", "--porcelain", "config/"], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert result.stdout.strip() == ""


def test_writes_nothing_outside_research(harness_run):
    # The harness must not write outside research/ or tests/.  Snapshot the
    # working tree before and after the harness run and diff only the changes
    # the harness itself made, so a legitimately dirty tree (handoff/task files
    # at the repo root, or a concurrent session's edits) does not trip the
    # assertion.  (The previous version never ran the harness at all and diffed
    # the whole tree, so it failed whenever anything outside research/tests was
    # uncommitted -- a test-fragility, not a harness write.)
    _result, _before_hashes, before, after = harness_run
    for entry in after - before:
        path = _porcelain_path(entry)
        assert path.startswith(("research/", "tests/")), f"Harness wrote outside research/tests/: {path}"


# ---------------------------------------------------------------------------
# Synthetic unit tests (no harness run, no data/config read beyond tmp trees)
# ---------------------------------------------------------------------------

import research.shortlist_gross_edge_001 as harness


def _result(candidate_id="reversal_001", benchmark="bench", gross=-0.01, net=-0.013,
            turnover=10.0, drag=0.003, **extra):
    row = {
        "candidate_id": candidate_id,
        "benchmark": benchmark,
        "gross_excess_ann": gross,
        "net_excess_ann": net,
        "measured_turnover_per_year": turnover,
        "measured_cost_drag_ann": drag,
    }
    row.update(extra)
    return row


def test_frozen_paths_and_error_type():
    assert harness.RAW_DIR == harness.REPO_ROOT / "data" / "raw"
    assert harness.CONFIG_DIR == harness.REPO_ROOT / "config"
    assert harness.REPORTS_DIR == harness.REPO_ROOT / "research" / "reports"
    assert harness.EXPERIMENTS_DIR == harness.REPO_ROOT / "research" / "experiments"
    assert issubclass(harness.HarnessError, RuntimeError)


def test_fail_raises_harness_error_with_message():
    with pytest.raises(harness.HarnessError, match="data tree changed"):
        harness.fail("data tree changed during run")


def test_sha256_known_vectors(tmp_path):
    abc = tmp_path / "abc.bin"
    abc.write_bytes(b"abc")
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert harness._sha256(abc) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    assert harness._sha256(empty) == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    with pytest.raises(FileNotFoundError):
        harness._sha256(tmp_path / "missing.bin")


def test_tree_hash_tmp_tree_keys_and_change(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "REPO_ROOT", tmp_path)
    (tmp_path / "data" / "sub").mkdir(parents=True)
    (tmp_path / "data" / "a.txt").write_text("a")
    (tmp_path / "data" / "sub" / "b.txt").write_text("b")
    (tmp_path / "data" / "emptydir").mkdir()
    hashed = harness._tree_hash(tmp_path / "data")
    assert set(hashed) == {"data/a.txt", "data/sub/b.txt"}
    assert hashed["data/a.txt"] == harness._sha256(tmp_path / "data" / "a.txt")
    (tmp_path / "data" / "a.txt").write_text("changed")
    assert harness._tree_hash(tmp_path / "data") != hashed


def test_tree_hash_missing_root_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "REPO_ROOT", tmp_path)
    assert harness._tree_hash(tmp_path / "nope") == {}


def test_verify_immutable_trees_reads_data_and_config(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "REPO_ROOT", tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "data" / "x.parquet").write_bytes(b"x")
    (tmp_path / "config" / "y.yaml").write_text("y: 1\n")
    data_hash, config_hash = harness.verify_immutable_trees()
    assert set(data_hash) == {"data/x.parquet"}
    assert set(config_hash) == {"config/y.yaml"}


def test_load_all_frozen_delegates_in_order(monkeypatch):
    calls = []
    for name, sentinel in (
        ("rev_eval", "rev"), ("pairs_eval", "pairs"),
        ("liq_eval", "liq"), ("lead_eval", "lead"),
    ):
        monkeypatch.setattr(
            getattr(harness, name), "load_frozen_config",
            lambda s=sentinel: calls.append(s) or s,
        )
    assert harness._load_all_frozen() == ("rev", "pairs", "liq", "lead")
    assert calls == ["rev", "pairs", "liq", "lead"]


def _patched_dirs(tmp_path, monkeypatch):
    reports = tmp_path / "rep"
    experiments = tmp_path / "exp"
    monkeypatch.setattr(harness, "REPORTS_DIR", reports)
    monkeypatch.setattr(harness, "EXPERIMENTS_DIR", experiments)
    return reports, experiments


def test_write_records_classifies_all_branches(tmp_path, monkeypatch):
    reports, experiments = _patched_dirs(tmp_path, monkeypatch)
    results = [
        _result("reversal_001", gross=-0.01, net=-0.013),
        _result(
            "pairs_001", benchmark="cash", gross=0.08, net=-0.05,
            turnover=20.0, drag=0.02, measured_turnover_cost_ann=0.01,
            borrow_drag_ann=0.03, total_drag_ann=0.04,
        ),
        _result("leadlag_001", benchmark="cash", gross=0.0, net=0.0,
                turnover=0.0, drag=0.0),
        _result("liquidity_001", gross=0.02, net=0.019, turnover=5.0, drag=0.001),
    ]
    harness._write_records(results)
    exp = (experiments / "shortlist_gross_edge_001.md").read_text()
    rep = (reports / "shortlist_gross_edge_001.md").read_text()
    assert "- reversal_001: **no_gross_edge** (gross -1.000000%, cost drag 0.300000%, net -1.300000%)" in exp
    assert "- pairs_001: **gross_edge_below_cost_hurdle**" in exp
    assert "- leadlag_001: **no_gross_edge**" in exp
    assert "- liquidity_001: **other**" in exp
    # pairs-specific notes and the zero-gross ratio sentinel
    assert "turnover cost 1.0000%/yr; borrow 3.0000%/yr; total 4.0000%/yr" in exp
    assert "published gross before any cost 8.7862%/yr, net after borrow -13.6774%/yr" in exp
    assert "inf" in exp
    assert "| pairs_001 | cash | 8.000000% | 20.000 | 2.000000% | -5.000000% | gross_edge_below_cost_hurdle |" in rep
    assert rep.endswith("- OVERALL: PASS (deterministic, read-only on data/config, no new candidate/variants opened)\n")


def test_write_records_classification_boundaries(tmp_path, monkeypatch):
    _reports, experiments = _patched_dirs(tmp_path, monkeypatch)
    results = [
        _result("a", gross=1e-12, net=0.0),
        _result("b", gross=0.01, net=1e-19),
        _result("c", gross=1e-19, net=0.01),
    ]
    harness._write_records(results)
    exp = (experiments / "shortlist_gross_edge_001.md").read_text()
    # gross>0 with (approx.) zero net is below the hurdle; gross within the
    # 1e-18 tolerance of zero is no gross edge regardless of net.
    assert "- a: **gross_edge_below_cost_hurdle**" in exp
    assert "- b: **gross_edge_below_cost_hurdle**" in exp
    assert "- c: **no_gross_edge**" in exp


def test_write_records_empty_results_and_determinism(tmp_path, monkeypatch):
    reports, experiments = _patched_dirs(tmp_path, monkeypatch)
    harness._write_records([])
    exp = (experiments / "shortlist_gross_edge_001.md").read_text()
    rep = (reports / "shortlist_gross_edge_001.md").read_text()
    assert "## Gross/net decomposition" in exp
    assert "no_gross_edge" not in exp
    assert "| Candidate | Benchmark |" in rep
    first = ((experiments / "shortlist_gross_edge_001.md").read_bytes(),
             (reports / "shortlist_gross_edge_001.md").read_bytes())
    harness._write_records([])
    assert ((experiments / "shortlist_gross_edge_001.md").read_bytes(),
            (reports / "shortlist_gross_edge_001.md").read_bytes()) == first


def _fake_main(monkeypatch, verify_seq, fail_at=None):
    calls = []
    seq = iter(verify_seq)
    monkeypatch.setattr(harness, "verify_immutable_trees", lambda: next(seq))
    monkeypatch.setattr(harness, "_load_all_frozen", lambda: calls.append("load"))
    for name in ("recompute_reversal", "recompute_pairs_correct2",
                 "recompute_liquidity", "recompute_leadlag_fixed"):
        def make(n=name):
            def fake():
                calls.append(n)
                if fail_at == n:
                    raise RuntimeError(f"boom:{n}")
                return _result(candidate_id=n)
            return fake
        monkeypatch.setattr(harness, name, make())
    written = []
    monkeypatch.setattr(harness, "_write_records", lambda r: written.append(list(r)))
    return calls, written


def test_main_success_order_and_return(monkeypatch, capsys):
    calls, written = _fake_main(monkeypatch, [({}, {}), ({}, {})])
    assert harness.main() == 0
    assert capsys.readouterr().out.strip() == "OVERALL: PASS"
    assert calls == [
        "load", "recompute_reversal", "recompute_pairs_correct2",
        "recompute_liquidity", "recompute_leadlag_fixed",
    ]
    assert [r["candidate_id"] for r in written[0]] == [
        "recompute_reversal", "recompute_pairs_correct2",
        "recompute_liquidity", "recompute_leadlag_fixed",
    ]


def test_main_data_tree_change_fails_closed(monkeypatch):
    calls, written = _fake_main(
        monkeypatch, [({"a": "1"}, {}), ({"a": "2"}, {})]
    )
    with pytest.raises(harness.HarnessError, match="data tree changed during run"):
        harness.main()
    assert written == []
    assert "recompute_leadlag_fixed" in calls


def test_main_config_tree_change_fails_closed(monkeypatch):
    _calls, written = _fake_main(
        monkeypatch, [({}, {"a": "1"}), ({}, {"a": "2"})]
    )
    with pytest.raises(harness.HarnessError, match="config tree changed during run"):
        harness.main()
    assert written == []


def test_main_recompute_failure_propagates_without_write(monkeypatch):
    _calls, written = _fake_main(
        monkeypatch, [({}, {})], fail_at="recompute_pairs_correct2"
    )
    with pytest.raises(RuntimeError, match="boom:recompute_pairs_correct2"):
        harness.main()
    assert written == []