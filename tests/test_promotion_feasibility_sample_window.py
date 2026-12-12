"""Regression tests for the published sample definition of the long-sample artifact.

``research/promotion_feasibility_backtest.py`` publishes the sample it
actually computed.  ``src/backtest/engine.py:run_backtest`` does not slice the
price frame it loads, so the realized sample of the incumbent's long-sample
backtest is the **union calendar** of the raw cache (``data/raw/*.parquet``),
not the common inception date the artifact used to label it with.

These tests assert that:

* the published realized window equals the union index of the raw cache,
  computed independently here, so the artifact cannot describe a sample it did
  not compute,
* the published label is the common inception (max of the per-symbol first
  dates) and is published as a *label*, next to the realized window,
* the cache fingerprint is derived from the files on disk (a later append is
  therefore visible as a fingerprint change and not as a silent stale value),
* the reference-sample anchors are re-derived and pass, and
* the tool prints the realized window and reproduces the committed report
  byte-identically.

No window date or session count is pinned: both sides of every comparison are
recomputed from the raw cache, so the invariants survive the next data append.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import research.promotion_feasibility_backtest as pf

REPORT = ROOT / "research" / "reports" / "promotion_feasibility_backtest_001.md"
UNIVERSE = ["SPY", "QQQ", "IWM", "TLT", "GLD", "EFA", "EEM"]


def _frames() -> dict[str, pd.DataFrame]:
    return {
        symbol: pd.read_parquet(ROOT / "data" / "raw" / f"{symbol}.parquet")
        for symbol in UNIVERSE
    }


def _union_index() -> pd.DatetimeIndex:
    """The union calendar of the raw cache, computed independently of the tool."""
    frames = _frames()
    return pd.DatetimeIndex(sorted(set().union(*[df.index for df in frames.values()])))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _published_sample() -> dict:
    """The ``sample`` block the committed report publishes."""
    text = REPORT.read_text()
    marker = "## Sample definition"
    assert marker in text, "the report no longer publishes a sample definition"
    start = text.index("```json", text.index(marker)) + len("```json")
    end = text.index("```", start)
    return json.loads(text[start:end])


def test_published_realized_window_equals_independent_union_index():
    union = _union_index()
    sample = _published_sample()
    assert sample["realized_start_date"] == union.min().date().isoformat()
    assert sample["realized_end_date"] == union.max().date().isoformat()
    assert sample["realized_session_count"] == len(union)
    # the historical key names describe the same (realized) sample
    assert sample["start_date"] == sample["realized_start_date"]
    assert sample["end_date"] == sample["realized_end_date"]
    assert sample["session_count"] == sample["realized_session_count"]
    fingerprint = sample["union_index_fingerprint"]
    assert fingerprint["first_date"] == union.min().date().isoformat()
    assert fingerprint["last_date"] == union.max().date().isoformat()
    assert fingerprint["count"] == len(union)


def test_published_label_is_the_common_inception():
    frames = _frames()
    label_start = max(df.index.min() for df in frames.values()).date().isoformat()
    label_end = min(df.index.max() for df in frames.values()).date().isoformat()
    sample = _published_sample()
    assert sample["label_start_date"] == label_start
    assert sample["label_end_date"] == label_end
    # the label and the realized window are published side by side, not mixed
    assert "realized_start_date" in sample and "realized_end_date" in sample
    assert "realized_session_count" in sample


def test_cache_fingerprint_is_derived_from_the_raw_cache():
    frames = _frames()
    fingerprint = _published_sample()["cache_fingerprint"]["per_symbol"]
    assert set(fingerprint) == set(UNIVERSE)
    for symbol, df in frames.items():
        entry = fingerprint[symbol]
        assert entry["rows"] == len(df)
        assert entry["first_date"] == df.index.min().date().isoformat()
        assert entry["last_date"] == df.index.max().date().isoformat()
        assert entry["sha256"] == _sha256(ROOT / "data" / "raw" / f"{symbol}.parquet")


def test_reference_sample_checks_are_published_and_pass():
    checks = _published_sample()["reference_sample_checks"]
    names = {check["name"] for check in checks}
    assert names == {"incumbent_reference_sample", "paper_record_reference_sample"}
    for check in checks:
        assert check["pass"], check


def test_tool_publishes_the_realized_window_and_reproduces_the_report():
    before = REPORT.read_bytes()
    proc = subprocess.run(
        [sys.executable, "research/promotion_feasibility_backtest.py"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "decision=NO-GO" in proc.stdout

    union = _union_index()
    assert (
        f"realized {union.min().date().isoformat()}..{union.max().date().isoformat()} "
        f"({len(union)} sessions)" in proc.stdout
    )
    assert "realized window equals raw-cache union index: True" in proc.stdout
    assert "reference check [incumbent_reference_sample]: PASS" in proc.stdout
    assert "reference check [paper_record_reference_sample]: PASS" in proc.stdout

    assert REPORT.read_bytes() == before, (
        "the promotion report is not reproduced byte-identically: either the code "
        "changed the numbers, or the raw cache changed and the report has to be "
        "re-committed with the refreshed data"
    )


def test_sample_definition_helper_matches_the_raw_cache():
    """The tool's own cache scan agrees with the independent computation."""
    frames = _frames()
    per_symbol_stats, raw_hashes, union = pf.scan_raw_cache(UNIVERSE)
    assert set(per_symbol_stats) == set(UNIVERSE)
    assert set(raw_hashes) == set(UNIVERSE)
    assert union.equals(_union_index())
    for symbol, df in frames.items():
        assert per_symbol_stats[symbol]["row_count"] == len(df)
        assert raw_hashes[symbol] == _sha256(ROOT / "data" / "raw" / f"{symbol}.parquet")


