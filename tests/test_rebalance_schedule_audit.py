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