"""Reproducibility + provenance guard for the month-end rebalance schedule audit.

``research/rebalance_schedule_audit.py`` is deterministic (no RNG, no
wall-clock timestamp in the report) and reads only the committed raw cache and
the shared schedule source, yet ``rebalance_schedule_001.md`` had no test
comparing the committed bytes with a fresh render and no test pinning the
source provenance. The committed report had in fact gone stale on both axes:

* data-driven cells (full-sample session count / end date, full-sample
  Sharpe/PSR, raw-cache fingerprints) drifted when the raw cache grew, and
* the provenance SHA-256 pins for ``src/backtest/rebalance.py`` and
  ``src/backtest/engine.py`` no longer matched the committed files -- the
  report was committed alongside a source change without being regenerated.

A byte-identical guard is possible because the report carries no wall-clock
timestamp. The provenance test is the specific alarm that would have caught the
hash mismatch, so it is asserted directly against the committed source files.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "rebalance_schedule_001.md"
SCRIPT = "research/rebalance_schedule_audit.py"

sys.path.insert(0, str(REPO / "research"))
sys.path.insert(0, str(REPO))
import rebalance_schedule_audit as m

_PINNED = {
    "src/backtest/rebalance.py": None,
    "src/backtest/engine.py": None,
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pinned_source_hashes(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for rel in _PINNED:
        m = re.search(rf"`{re.escape(rel)}`:\s*`([0-9a-f]{{64}})`", text)
        assert m is not None, f"no pinned SHA-256 found for {rel}"
        out[rel] = m.group(1)
    return out


def test_committed_report_is_reproducible_from_a_fresh_run():
    committed = REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "OVERALL: PASS" in proc.stdout
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed rebalance_schedule_001 report is not reproduced "
        "byte-identically by a fresh run: it is stale and must be regenerated "
        "and re-committed"
    )


def test_report_source_hashes_match_committed_source():
    text = REPORT.read_text()
    pinned = _pinned_source_hashes(text)
    for rel, pinned_hash in pinned.items():
        actual = _sha256_file(REPO / rel)
        assert pinned_hash == actual, (
            f"the report pins {rel} at {pinned_hash} but the committed file is "
            f"{actual}: the report provenance is stale and must be regenerated"
        )


def test_guard_detects_a_mutated_source_hash():
    # Non-vacuity: the provenance guard above must fail if the pinned hash is
    # corrupted. A stale report produced from a different source revision would
    # carry a different hash, so a mutation of that cell must be visible.
    text = REPORT.read_text()
    pinned = _pinned_source_hashes(text)
    rel = "src/backtest/rebalance.py"
    real = pinned[rel]
    mutated = text.replace(real, "0" * 64, 1)
    assert mutated != text
    assert _pinned_source_hashes(mutated)[rel] != _sha256_file(REPO / rel)


def test_sha256_file_known_content_and_missing_fail_closed(tmp_path):
    p = tmp_path / "s.txt"
    payload = b" deterministic content "
    p.write_bytes(payload)
    assert m.sha256_file(p) == hashlib.sha256(payload).hexdigest()
    missing = tmp_path / "does_not_exist.bin"
    try:
        m.sha256_file(missing)
    except FileNotFoundError:
        return
    raise AssertionError("expected FileNotFoundError for a missing file")


def test_load_yaml_tmp_round_trip_and_missing(tmp_path):
    p = tmp_path / "cfg.yaml"
    p.write_text("a: 1\nb: [2, 3]\n")
    assert m.load_yaml(p) == {"a": 1, "b": [2, 3]}
    missing = tmp_path / "nope.yaml"
    try:
        m.load_yaml(missing)
    except FileNotFoundError:
        return
    raise AssertionError("expected FileNotFoundError for a missing file")


def test_source_hashes_shape_and_stable():
    h1 = m.source_hashes()
    h2 = m.source_hashes()
    assert set(h1) == {"src/backtest/rebalance.py", "src/backtest/engine.py"}
    assert h1 == h2
    for value in h1.values():
        assert len(value) == 64
        int(value, 16)
    assert h1["src/backtest/rebalance.py"] == hashlib.sha256(
        (REPO / "src" / "backtest" / "rebalance.py").read_bytes()
    ).hexdigest()


def test_path_metrics_closed_form():
    idx = pd.date_range("2020-01-01", periods=10, freq="D")
    net_ret = pd.Series(
        [0.001, -0.002, 0.003, 0.0, 0.0015, -0.001, 0.002, 0.0, 0.001, -0.0005],
        index=idx,
    )
    weights = pd.DataFrame(
        {"A": [1.0] * 5 + [0.0] * 5, "B": [0.0] * 5 + [1.0] * 5}, index=idx
    )
    turnover = pd.Series([0.0] * 4 + [0.5, 0.5] + [0.0] * 4, index=idx)
    out = m.path_metrics(net_ret, weights, turnover)
    invested = weights.sum(axis=1) > 0
    r = net_ret.loc[invested]
    t = turnover.loc[invested]
    n = len(r)
    assert out["invested_sessions"] == n == 10
    rebalances = int((weights.diff().abs().sum(axis=1) > 1e-10).sum())
    assert out["trade_days"] == rebalances == 1
    assert out["rebalances"] == 1
    assert out["annualized_turnover"] == float(t.sum()) * 252.0 / n
    assert out["sharpe_canonical"] == float(m.sharpe_ratio(r))
    assert out["max_drawdown"] == float(m.max_drawdown(r))
    assert out["total_return"] == float((1.0 + r).prod() - 1.0)


def test_path_metrics_degenerate_empty():
    idx = pd.DatetimeIndex([])
    net_ret = pd.Series([], dtype=float, index=idx)
    weights = pd.DataFrame(index=idx, columns=["A"])
    turnover = pd.Series([], dtype=float, index=idx)
    out = m.path_metrics(net_ret, weights, turnover)
    assert out["invested_sessions"] == 0
    assert out["trade_days"] == 0
    assert out["rebalances"] == 0
    assert out["annualized_turnover"] == 0.0
    assert out["sharpe_canonical"] == 0.0
    assert out["max_drawdown"] == 0.0
    assert out["total_return"] == 0.0


def _synthetic_kw():
    first_signal = pd.Timestamp("2020-01-31")
    first_effective = pd.Timestamp("2020-02-03")
    last_signal = pd.Timestamp("2020-12-31")
    last_effective = pd.Timestamp("2021-01-04")
    stats = {
        "trade_days": 12,
        "annualized_turnover": 4.0,
        "sharpe_canonical": 0.85,
        "max_drawdown": -0.10,
        "total_return": 0.05,
    }
    src_hashes = {"src/backtest/rebalance.py": "a" * 64, "src/backtest/engine.py": "b" * 64}
    return {
        "checks": [
            {
                "check": "opt_in_matches_config_faithful_research_path",
                "pass": True,
                "detail": "max diff 1e-13",
            },
            {"check": "raw_cache_unchanged", "pass": True, "detail": "byte-identical"},
        ],
        "overall": "PASS",
        "src_hashes": src_hashes,
        "universe": ["XLC", "XLY"],
        "start_s": "2020-01-01",
        "end_s": "2020-12-31",
        "n_sessions": 252,
        "lookback": 126,
        "skip": 21,
        "top_fraction": 0.1,
        "cost_per_trade": 0.0002,
        "daily_stats": stats,
        "month_stats": stats,
        "ref_stats": stats,
        "sim_m_stats": stats,
        "n_is_month_end": 12,
        "n_months": 12,
        "months_with_rebalance": 12,
        "months_without_rebalance": 0,
        "n_sessions_differing": 0,
        "max_weight_diff": 0.0,
        "sim_m_change_sessions": 12,
        "shared_change_sessions": 12,
        "coincident_change_sessions": 0,
        "n_segments": 12,
        "first_signal": first_signal,
        "first_effective": first_effective,
        "last_signal": last_signal,
        "last_effective": last_effective,
        "max_net_diff": 1e-13,
        "inc_sharpe": 0.5646255767978904,
        "inc_dd": -0.6224126346564325,
        "inc_psr": 2.2219753177036448e-08,
        "inc_ref_sessions": 8487,
        "inc_ref_sharpe": 0.5646255767978904,
        "inc_ref_dd": -0.6224126346564325,
        "inc_ref_psr": 2.2219753177036448e-08,
        "inc_fingerprint": "XLC: rows=8487",
        "inc_start": "2020-01-01",
        "inc_end": "2020-12-31",
        "inc_sessions": 8487,
        "failed": [],
    }


def test_build_report_renders_title_overall_and_table():
    text = m.build_report(**_synthetic_kw())
    assert "# Month-End Rebalance Schedule in Shared Code" in text
    assert "OVERALL: PASS" in text
    assert "| Path | Trade days | Annualized turnover | Canonical Sharpe | Max DD | Total return |" in text
    assert "| A. default engine (daily re-rank, the defect) |" in text
    assert "| B. opt-in `rebalance_schedule=\"month_end\"` (the fix) |" in text
    assert "| C. independent research path (reference) |" in text
    assert "| `opt_in_matches_config_faithful_research_path` | PASS |" in text
    assert "| `raw_cache_unchanged` | PASS |" in text


def test_build_report_renders_failing_check_rows():
    kw = _synthetic_kw()
    kw["checks"] = [{"check": "some_check", "pass": False, "detail": "detail text"}]
    kw["overall"] = "FAIL"
    kw["failed"] = ["some_check"]
    text = m.build_report(**kw)
    assert "OVERALL: FAIL" in text
    assert "| `some_check` | FAIL | detail text |" in text


def test_frozen_incumbent_and_long_sample_constants_pinned():
    assert m.INCUMBENT_REFERENCE_END == "2026-10-16"
    assert m.INCUMBENT_REFERENCE_SESSIONS == 8487
    assert m.INCUMBENT_SHARPE == 0.5646255767978904
    assert m.INCUMBENT_MAX_DD == -0.6224126346564325
    assert m.INCUMBENT_PSR == 2.2219753177036448e-08
    assert m.INCUMBENT_FAILED_GATES == [
        "full_period_sharpe",
        "rolling_63d_sharpe",
        "max_drawdown",
        "psr",
    ]
    assert m.LONG_SAMPLE_SHARPE == 0.472367
    assert m.CONFIG_CAND.name == "sectorrotation_candidate_001.yaml"
    assert m.CONFIG_INCUMBENT.name == "simulation_candidate_001.yaml"
    assert m.REPORT_MD.name == "rebalance_schedule_001.md"
    assert m.RAW_DIR.name == "raw"
    assert m.REPORTS_DIR.name == "reports"


def test_sha256_file_empty_and_multichunk_vectors(tmp_path):
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert (
        m.sha256_file(empty)
        == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    # >1 MiB forces the chunked-read loop past a single read.
    payload = (b"rebalance-schedule!" * 70000)[: (1 << 20) + 12345]
    big = tmp_path / "big.bin"
    big.write_bytes(payload)
    assert m.sha256_file(big) == hashlib.sha256(payload).hexdigest()
    try:
        m.sha256_file(tmp_path)
    except IsADirectoryError:
        return
    raise AssertionError("expected IsADirectoryError for a directory path")


def test_load_yaml_empty_scalar_list_and_bad_yaml(tmp_path):
    empty = tmp_path / "empty.yaml"
    empty.write_text("")
    assert m.load_yaml(empty) is None
    scalar = tmp_path / "scalar.yaml"
    scalar.write_text("42\n")
    assert m.load_yaml(scalar) == 42
    seq = tmp_path / "seq.yaml"
    seq.write_text("- 1\n- 2\n")
    assert m.load_yaml(seq) == [1, 2]
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [1, 2\n")
    try:
        m.load_yaml(bad)
    except m.yaml.YAMLError:
        return
    raise AssertionError("expected yaml.YAMLError for malformed YAML")


def test_path_metrics_partially_invested_closed_form():
    idx = pd.date_range("2021-01-01", periods=4, freq="D")
    net_ret = pd.Series([0.50, -0.50, 0.01, -0.01], index=idx)
    weights = pd.DataFrame(
        {"A": [0.0, 0.0, 1.0, 1.0], "B": [0.0, 0.0, 0.0, 0.0]}, index=idx
    )
    turnover = pd.Series([9.0, 9.0, 0.25, 0.75], index=idx)
    out = m.path_metrics(net_ret, weights, turnover)
    # Only the two invested rows count; the 50% moves in the flat rows are
    # excluded from every metric, including the turnover annualisation.
    assert out["invested_sessions"] == 2
    assert out["trade_days"] == 1
    assert out["rebalances"] == 1
    assert out["annualized_turnover"] == (0.25 + 0.75) * 252.0 / 2
    assert out["total_return"] == 1.01 * 0.99 - 1.0
    invested_ret = net_ret.iloc[2:]
    assert out["sharpe_canonical"] == float(m.sharpe_ratio(invested_ret))
    assert out["max_drawdown"] == float(m.max_drawdown(invested_ret))


def test_path_metrics_all_flat_weights_are_degenerate():
    idx = pd.date_range("2021-02-01", periods=3, freq="D")
    net_ret = pd.Series([0.01, -0.02, 0.03], index=idx)
    weights = pd.DataFrame({"A": [0.0, 0.0, 0.0]}, index=idx)
    turnover = pd.Series([1.0, 1.0, 1.0], index=idx)
    out = m.path_metrics(net_ret, weights, turnover)
    assert out["invested_sessions"] == 0
    assert out["trade_days"] == 0
    assert out["rebalances"] == 0
    assert out["annualized_turnover"] == 0.0
    assert out["sharpe_canonical"] == 0.0
    assert out["max_drawdown"] == 0.0
    assert out["total_return"] == 0.0


def test_path_metrics_single_invested_row():
    idx = pd.DatetimeIndex(["2021-03-01"])
    net_ret = pd.Series([0.02], index=idx)
    weights = pd.DataFrame({"A": [1.0]}, index=idx)
    turnover = pd.Series([0.3], index=idx)
    out = m.path_metrics(net_ret, weights, turnover)
    assert out["invested_sessions"] == 1
    # diff() of a single row is NaN, which never exceeds the 1e-10 threshold.
    assert out["trade_days"] == 0
    assert out["rebalances"] == 0
    assert out["annualized_turnover"] == 0.3 * 252.0
    assert out["total_return"] == float((1.0 + net_ret).prod() - 1.0)
    assert out["sharpe_canonical"] == float(m.sharpe_ratio(net_ret))
    assert out["max_drawdown"] == float(m.max_drawdown(net_ret))


def test_build_report_formatting_details():
    kw = _synthetic_kw()
    kw["daily_stats"] = {
        "trade_days": 24,
        "annualized_turnover": 12.5,
        "sharpe_canonical": 0.11,
        "max_drawdown": -0.20,
        "total_return": 0.30,
    }
    kw["month_stats"] = {
        "trade_days": 12,
        "annualized_turnover": 4.0,
        "sharpe_canonical": 0.22,
        "max_drawdown": -0.10,
        "total_return": 0.05,
    }
    kw["months_with_rebalance"] = 9
    kw["months_without_rebalance"] = 3
    text = m.build_report(**kw)
    assert "Universe: XLC, XLY; sample 2020-01-01 .. 2020-12-31" in text
    assert "(252 sessions); signal lookback 126, skip 21" in text
    assert "top_fraction 0.1; cost 2.0 bps round-trip" in text
    assert (
        "| A. default engine (daily re-rank, the defect) | 24 | 12.5000x "
        "| 0.110000 | -20.0000% | 30.0000% |"
    ) in text
    assert "| B. opt-in `rebalance_schedule=\"month_end\"` (the fix) | 12 |" in text
    assert "~2.0x\n(24 -> 12 trade days)" in text
    assert "unchanged Sharpe (0.110000 -> 0.220000)" in text
    assert "formed on 2020-01-31 and becomes effective on 2020-02-03" in text
    assert "last is formed on 2020-12-31 and effective on 2021-01-04" in text
    assert "**9 of 12 months** contain such a session" in text
    assert "in the remaining **3 months (25.0%)**" in text
    assert "| canonical Sharpe | 0.5646255767978904 | 0.5646255767978904 |" in text
    assert "| max drawdown | -0.6224126346564325 | -0.6224126346564325 |" in text
    assert "| PSR | 2.2219753177036448e-08 | 2.2219753177036448e-08 |" in text
    assert "full sample (8487 sessions, through 2020-12-31)" in text
    assert m.INCUMBENT_FAILED_GATES.__repr__() in text
    assert "`src/backtest/rebalance.py`: `" + "a" * 64 + "`" in text
    assert "`src/backtest/engine.py`: `" + "b" * 64 + "`" in text
    assert "python research/rebalance_schedule_audit.py     # this report; OVERALL: PASS" in text


def test_build_report_zero_month_trade_days_guards_ratio():
    kw = _synthetic_kw()
    kw["month_stats"] = {**kw["month_stats"], "trade_days": 0}
    text = m.build_report(**kw)
    # daily/max(month, 1): the guard divides by 1 instead of raising.
    assert "~12.0x" in text


def test_build_report_missing_keys_fail_closed():
    kw = _synthetic_kw()
    del kw["checks"]
    try:
        m.build_report(**kw)
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError for missing checks")
    kw = _synthetic_kw()
    kw["n_months"] = 0
    try:
        m.build_report(**kw)
    except ZeroDivisionError:
        return
    raise AssertionError("expected ZeroDivisionError for n_months=0")