def test_frozen_reference_anchors_pinned():
    assert pf.PSR_TARGET_BACKTEST_SCALE == 1.4178
    assert pf.REF_INCUMBENT_END == "2026-10-16"
    assert pf.REF_INCUMBENT_SESSIONS == 8487
    assert pf.REF_INCUMBENT_SHARPE == 0.5646255767978904
    assert pf.REF_INCUMBENT_MAX_DD == -0.6224126346564325
    assert pf.REF_INCUMBENT_PSR == 2.2219753177036448e-08
    assert pf.REF_PAPER_SESSIONS == 449
    assert pf.REF_PAPER_SHARPE == 1.748401


def test_sha256_file_known_content_and_empty(tmp_path: Path):
    abc = tmp_path / "abc.bin"
    abc.write_bytes(b"abc")
    assert pf.sha256_file(abc) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    assert pf.sha256_file(empty) == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_load_yaml_tmp_round_trip(tmp_path: Path):
    path = tmp_path / "cfg.yaml"
    payload = {"a": 1, "nested": {"b": [1.0, 2.0]}, "s": "x"}
    path.write_text(yaml.safe_dump(payload))
    assert pf.load_yaml(path) == payload


def test_load_yaml_missing_file_fail_closed(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        pf.load_yaml(tmp_path / "absent.yaml")


def test_rolling_window_uses_tail_only_closed_form():
    # Prefix returns must be ignored: only the last `window` observations count.
    series = pd.Series([-0.5, 0.5, 0.10, -0.20, 0.10, -0.05])
    sharpe, max_dd = pf.rolling_window(series, window=4)
    # Tail is [0.10, -0.20, 0.10, -0.05]: mean -0.0125, sample variance
    # (0.1125^2 + 0.1875^2 + 0.1125^2 + 0.0375^2) / 3 = 0.020625.
    expected_sharpe = -0.0125 * 252.0 / ((0.020625**0.5) * (252.0**0.5))
    assert sharpe == pytest.approx(expected_sharpe, rel=1e-12)
    # Cumulative tail path 1.1 -> 0.88 -> 0.968 -> 0.9196; deepest dd is
    # 0.88 / 1.1 - 1 = -0.2 measured from the running (expanding) peak.
    assert max_dd == pytest.approx(-0.2, rel=1e-12)


def test_rolling_window_constant_tail_degenerate_and_boundary():
    # Exact-length boundary is accepted (len == window is not "too short").
    sharpe, max_dd = pf.rolling_window(pd.Series([0.01] * 5), window=5)
    # Zero dispersion: canonical sharpe_ratio guards to 0.0; cum path is
    # strictly increasing so drawdown from the expanding peak is 0.
    assert sharpe == 0.0
    assert max_dd == 0.0


def test_rolling_window_short_series_fail_closed():
    with pytest.raises(RuntimeError, match="too short"):
        pf.rolling_window(pd.Series([0.01, -0.01]), window=3)


def test_count_regime_flips_skips_none_and_counts_transitions(tmp_path: Path):
    path = tmp_path / "state.yaml"
    exposures = [1.0, 1.0, 0.0, None, 0.0, 1.0, None]
    path.write_text(
        yaml.safe_dump({"run_history": [{"regime_exposure": v} for v in exposures]})
    )
    # 1.0 -> 0.0 and 0.0 -> 1.0 are flips; None entries are skipped without
    # resetting the previous observed exposure.
    assert pf.count_regime_flips(path) == 2


def test_count_regime_flips_missing_or_empty_state_is_zero(tmp_path: Path):
    assert pf.count_regime_flips(tmp_path / "absent.yaml") == 0
    empty = tmp_path / "empty.yaml"
    empty.write_text(yaml.safe_dump({}))
    assert pf.count_regime_flips(empty) == 0
    none_hist = tmp_path / "none.yaml"
    none_hist.write_text(yaml.safe_dump({"run_history": None}))
    assert pf.count_regime_flips(none_hist) == 0
    no_exp = tmp_path / "noexp.yaml"
    no_exp.write_text(yaml.safe_dump({"run_history": [{"date": "2020-01-01"}]}))
    assert pf.count_regime_flips(no_exp) == 0


def test_scan_raw_cache_tmp_universe_union_and_hashes(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(pf, "RAW_DIR", tmp_path)
    pd.DataFrame(
        {"Close": [1.0, 2.0, 3.0]},
        index=pd.DatetimeIndex(["2020-01-01", "2020-01-02", "2020-01-04"]),
    ).to_parquet(tmp_path / "AAA.parquet")
    pd.DataFrame(
        {"Close": [4.0, 5.0]},
        index=pd.DatetimeIndex(["2020-01-02", "2020-01-03"]),
    ).to_parquet(tmp_path / "BBB.parquet")

    stats, hashes, union = pf.scan_raw_cache(["AAA", "BBB"])
    assert stats == {
        "AAA": {
            "first_date": "2020-01-01",
            "last_date": "2020-01-04",
            "row_count": 3,
        },
        "BBB": {
            "first_date": "2020-01-02",
            "last_date": "2020-01-03",
            "row_count": 2,
        },
    }
    assert hashes["AAA"] == pf.sha256_file(tmp_path / "AAA.parquet")
    assert hashes["BBB"] == pf.sha256_file(tmp_path / "BBB.parquet")
    assert list(union.date.astype(str)) == [
        "2020-01-01",
        "2020-01-02",
        "2020-01-03",
        "2020-01-04",
    ]


def test_scan_raw_cache_missing_symbol_fail_closed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(pf, "RAW_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="missing"):
        pf.scan_raw_cache(["AAA"])


def test_sample_def_defaults_and_to_dict():
    sample = pf.SampleDef(
        label_start_date="2020-01-02",
        label_end_date="2020-01-03",
        realized_start_date="2020-01-01",
        realized_end_date="2020-01-04",
        realized_session_count=4,
        start_date="2020-01-01",
        end_date="2020-01-04",
        session_count=4,
        universe=["AAA", "BBB"],
        lookback=252,
        skip=21,
        top_fraction=0.5,
        rebalance_freq="M",
        cost_model={"commission_bp": 1.0},
    )
    assert sample.overlay_warmup is None
    assert sample.data_source == "committed raw cache (data/raw/*.parquet)"
    assert sample.sha256_raw_files is None
    assert sample.per_symbol_stats is None
    assert sample.union_index_fingerprint is None
    assert sample.cache_fingerprint is None
    assert sample.reference_sample_anchors is None
    assert sample.reference_sample_checks is None
    payload = sample.to_dict()
    assert payload["universe"] == ["AAA", "BBB"]
    assert payload["realized_session_count"] == 4
    assert payload["cost_model"] == {"commission_bp": 1.0}
    payload["universe"].append("CCC")
    assert sample.universe == ["AAA", "BBB"]
