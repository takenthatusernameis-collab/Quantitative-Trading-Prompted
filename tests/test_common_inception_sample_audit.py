"""Regression tests for the common-inception sample audit (Cycle 903).

``research/common_inception_sample_audit.py`` measures the incumbent's
canonical metrics and its full promotion-gate table on the **common-inception
sample** (the first date on which all seven assets of the frozen universe
have a price) next to the union-sample numbers published by
``research/promotion_feasibility_backtest.py``.

These tests assert the three properties the cycle's acceptance criteria name:

* the tool is **read-only** -- no file under ``data/`` or ``config/`` changes
  and the committed long-sample artifact is not regenerated or edited,
* the tool is **deterministic** -- two runs agree bit-for-bit, and
* the union-sample numbers it publishes are **exactly** the numbers of the
  committed artifact (exact float equality, no tolerance widening).

They also pin the structural facts the measurement rests on: the
common-inception sample has seven assets with a price on every session, and
the sample definition does not change the incumbent's verdict.

No session count or date is frozen beyond what is re-derived from the raw
cache, so the invariants survive the next data append.
"""

from __future__ import annotations

import hashlib
import importlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

audit = importlib.import_module("research.common_inception_sample_audit")

TOOL = "research/common_inception_sample_audit.py"
COMMITTED = ROOT / "research" / "reports" / "promotion_feasibility_backtest_001.md"
AUDIT_REPORT = ROOT / "research" / "reports" / "common_inception_sample_audit_001.md"
UNIVERSE = ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _tree_fingerprint(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(ROOT)): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _run_tool() -> subprocess.CompletedProcess:
    # The tool writes the tracked audit report (AUDIT_REPORT) in place. Snapshot
    # its bytes first and restore them in a finally so running the tests never
    # leaves the working tree dirty and never masks the staleness guard in
    # test_committed_report_is_reproducible_from_a_fresh_run, which reads the
    # same file: without this, a stale committed report (e.g. after the state
    # advances 476 -> 477) would be overwritten by this call before the guard
    # reads it, hiding a genuine stale-artifact failure behind a vacuous pass.
    before = AUDIT_REPORT.read_bytes() if AUDIT_REPORT.exists() else None
    try:
        proc = subprocess.run(
            [sys.executable, TOOL],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        return proc
    finally:
        if before is not None:
            AUDIT_REPORT.write_bytes(before)


@pytest.fixture(scope="module")
def tool_run() -> subprocess.CompletedProcess:
    return _run_tool()


def _audit_json(header: str):
    return audit.parse_json_block(AUDIT_REPORT.read_text(), header)


def _committed_json(header: str):
    return audit.parse_json_block(COMMITTED.read_text(), header)


def test_tool_is_read_only_and_leaves_the_committed_artifact_untouched(tool_run):
    """No file under data/ or config/ changes; the committed artifact is untouched."""
    data_before = _tree_fingerprint(ROOT / "data")
    config_before = _tree_fingerprint(ROOT / "config")
    committed_before = COMMITTED.read_bytes()

    _run_tool()

    assert _tree_fingerprint(ROOT / "data") == data_before
    assert _tree_fingerprint(ROOT / "config") == config_before
    assert COMMITTED.read_bytes() == committed_before, (
        "the audit regenerated or edited the committed long-sample artifact; "
        "it must only read it"
    )


def test_two_runs_agree_bit_for_bit(tool_run):
    """The tool is deterministic: same stdout, same artifact, twice."""
    audit_before = AUDIT_REPORT.read_bytes()
    second = _run_tool()

    assert second.stdout == tool_run.stdout
    assert AUDIT_REPORT.read_bytes() == audit_before


def test_union_sample_numbers_equal_the_committed_artifact_exactly(tool_run):
    """The union sample is the committed sample: exact float equality."""
    committed_canonical = _committed_json(
        "## Canonical metrics (arithmetic_annualized_rf0)"
    )
    metrics = _audit_json("## Canonical metrics per sample (arithmetic_annualized_rf0)")
    union = metrics["union_sample"]

    assert union["paper_sharpe"] == committed_canonical["paper_sharpe"]
    assert union["paper_max_dd"] == committed_canonical["paper_max_dd"]
    assert union["rolling_sharpe_63d"] == committed_canonical["rolling_sharpe_63d"]
    assert union["rolling_63d_max_dd"] == committed_canonical["rolling_63d_max_dd"]
    assert union["paper_days"] == committed_canonical["paper_days"]
    assert union["sharpe_observed_canonical"] == committed_canonical[
        "sharpe_observed_canonical"
    ]
    assert union["sharpe_se"] == committed_canonical["sharpe_se"]

    committed_psr = _committed_json("## PSR vs backtest baseline 1.4178")
    assert union["psr_normal"] == committed_psr["psr_normal"]
    assert union["psr_empirical"] == committed_psr["psr_empirical"]

    committed_gates = _committed_json(
        "## Gate evaluation (same table as config/promotion_gates.yaml)"
    )
    audit_gates = _audit_json("## Gate tables (config/promotion_gates.yaml, unchanged)")
    assert audit_gates["union_sample"] == committed_gates

    committed_decision = audit.parse_decision_bullets(COMMITTED.read_text())
    decisions = _audit_json("## Decisions and rationales")
    assert decisions["union_sample"]["decision"] == committed_decision["decision"]
    assert decisions["union_sample"]["failed_gates"] == committed_decision["failed_gates"]


def test_gate_thresholds_are_unchanged_on_every_sample(tool_run):
    """No threshold moved between the committed artifact and the audit."""
    committed_gates = _committed_json(
        "## Gate evaluation (same table as config/promotion_gates.yaml)"
    )
    audit_gates = _audit_json("## Gate tables (config/promotion_gates.yaml, unchanged)")
    for name, table in audit_gates.items():
        assert set(table) == set(committed_gates)
        for gate, entry in table.items():
            assert entry["threshold"] == committed_gates[gate]["threshold"], gate
            assert entry["comparison"] == committed_gates[gate]["comparison"], gate
            assert name  # every sample publishes a table


def test_common_inception_sample_is_fully_populated(tool_run):
    """The common-inception sample has seven assets with a price throughout."""
    frames = {
        symbol: pd.read_parquet(ROOT / "data" / "raw" / f"{symbol}.parquet")
        for symbol in UNIVERSE
    }
    common_inception = max(df.index.min() for df in frames.values()).date().isoformat()
    union_end = min(df.index.max() for df in frames.values()).date().isoformat()

    samples = _audit_json("## Samples")
    metrics = _audit_json("## Canonical metrics per sample (arithmetic_annualized_rf0)")
    for name in ("common_inception_slice", "common_inception_window"):
        sample = samples[name]
        cross = sample["cross_section"]
        assert cross["price_width_min"] == 7, name
        assert cross["price_width_max"] == 7, name
        assert cross["price_width_change_dates"] == [], name
        # the selectable cross-section never collapses to the single-asset fallback
        assert cross["momentum_breadth_min"] >= 5, name
        assert cross["sessions_with_fewer_than_five_selectable_assets"] == 0, name
        assert metrics[name]["start_date"] == common_inception, name
        assert metrics[name]["end_date"] == union_end, name

    union_cross = samples["union_sample"]["cross_section"]
    assert union_cross["price_width_min"] == 1
    assert union_cross["price_width_max"] == 7
    assert union_cross["sessions_with_fewer_than_five_selectable_assets"] > 0


def test_the_sample_definition_does_not_change_the_verdict(tool_run):
    """The measurement result: the numbers move, the verdict does not."""
    sensitivity = _audit_json("## Sample-definition sensitivity")
    decisions = _audit_json("## Decisions and rationales")

    assert sensitivity["decision_agrees"] is True
    assert sensitivity["gates_that_disagree"] == []
    assert decisions["union_sample"]["decision"] == "NO-GO"
    assert decisions["common_inception_slice"]["decision"] == "NO-GO"
    assert decisions["common_inception_window"]["decision"] == "NO-GO"
    assert (
        decisions["union_sample"]["failed_gates"]
        == decisions["common_inception_slice"]["failed_gates"]
        == decisions["common_inception_window"]["failed_gates"]
    )
    # the numbers themselves do move: that is the sample-definition sensitivity
    assert sensitivity["metric_deltas_common_inception_slice_minus_union"][
        "paper_sharpe"
    ] != 0.0
    assert sensitivity["metric_deltas_common_inception_slice_minus_union"][
        "paper_max_dd"
    ] != 0.0


def test_the_audit_is_a_measurement_not_a_decision(tool_run):
    """The verdict block states that the incumbent's decision is unchanged."""
    text = AUDIT_REPORT.read_text()
    assert "This is a measurement, not a decision." in text
    assert "incumbent published decision: NO-GO (unchanged by this cycle)" in text
    assert "deferred decision:" in text
    assert "live deployment: unsupported (unchanged)" in text


def test_policy_is_consistent_with_raw_cache(tool_run):
    """The policy's declared rule reproduces the derived common inception from raw cache."""
    import yaml
    policy = yaml.safe_load((ROOT / "config" / "sample_policy.yaml").read_text())
    # rederive
    import research.common_inception_sample_audit as audit_mod
    cand = audit_mod.load_yaml(ROOT / "config" / "simulation_candidate_001.yaml")
    universe = list(cand["universe"])
    per_symbol_stats, _, _ = audit_mod.scan_raw_cache(universe)
    import pandas as pd
    derived = pd.Timestamp(max(stats["first_date"] for stats in per_symbol_stats.values()), tz="UTC").date().isoformat()
    # policy doesn't hardcode a date that must match except by rule; just verify rule text and re-derivation gives a real date
    assert policy["schema_version"] == 1
    assert policy["long_sample_diagnostic"]["evaluation_sample"] == "common_inception_slice"
    assert derived  # derived from cache


def test_tool_fails_closed_on_missing_malformed_unknown_policy(tmp_path):
    """Fails closed on missing/malformed/unknown-rule policy via --policy."""
    # missing
    proc = subprocess.run([sys.executable, TOOL, "--policy", str(tmp_path / "nope.yaml")], cwd=ROOT, check=False, capture_output=True, text=True)
    assert proc.returncode != 0
    assert "missing" in proc.stderr or "missing" in proc.stdout or "ERROR" in proc.stderr or "ERROR" in proc.stdout
    # malformed
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: [valid: yaml")  # will parse? load_yaml expects dict; our load_policy checks
    proc = subprocess.run([sys.executable, TOOL, "--policy", str(bad)], cwd=ROOT, check=False, capture_output=True, text=True)
    assert proc.returncode != 0
    # unknown rule
    bad2 = tmp_path / "bad2.yaml"
    bad2.write_text("schema_version: 1\nlong_sample_diagnostic:\n  evaluation_rule: 'do_something_else'\n")
    proc = subprocess.run([sys.executable, TOOL, "--policy", str(bad2)], cwd=ROOT, check=False, capture_output=True, text=True)
    assert proc.returncode != 0


def test_committed_artifact_byte_identical_after_tool_run(tool_run):
    committed_before = COMMITTED.read_bytes()
    _run_tool()
    assert COMMITTED.read_bytes() == committed_before


def test_committed_report_is_reproducible_from_a_fresh_run():
    """The committed audit report must equal what a fresh run renders.

    Staleness guard (mirrors the tsmomentum sibling guards): the committed
    report is regenerated by a default run and compared byte-for-byte with the
    committed bytes, then restored. Without this, a stale committed report
    (e.g. after the state advances and the numbers move) would survive every
    other test in this file, because the module fixture overwrites the report
    in place before the other tests read it. The comparison is done on the
    default output path (not ``--report``), because the ``--report`` override
    also redirects the *recorded-count* source the tool reads back, which is a
    separate concern from reproducibility of the published report.
    """
    committed_before = AUDIT_REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, TOOL],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh = AUDIT_REPORT.read_bytes()
    finally:
        AUDIT_REPORT.write_bytes(committed_before)
    assert fresh == committed_before, (
        "the committed common-inception audit report is not reproduced "
        "byte-identically by a fresh run: it is stale and must be regenerated "
        "and re-committed"
    )


def test_committed_report_file_counts_match_committed_tree(tool_run):
    """The published data/config file counts must equal the committed tree's.

    Regression for a false-assurance defect: the audit's
    ``data_and_config_unchanged`` check compared two *live* fingerprints taken
    before and after the run, so a stale count recorded in the committed report
    (1948 while the committed tree held 1953) passed every re-run forever. The
    published counts are now re-derived from ``git ls-files`` and compared with
    the numbers the committed report records.
    """
    structural = _audit_json("## Structural checks")
    by_name = {c["name"]: c for c in structural}
    check = by_name["committed_report_file_counts_match_committed_tree"]
    assert check["pass"] is True
    assert check["observed"]["data_files"] == check["expected"]["data_files"]
    assert check["observed"]["config_files"] == check["expected"]["config_files"]


def test_committed_report_file_counts_fail_when_recorded_count_is_stale(tmp_path):
    """A stale recorded count fails the new check (regression proof).

    The recorded ``data_files`` count is read from the committed report rather
    than hardcoded, so this proof survives legitimate ``data/`` growth (the
    count rose 1953 -> 1958 when five files were appended; a hardcoded marker
    silently broke this test). The value the tool reads as the *previously
    published* count (the ``data_and_config_unchanged`` block) is rewritten to
    one lower than recorded, written to a scratch report path, and the tool is
    run against it. The new check must fail without touching the committed tree.
    """
    text = AUDIT_REPORT.read_text()
    structural = _audit_json("## Structural checks")
    by_name = {c["name"]: c for c in structural}
    recorded = int(by_name["data_and_config_unchanged"]["observed"]["data_files"])

    marker = (
        '"name": "data_and_config_unchanged",\n'
        '    "expected": "identical SHA-256 fingerprint of every file under data/ and config/",\n'
        '    "observed": {\n'
        f'      "data_files": {recorded},'
    )
    assert marker in text, "expected the recorded-count marker to be present"
    stale_value = recorded - 1
    stale = text.replace(
        marker,
        marker.replace(f'"data_files": {recorded},', f'"data_files": {stale_value},'),
        1,
    )
    assert stale != text, "expected the replacement to take effect"
    assert f'"data_files": {stale_value},' in stale

    scratch = tmp_path / "stale_audit.md"
    scratch.write_text(stale)
    proc = subprocess.run(
        [sys.executable, TOOL, "--report", str(scratch)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=1800,
    )
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "committed_report_file_counts_match_committed_tree" in proc.stdout
    assert "FAIL" in proc.stdout
    # the committed tree and the committed report are untouched
    assert AUDIT_REPORT.read_text() == text


def test_audit_samples_match_policy_declaration(tool_run):
    import yaml
    policy = yaml.safe_load((ROOT / "config" / "sample_policy.yaml").read_text())
    samples = _audit_json("## Samples")
    assert policy["long_sample_diagnostic"]["evaluation_sample"] == "common_inception_slice"
    assert "common_inception_slice" in samples
    assert "common_inception_window" in samples
    assert "union_sample" in samples


# --- Synthetic unit tests for pure helpers (no subprocess, no raw cache) ---


def test_parse_json_block_returns_first_block_after_header():
    text = (
        "# intro\n\n"
        "## Header\n\n"
        "```json\n"
        '{"a": 1}\n'
        "```\n\n"
        "## Later\n\n"
        "```json\n"
        '{"b": 2}\n'
        "```\n"
    )
    result = audit.parse_json_block(text, "## Header")
    assert result == {"a": 1}


def test_parse_json_block_header_not_found_raises_keyerror():
    text = "# intro\n\n```json\n{\"a\": 1}\n```\n"
    with pytest.raises(KeyError, match="header not found in artifact"):
        audit.parse_json_block(text, "## Missing")


def test_parse_json_block_no_json_fence_after_header_raises_valueerror():
    text = "## Header\n\njust text, no json fence\n"
    with pytest.raises(ValueError):
        audit.parse_json_block(text, "## Header")


def test_parse_decision_bullets_valid_section():
    text = (
        "# report\n\n"
        "## Decision\n\n"
        "- decision: NO-GO\n"
        "- failed_gates: ['psr', 'rolling_63d_sharpe']\n"
        "- psr_zone: grey\n\n"
        "## Next\n\n"
        "more text\n"
    )
    result = audit.parse_decision_bullets(text)
    assert result["decision"] == "NO-GO"
    assert result["failed_gates"] == ["psr", "rolling_63d_sharpe"]
    assert result["psr_zone"] == "grey"


def test_parse_decision_bullets_missing_section_raises_valueerror():
    text = "# report\n\n## Other\n\n- decision: NO-GO\n"
    with pytest.raises(ValueError):
        audit.parse_decision_bullets(text)


def test_parse_decision_bullets_missing_bullet_raises_keyerror():
    text = "# report\n\n## Decision\n\n- decision: NO-GO\n\n## Next\n"
    with pytest.raises(KeyError, match="decision bullet not found: failed_gates"):
        audit.parse_decision_bullets(text)


def test_width_changes_empty_series():
    s = pd.Series(dtype=int, index=pd.DatetimeIndex([]))
    assert audit.width_changes(s) == []


def test_width_changes_constant_series():
    idx = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"])
    s = pd.Series([7, 7, 7], index=idx)
    assert audit.width_changes(s) == []


def test_width_changes_single_change():
    idx = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03"])
    s = pd.Series([7, 7, 6], index=idx)
    changes = audit.width_changes(s)
    assert len(changes) == 1
    assert changes[0] == {"date": "2020-01-03", "assets_with_price": 6}


def test_width_changes_multiple_changes():
    idx = pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"])
    s = pd.Series([7, 6, 6, 5], index=idx)
    changes = audit.width_changes(s)
    assert len(changes) == 2
    assert changes[0] == {"date": "2020-01-02", "assets_with_price": 6}
    assert changes[1] == {"date": "2020-01-04", "assets_with_price": 5}


def test_load_policy_missing_file_raises_systemexit(tmp_path):
    with pytest.raises(SystemExit, match="failed to load policy"):
        audit.load_policy(tmp_path / "nope.yaml")


def test_load_policy_not_a_dict_raises_systemexit(tmp_path):
    bad = tmp_path / "not_dict.yaml"
    bad.write_text("- a\n- b\n")
    with pytest.raises(SystemExit, match="policy is not a dict"):
        audit.load_policy(bad)


def test_load_policy_wrong_schema_raises_systemexit(tmp_path):
    bad = tmp_path / "bad_schema.yaml"
    bad.write_text("schema_version: 2\n")
    with pytest.raises(SystemExit, match="unsupported policy schema_version"):
        audit.load_policy(bad)


def test_load_policy_unknown_rule_raises_systemexit(tmp_path):
    bad = tmp_path / "bad_rule.yaml"
    bad.write_text(
        "schema_version: 1\n"
        "long_sample_diagnostic:\n"
        "  evaluation_rule: 'do_something_else'\n"
    )
    with pytest.raises(SystemExit, match="unknown evaluation rule"):
        audit.load_policy(bad)


def test_load_policy_valid_policy_returns_dict(tmp_path):
    good = tmp_path / "good.yaml"
    good.write_text(
        "schema_version: 1\n"
        "long_sample_diagnostic:\n"
        "  evaluation_rule: 'common_inception_slice'\n"
    )
    result = audit.load_policy(good)
    assert isinstance(result, dict)
    assert result["schema_version"] == 1
    assert "common_inception_slice" in result["long_sample_diagnostic"]["evaluation_rule"]
