"""Tests for the paper-record vs committed raw-cache coverage audit.

The audit is read-only and must stay honest about the two failure modes that
matter for the research contract:

* a coverage gap must be *reported*, not silently absorbed (a stale raw cache
  must not look like full reproducibility);
* an internally inconsistent state (parallel arrays disagreeing, or a stored
  Sharpe that does not reproduce) must fail closed rather than print a
  reassuring summary.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research import paper_record_raw_coverage_audit as audit_mod

AUDIT_REPORT = REPO / "research" / "reports" / "paper_record_raw_coverage_001.md"

SYMBOLS = ["SPY", "QQQ"]
DATES = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-09-01", periods=30)]
RETURNS = [0.001 * ((i % 7) - 3) for i in range(len(DATES))]


def _write_raw(raw_dir: Path, symbols, dates, lag_symbol: str | None = None) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for sym in symbols:
        idx = dates[:-1] if sym == lag_symbol else dates
        df = pd.DataFrame(
            {"Close": np.linspace(100.0, 101.0, len(idx))},
            index=pd.to_datetime(idx, utc=True),
        )
        df.to_parquet(raw_dir / f"{sym}.parquet")


def _write_config(path: Path, symbols) -> None:
    path.write_text(yaml.safe_dump({"universe": list(symbols)}))


def _write_state(path: Path, dates, returns, stored_sharpe: float | None = None) -> None:
    last = dates[-1]
    state = {
        "cumulative_dates": list(dates),
        "cumulative_returns": list(returns),
        "cumulative_pnl": list(returns),
        "run_history": [{"date": d} for d in dates],
        "last_run_date": last,
        "rolling_sharpe_63d": stored_sharpe
        if stored_sharpe is not None
        else float(audit_mod.rolling_sharpe_at(np.asarray(returns, dtype=float))),
    }
    path.write_text(yaml.safe_dump(state))


def _fixture(tmp_path: Path, **kwargs):
    raw_dir = tmp_path / "raw"
    config = tmp_path / "config.yaml"
    state = tmp_path / "state.yaml"
    _write_raw(raw_dir, kwargs.get("symbols", SYMBOLS), kwargs.get("raw_dates", DATES),
               kwargs.get("lag_symbol"))
    _write_config(config, kwargs.get("symbols", SYMBOLS))
    _write_state(state, kwargs.get("dates", DATES), kwargs.get("returns", RETURNS),
                 kwargs.get("stored_sharpe"))
    return state, config, raw_dir


def test_coverage_end_is_minimum_across_universe(tmp_path):
    """One lagging symbol must lower coverage; it must not be averaged away."""
    state, config, raw_dir = _fixture(tmp_path, symbols=["SPY", "QQQ"], lag_symbol="QQQ")
    result = audit_mod.audit(state, config, raw_dir)
    assert result["coverage_end"] == DATES[-2]
    assert result["per_symbol_last_date"] == {"SPY": DATES[-1], "QQQ": DATES[-2]}
    assert result["n_unverified"] == 1
    assert result["unverified_sessions"] == [DATES[-1]]


def test_fully_covered_record_reports_zero_unverified(tmp_path):
    state, config, raw_dir = _fixture(tmp_path)
    result = audit_mod.audit(state, config, raw_dir)
    assert result["coverage_end"] == DATES[-1]
    assert result["n_covered"] == len(DATES)
    assert result["n_unverified"] == 0
    assert result["unverified_sessions"] == []


def test_split_coverage_is_inclusive_of_coverage_end():
    covered, unverified = audit_mod.split_coverage(DATES, DATES[2])
    assert covered == DATES[:3]
    assert unverified == DATES[3:]


def test_rolling_sharpe_reproduces_live_formula():
    returns = np.linspace(-0.01, 0.01, 40)
    expected = audit_mod.annualized_sharpe(returns[-63:])
    assert audit_mod.rolling_sharpe_at(returns) == pytest.approx(expected)


def test_rolling_sharpe_uses_last_63_sessions_only():
    rng = np.random.default_rng(0)
    returns = rng.normal(0.0, 0.01, 200)
    tail = audit_mod.rolling_sharpe_at(returns)
    explicit = audit_mod.annualized_sharpe(returns[-63:])
    assert tail == pytest.approx(explicit)
    assert tail != pytest.approx(audit_mod.annualized_sharpe(returns))


def test_covered_only_sharpe_uses_truncated_series(tmp_path):
    dates = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-09-01", periods=40)]
    returns = np.linspace(-0.01, 0.01, 40)
    state, config, raw_dir = _fixture(
        tmp_path,
        dates=dates,
        returns=[float(r) for r in returns],
        raw_dates=dates[:37],
    )
    result = audit_mod.audit(state, config, raw_dir)
    assert result["n_unverified"] == 3
    assert result["covered_only_rolling_sharpe_63d"] == pytest.approx(
        audit_mod.rolling_sharpe_at(returns[:37])
    )


def test_missing_symbol_fails_closed(tmp_path):
    state, config, raw_dir = _fixture(tmp_path)
    (raw_dir / "QQQ.parquet").unlink()
    with pytest.raises(FileNotFoundError):
        audit_mod.audit(state, config, raw_dir)


def test_parallel_array_mismatch_fails_closed(tmp_path):
    state, config, raw_dir = _fixture(tmp_path)
    payload = yaml.safe_load(state.read_text())
    payload["run_history"] = payload["run_history"][:-1]
    state.write_text(yaml.safe_dump(payload))
    with pytest.raises(ValueError, match="run_history"):
        audit_mod.audit(state, config, raw_dir)


def test_stored_sharpe_mismatch_returns_exit_1(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, stored_sharpe=-9.0)
    assert audit_mod.main(
        ["--state", str(state), "--config", str(config), "--raw-dir", str(raw_dir),
         "--report", str(tmp_path / "report.md")]
    ) == 1


def test_main_writes_report_and_returns_0_for_gap(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    report = tmp_path / "out" / "report.md"
    rc = audit_mod.main(
        ["--state", str(state), "--config", str(config), "--raw-dir", str(raw_dir),
         "--report", str(report)]
    )
    assert rc == 0
    text = report.read_text()
    assert DATES[-1] in text
    assert "not" in text and "re-derivable" in text


def test_missing_state_returns_exit_2(tmp_path):
    _, config, raw_dir = _fixture(tmp_path)
    rc = audit_mod.main(
        ["--state", str(tmp_path / "absent.yaml"), "--config", str(config),
         "--raw-dir", str(raw_dir), "--report", str(tmp_path / "r.md")]
    )
    assert rc == 2


def test_audit_is_read_only_on_committed_inputs():
    """The real committed state and cache must be byte-identical after the audit."""
    state = REPO / "data" / "processed" / "paper_trading_state.yaml"
    raw_files = sorted((REPO / "data" / "raw").glob("*.parquet"))
    assert state.exists() and raw_files

    def digest() -> str:
        h = hashlib.sha256()
        h.update(state.read_bytes())
        for p in raw_files:
            h.update(p.name.encode())
            h.update(p.read_bytes())
        return h.hexdigest()

    before = digest()
    result = audit_mod.audit(
        state, REPO / "config" / "simulation_candidate_001.yaml", REPO / "data" / "raw"
    )
    assert digest() == before
    assert result["n_sessions"] > 0
    assert result["reproduced_ok"] is True


def test_committed_report_is_reproducible_from_a_fresh_run():
    """The committed coverage report must equal what a fresh default run renders.

    Staleness guard (mirrors the common-inception and candidate_shortlist
    sibling guards): the committed ``paper_record_raw_coverage_001.md`` embeds
    data-driven cells (coverage end, per-symbol last session, unverified/
    attested session lists, reproduced Sharpe) that go stale whenever the state
    advances without the report being regenerated. No other test in this file
    compares the committed bytes with a fresh render -- the read-only test only
    checks the committed *inputs* are untouched, and the ``main`` tests write to
    a ``tmp_path`` report -- so a stale committed report would survive every
    test. The default run rewrites the report in place; it is snapshotted and
    restored so the tree is left byte-identical.
    """
    committed = AUDIT_REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, "research/paper_record_raw_coverage_audit.py"],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh = AUDIT_REPORT.read_bytes()
    finally:
        AUDIT_REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed paper_record_raw_coverage report is not reproduced "
        "byte-identically by a fresh default run: it is stale and must be "
        "regenerated and re-committed"
    )


def _valid_digest(session: str, symbols=SYMBOLS) -> dict:
    prev = (pd.Timestamp(session) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    return {
        "schema_version": 1,
        "session": session,
        "previous_session": prev,
        "universe": list(symbols),
        "prices": {
            sym: {"close": 100.0, "previous_close": 99.0} for sym in symbols
        },
        "slice": {"rows": 2, "columns": 5, "sha256": "a" * 64},
    }


def _write_digest(paper_dir: Path, payload, session: str) -> Path:
    path = audit_mod.digest_path(paper_dir, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(text)
    return path


def test_module_constants_and_paths_pinned():
    assert audit_mod.DEFAULT_WINDOW == 63
    assert audit_mod.DEFAULT_MIN_PERIODS == 20
    assert audit_mod.DEFAULT_SHARPE_THRESHOLD == 0.5
    assert audit_mod.DIGEST_SCHEMA_VERSION == 1
    assert audit_mod.DIGEST_PREFIX == "provider_digest_"
    assert audit_mod.HEX_CHARS == set("0123456789abcdef")
    assert audit_mod.STATE_PATH.name == "paper_trading_state.yaml"
    assert audit_mod.REPORT_PATH.name == "paper_record_raw_coverage_001.md"


def test_normalize_index_tz_aware_converts_and_strips_time():
    import datetime as dt

    idx = pd.DatetimeIndex(
        ["2026-01-01 20:00"],
        tz=dt.timezone(dt.timedelta(hours=-5), "US/Eastern"),
    )
    out = audit_mod._normalize_index(idx)
    # 20:00 EST == 01:00 UTC next day, then time is stripped.
    assert list(out.strftime("%Y-%m-%d")) == ["2026-01-02"]
    assert out.tz is None


def test_normalize_index_naive_preserves_order_and_strips_time():
    idx = pd.Index(["2026-01-02 12:00", "2026-01-01 09:30"])
    out = audit_mod._normalize_index(idx)
    assert list(out.strftime("%Y-%m-%d")) == ["2026-01-02", "2026-01-01"]


def test_universe_from_config_coerces_symbols(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(yaml.safe_dump({"universe": [123, "SPY"]}))
    assert audit_mod.universe_from_config(cfg) == ["123", "SPY"]


def test_universe_from_config_empty_or_missing_fails_closed(tmp_path):
    for payload in ({}, {"universe": []}, {"universe": None}):
        cfg = tmp_path / "config.yaml"
        cfg.write_text(yaml.safe_dump(payload))
        with pytest.raises(ValueError, match="no universe defined"):
            audit_mod.universe_from_config(cfg)


def test_symbol_last_date_empty_and_unsorted_max(tmp_path):
    empty = tmp_path / "EMPTY.parquet"
    pd.DataFrame({"Close": pd.Series([], dtype=float)}).to_parquet(empty)
    assert audit_mod.symbol_last_date(empty) is None
    unsorted = tmp_path / "SPY.parquet"
    idx = pd.to_datetime(["2026-01-03", "2026-01-01", "2026-01-02"], utc=True)
    pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=idx).to_parquet(unsorted)
    assert audit_mod.symbol_last_date(unsorted) == "2026-01-03"


def test_raw_coverage_end_missing_and_empty_sorted_fatal(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    # SPY missing entirely, QQQ present but empty: both reported, sorted.
    pd.DataFrame({"Close": pd.Series([], dtype=float)}).to_parquet(
        raw_dir / "QQQ.parquet"
    )
    with pytest.raises(FileNotFoundError, match="QQQ, SPY"):
        audit_mod.raw_coverage_end(raw_dir, ["SPY", "QQQ"])


def test_record_series_truncates_dates_and_allows_absent_optionals():
    state = {
        "cumulative_dates": [pd.Timestamp("2026-01-01 12:00"), "2026-01-02T09:00"],
        "cumulative_returns": [0.1, 0.2],
    }
    dates, returns = audit_mod.record_series(state)
    assert dates == ["2026-01-01", "2026-01-02"]
    assert returns.tolist() == [0.1, 0.2]


def test_record_series_length_mismatches_fail_closed():
    base = {
        "cumulative_dates": ["2026-01-01", "2026-01-02"],
        "cumulative_returns": [0.1],
        "cumulative_pnl": [0.1, 0.2],
        "run_history": [],
    }
    with pytest.raises(ValueError, match="2 dates vs 1 cumulative_returns"):
        audit_mod.record_series(base)
    base["cumulative_returns"] = [0.1, 0.2]
    with pytest.raises(ValueError, match="run_history has 0 entries"):
        audit_mod.record_series(base)
    base["run_history"] = [{}, {}]
    base["cumulative_pnl"] = [0.1]
    with pytest.raises(ValueError, match="cumulative_pnl has 1 entries"):
        audit_mod.record_series(base)


def test_split_coverage_empty_all_covered_all_unverified():
    assert audit_mod.split_coverage([], "2026-01-01") == ([], [])
    assert audit_mod.split_coverage(DATES, DATES[-1]) == (DATES, [])
    assert audit_mod.split_coverage(DATES, "2026-01-01") == ([], DATES)


def test_rolling_sharpe_at_below_min_periods_and_custom_window():
    assert np.isnan(audit_mod.rolling_sharpe_at(np.array([])))
    assert np.isnan(audit_mod.rolling_sharpe_at(np.array([0.01] * 19)))
    rng = np.random.default_rng(0)
    series = rng.normal(0.0, 0.01, 20)
    assert np.isfinite(audit_mod.rolling_sharpe_at(series))
    custom = audit_mod.rolling_sharpe_at(
        np.array([0.01, 0.02, 0.03]), window=2, min_periods=2
    )
    assert custom == pytest.approx(audit_mod.annualized_sharpe(np.array([0.02, 0.03])))


def test_annualized_sharpe_reexport_degenerate_series():
    assert audit_mod.annualized_sharpe(np.array([0.01] * 63)) == 0.0
    assert audit_mod.annualized_sharpe(np.array([])) == 0.0
    assert audit_mod.rolling_sharpe_at(np.array([0.01] * 63)) == 0.0


def test_digest_path_format():
    path = audit_mod.digest_path(Path("/tmp/paper"), "2026-09-30")
    assert path == Path("/tmp/paper/provider_digest_20260930.json")


def test_finite_positive_truth_table():
    cases = [
        (True, False), (False, False), (1, True), (1.5, True), (0, False),
        (-1.0, False), (float("nan"), False), (float("inf"), False),
        ("1.0", False), (None, False),
    ]
    for value, expected in cases:
        assert audit_mod._finite_positive(value) is expected, value


def test_digest_issues_non_dict_and_header_mismatches():
    assert audit_mod.digest_issues([1, 2], "2026-09-30", SYMBOLS) == [
        "payload is not a JSON object"
    ]
    payload = _valid_digest("2026-09-30")
    payload["schema_version"] = 2
    payload["session"] = "2026-09-29"
    payload["universe"] = ["SPY"]
    payload["previous_session"] = "2026-09-30"
    issues = audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS)
    assert any("schema_version 2 != 1" in i for i in issues)
    assert any("session '2026-09-29'" in i for i in issues)
    assert any("universe does not match" in i for i in issues)
    assert any("previous_session '2026-09-30' is not before" in i for i in issues)


def test_digest_issues_prices_block_branches():
    payload = _valid_digest("2026-09-30")
    del payload["prices"]
    assert audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS) == [
        "prices block missing"
    ]
    payload = _valid_digest("2026-09-30")
    payload["prices"] = {
        "QQQ": {"close": -1.0, "previous_close": 0.0},
        "EXTRA": {"close": 5.0},
    }
    issues = audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS)
    assert any("prices['SPY'] missing" in i for i in issues)
    assert any("prices['QQQ'].close" in i for i in issues)
    assert any("prices['QQQ'].previous_close" in i for i in issues)
    assert any("outside the universe: ['EXTRA']" in i for i in issues)


def test_digest_issues_slice_block_branches():
    payload = _valid_digest("2026-09-30")
    payload["slice"] = {"rows": True, "columns": 0, "sha256": "ABC"}
    issues = audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS)
    assert "slice.rows is not a positive integer" in issues
    assert "slice.columns is not a positive integer" in issues
    assert "slice.sha256 is not a lowercase 64-char hex digest" in issues
    payload["slice"] = {"rows": "2", "columns": 2.0, "sha256": "A" * 64}
    issues = audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS)
    assert "slice.rows is not a positive integer" in issues
    assert "slice.columns is not a positive integer" in issues
    assert "slice.sha256 is not a lowercase 64-char hex digest" in issues


def test_digest_issues_valid_payload_and_optional_fields_absent():
    assert audit_mod.digest_issues(
        _valid_digest("2026-09-30"), "2026-09-30", SYMBOLS
    ) == []
    payload = _valid_digest("2026-09-30")
    del payload["previous_session"]
    for entry in payload["prices"].values():
        del entry["previous_close"]
    assert audit_mod.digest_issues(payload, "2026-09-30", SYMBOLS) == []


def test_attest_unverified_skip_valid_invalid_and_unreadable(tmp_path):
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    missing, valid, bad_json, bad_payload = DATES[0], DATES[1], DATES[2], DATES[3]
    _write_digest(paper_dir, _valid_digest(valid), valid)
    _write_digest(paper_dir, "{not json", bad_json)
    bad = _valid_digest(bad_payload)
    bad["schema_version"] = 99
    _write_digest(paper_dir, bad, bad_payload)
    attested, problems = audit_mod.attest_unverified(
        [missing, valid, bad_json, bad_payload], paper_dir, SYMBOLS
    )
    assert attested == [valid]
    assert set(problems) == {
        audit_mod.digest_path(paper_dir, bad_json).name,
        audit_mod.digest_path(paper_dir, bad_payload).name,
    }
    assert problems[audit_mod.digest_path(paper_dir, bad_json).name][0].startswith(
        "unreadable JSON:"
    )
    assert any(
        "schema_version 99" in i
        for i in problems[audit_mod.digest_path(paper_dir, bad_payload).name]
    )


def test_required_digest_issues_missing_unreadable_valid(tmp_path):
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    missing = audit_mod.required_digest_issues("2026-09-30", paper_dir, SYMBOLS)
    assert missing == [
        (
            "missing provider digest provider_digest_20260930.json "
            "for extended session 2026-09-30"
        )
    ]
    _write_digest(paper_dir, "{bad", "2026-09-30")
    unreadable = audit_mod.required_digest_issues("2026-09-30", paper_dir, SYMBOLS)
    assert unreadable[0].startswith("unreadable provider digest")
    _write_digest(paper_dir, _valid_digest("2026-09-30"), "2026-09-30")
    assert audit_mod.required_digest_issues("2026-09-30", paper_dir, SYMBOLS) == []


def test_audit_no_covered_session_fails_closed(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, raw_dates=["2026-08-31"])
    with pytest.raises(ValueError, match="no record session on/before coverage end"):
        audit_mod.audit(state, config, raw_dir)


def test_audit_malformed_digest_fails_closed(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    paper_dir = tmp_path / "paper_trading"
    bad = _valid_digest(DATES[-1])
    bad["slice"]["sha256"] = "xyz"
    _write_digest(paper_dir, bad, DATES[-1])
    with pytest.raises(ValueError, match="malformed provider digest"):
        audit_mod.audit(state, config, raw_dir)


def test_audit_require_digest_for_unchanged_and_missing_last_run(tmp_path):
    state, config, raw_dir = _fixture(tmp_path)
    result = audit_mod.audit(
        state, config, raw_dir, require_digest_for=DATES[-1]
    )
    assert result["extended_session"] is None
    payload = yaml.safe_load(state.read_text())
    del payload["last_run_date"]
    state.write_text(yaml.safe_dump(payload))
    result = audit_mod.audit(
        state, config, raw_dir, require_digest_for="2026-09-01"
    )
    assert result["extended_session"] is None
    assert result["stored_last_run_date"] == "None"


def test_audit_require_digest_for_extended_valid_and_missing(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    paper_dir = tmp_path / "paper_trading"
    with pytest.raises(ValueError, match="extended session has no valid provider digest"):
        audit_mod.audit(state, config, raw_dir, require_digest_for=DATES[0])
    _write_digest(paper_dir, _valid_digest(DATES[-1]), DATES[-1])
    result = audit_mod.audit(
        state, config, raw_dir, require_digest_for=DATES[0]
    )
    assert result["extended_session"] == DATES[-1]
    assert result["attested_sessions"] == [DATES[-1]]
    assert result["n_attested"] == 1


def test_default_run_attributes_last_attested_extension(tmp_path):
    """A default read-only run must not erase the last real extension."""
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    _write_digest(tmp_path / "paper_trading", _valid_digest(DATES[-1]), DATES[-1])
    result = audit_mod.audit(state, config, raw_dir)
    assert result["extended_session"] == DATES[-1]
    text = audit_mod.render_report(result)
    assert (
        f"Last attested extension: extended `{DATES[-1]}` "
        "and required digest is valid"
    ) in text
    assert "This cycle's extension" not in text


def test_default_run_does_not_claim_extension_without_valid_digest(tmp_path):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    result = audit_mod.audit(state, config, raw_dir)
    assert result["extended_session"] is None
    text = audit_mod.render_report(result)
    assert "no session extended with a valid provider digest" in text


def test_no_extension_with_valid_digest_preserves_attestation(tmp_path):
    """Orchestrator no-extension path (--extend-before == last_run) must not
    erase the last attested extension or fail closed."""
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    _write_digest(tmp_path / "paper_trading", _valid_digest(DATES[-1]), DATES[-1])
    result = audit_mod.audit(state, config, raw_dir, require_digest_for=DATES[-1])
    assert result["extended_session"] == DATES[-1]
    text = audit_mod.render_report(result)
    assert (
        f"Last attested extension: extended `{DATES[-1]}` "
        "and required digest is valid"
    ) in text


def test_render_report_branches(tmp_path):
    state, config, raw_dir = _fixture(tmp_path)
    result = audit_mod.audit(state, config, raw_dir)
    text = audit_mod.render_report(result)
    assert text.count("  - (none)") == 2
    assert "no session extended with a valid provider digest" in text
    assert "verdict is **unchanged**" in text
    # Per-symbol rows are sorted by symbol regardless of dict order.
    assert text.index("| `QQQ` |") < text.index("| `SPY` |")
    result["flag_under_covered_only"] = not result["flag_under_full_window"]
    result["extended_session"] = DATES[-1]
    result["unverified_sessions"] = [DATES[-1]]
    result["attested_sessions"] = [DATES[-1]]
    text = audit_mod.render_report(result)
    assert "verdict **differs** between conventions" in text
    assert (
        f"Last attested extension: extended `{DATES[-1]}` "
        "and required digest is valid"
    ) in text
    assert text.count(f"  - {DATES[-1]}") == 2


def test_main_malformed_digest_returns_1_and_writes_no_report(tmp_path, capsys):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    bad = _valid_digest(DATES[-1])
    bad["schema_version"] = 99
    _write_digest(tmp_path / "paper_trading", bad, DATES[-1])
    report = tmp_path / "out" / "report.md"
    rc = audit_mod.main(
        ["--state", str(state), "--config", str(config), "--raw-dir", str(raw_dir),
         "--paper-dir", str(tmp_path / "paper_trading"),
         "--report", str(report)]
    )
    assert rc == 1
    assert not report.exists()
    assert "FAIL:" in capsys.readouterr().err


def test_main_extend_before_valid_digest_returns_0(tmp_path, capsys):
    state, config, raw_dir = _fixture(tmp_path, lag_symbol="QQQ")
    _write_digest(tmp_path / "paper_trading", _valid_digest(DATES[-1]), DATES[-1])
    report = tmp_path / "out" / "report.md"
    rc = audit_mod.main(
        ["--state", str(state), "--config", str(config), "--raw-dir", str(raw_dir),
         "--paper-dir", str(tmp_path / "paper_trading"),
         "--report", str(report), "--extend-before", DATES[0]]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "attested=1" in captured.out
    assert "OVERALL: PASS" in captured.out
    assert f"extended `{DATES[-1]}` and required digest is valid" in report.read_text()


# --- Committed-baseline provenance guard -------------------------------------
#
# data/raw ends 2026-11-10. The six record sessions 2026-11-11..2026-11-18 are
# the documented unattested prefix: they are not re-derivable from data/raw and
# carry no provider digest. From 2026-11-19 onward every record session is
# digest-attested. These tests pin the forward-looking invariant that matters
# for the Monday extension: no record session after 2026-11-18 may be
# unattested, and the current record tip must be attested.

DOCUMENTED_RAW_COVERAGE_END = "2026-11-10"
DOCUMENTED_UNATTESTED_CUTOFF = "2026-11-18"
# The six sessions that were unattested at the old baseline. They have since
# been backfilled with provider digests built from a replay-verified
# full-history slice; the committed state through 2026-11-18 reproduces from
# that slice with zero meaningful mismatches.
BACKFILLED_SIX = [
    "2026-11-11",
    "2026-11-12",
    "2026-11-13",
    "2026-11-16",
    "2026-11-17",
    "2026-11-18",
]


def _committed_coverage_result():
    return audit_mod.audit(
        REPO / "data" / "processed" / "paper_trading_state.yaml",
        REPO / "config" / "simulation_candidate_001.yaml",
        REPO / "data" / "raw",
        REPO / "data" / "processed" / "paper_trading",
    )


def _committed_unattested(result) -> set[str]:
    return set(result["unverified_sessions"]) - set(result["attested_sessions"])


def test_no_unattested_committed_session_after_documented_cutoff():
    """Forward guard: a new extension must not add an unattested session.

    A Monday extension writes a provider digest for the new session. If that
    attestation is missing or malformed, the audit could still report
    "OVERALL: PASS" for the historical gap while silently extending it. This
    test fails closed instead, so the gap cannot grow past 2026-11-18.
    """
    result = _committed_coverage_result()
    unattested = _committed_unattested(result)
    late = sorted(d for d in unattested if d > DOCUMENTED_UNATTESTED_CUTOFF)
    assert late == [], f"unattested sessions after {DOCUMENTED_UNATTESTED_CUTOFF}: {late}"
    assert result["record_end"] in result["attested_sessions"], (
        f"current record tip {result['record_end']} lacks a valid provider digest"
    )


def test_documented_historical_gap_is_closed_at_baseline():
    """The six historical unattested sessions are now attested.

    2026-11-11..2026-11-18 were backfilled with provider digests built from a
    replay-verified full-history slice; the committed state through 2026-11-18
    reproduces from that slice with zero meaningful mismatches. The forward
    guard above still forbids any unattested session after 2026-11-18.
    """
    result = _committed_coverage_result()
    unattested = _committed_unattested(result)
    assert unattested == set(), f"unattested post-raw sessions: {sorted(unattested)}"
    assert set(BACKFILLED_SIX) <= set(result["attested_sessions"]), (
        "backfilled six sessions lack a valid provider digest"
    )
    assert result["n_attested"] == len(result["unverified_sessions"])
