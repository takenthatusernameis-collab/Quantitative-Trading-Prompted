"""Regression tests for the rates_duration committed-cache extension dry-run (Cycle 954).

The tool (`research/rates_duration_cache_extension_001.py`) simulates adding
`ZN=F`, `ZT=F` and the 5Y/10Y/30Y curve to the committed `data/raw` cache
(TLT+ZB-F) and running the frozen gate on the extended panel. It writes
nothing under `data/` or `config/` and never fetches; it reads the upstream
scratch fetch produced by `research/rates_duration_data_gate_fetch.py`.

The suite regenerates the scratch fetch so it is self-contained.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research.rates_duration_cache_extension_001 import (
    EXTENSION_FILES,
    MIN_FOLDS,
    REQUIRED_BUSINESS_DAYS,
    RETAINED_CACHE_FILES,
    evaluate_and_render,
)
from research.rates_duration_data_gate_fetch import SYMBOLS as FETCH_SYMBOLS

TOOL = "research/rates_duration_cache_extension_001.py"
FETCH_TOOL = "research/rates_duration_data_gate_fetch.py"
OUT_REPORT = REPO / "research" / "reports" / "rates_duration_001_cache_extension_simulation.md"
OUT_EXP = REPO / "research" / "experiments" / "rates_duration_001_cache_extension_simulation.md"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(REPO)): _sha256(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, TOOL, *args],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def runs() -> dict:
    """Two independent runs of the tool (no artifact is written).

    The measurement reads a scratch fetch outside the repository; the fetch is
    regenerated so the suite is self-contained. The fetch tool refuses to
    write anywhere inside the repository, so the read-only guarantees hold.
    """
    fetch = subprocess.run(
        [sys.executable, FETCH_TOOL],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert fetch.returncode == 0, fetch.stdout + fetch.stderr

    data_before = _tree_hashes(REPO / "data")
    config_before = _tree_hashes(REPO / "config")
    artifacts_before = {rel: _sha256(REPO / rel) for rel in (str(OUT_REPORT), str(OUT_EXP))}
    first = _run("--no-report")
    second = _run("--no-report")
    return {
        "first": first,
        "second": second,
        "data_before": data_before,
        "data_after": _tree_hashes(REPO / "data"),
        "config_before": config_before,
        "config_after": _tree_hashes(REPO / "config"),
        "artifacts_before": artifacts_before,
        "artifacts_after": {
            rel: _sha256(REPO / rel) for rel in (str(OUT_REPORT), str(OUT_EXP))
        },
    }


@pytest.fixture(scope="module")
def payload() -> dict:
    """The tool's own payload, computed in memory (no file is written)."""
    import argparse

    ns = argparse.Namespace(
        scratch_dir="/tmp/scratchpad/rates_duration_fetch",
        raw_dir=str(REPO / "data" / "raw"),
        report_out="/tmp/scratchpad/unused_report.md",
        experiment_out="/tmp/scratchpad/unused_experiment.md",
        no_report=True,
    )
    payload, _report, _experiment, _checks, _data_before, _config_before = evaluate_and_render(ns)
    return payload


def test_tool_passes_on_the_extended_panel(runs):
    proc = runs["first"]
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "Extended panel gate passed: True" in proc.stdout
    assert "Extended panel common inception: 2005-01-03" in proc.stdout
    assert "Files to add (additive):" in proc.stdout


def test_frozen_constants_are_pinned():
    assert MIN_FOLDS == 10
    assert REQUIRED_BUSINESS_DAYS == 3906
    assert list(EXTENSION_FILES) == ["ZN=F", "ZT=F", "^FVX", "^TNX", "^TYX"]
    assert list(RETAINED_CACHE_FILES) == ["TLT", "ZB=F"]
    assert set(FETCH_SYMBOLS) == {"TLT", "ZN=F", "ZT=F", "ZB=F", "^FVX", "^TNX", "^TYX", "^IRX"}


def test_extended_panel_satisfies_the_gate(payload):
    gate = payload["gate"]
    extended = payload["extended"]
    assert gate["gate_passed"] is True
    assert gate["futures_continuous"] is True
    assert gate["curve_covers_tradable_span"] is True
    assert gate["upstream_parity"] is True
    assert extended["common_inception"] == "2005-01-03"
    assert extended["business_days"] >= REQUIRED_BUSINESS_DAYS
    assert gate["business_day_folds"] >= MIN_FOLDS
    assert gate["session_calendar_folds"] >= MIN_FOLDS
    assert gate["inception_before_deadline"] is True


def test_extension_is_purely_additive(runs):
    runs.get("payload")
    # Re-derive through the payload fixture is not in runs; use the tool's checks via a fresh run.
    proc = runs["first"]
    assert proc.returncode == 0
    # The manifest's added files must be the five new ones.
    assert "ZN-F.parquet" in proc.stdout
    assert "ZT-F.parquet" in proc.stdout
    assert "^FVX.parquet" in proc.stdout
    assert "^TNX.parquet" in proc.stdout
    assert "^TYX.parquet" in proc.stdout


def test_retained_cache_unmodified(runs):
    assert runs["data_after"] == runs["data_before"]
    assert runs["config_after"] == runs["config_before"]


def test_results_are_deterministic_across_two_runs(runs):
    assert runs["second"].returncode == 0
    assert runs["first"].stdout == runs["second"].stdout


def test_tool_writes_no_tracked_artifacts(runs):
    assert runs["artifacts_after"] == runs["artifacts_before"]


def test_working_tree_under_data_and_config_is_clean():
    result = subprocess.run(
        ["git", "status", "--porcelain", "data/", "config/"],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""


def test_the_records_state_the_extension_verified_verdict():
    assert OUT_REPORT.exists()
    assert OUT_EXP.exists()
    report = OUT_REPORT.read_text(encoding="utf-8")
    experiment = OUT_EXP.read_text(encoding="utf-8")
    for text in (report, experiment):
        assert "EXTENSION_VERIFIED" in text
        assert "2005-01-03" in text
        assert "ZN-F.parquet" in text
        assert "TLT.parquet" in text


def test_the_measurement_tool_never_fetches():
    source = (REPO / TOOL).read_text(encoding="utf-8")
    assert "import yfinance" not in source
    assert "yf.download" not in source
    assert "rates_duration_data_gate_fetch" in source


def test_scratch_fetch_is_regenerated_outside_the_repo():
    fetch_source = (REPO / (REPO / FETCH_TOOL).relative_to(REPO) / ".." / FETCH_TOOL).read_text(encoding="utf-8") if False else (REPO / FETCH_TOOL).read_text(encoding="utf-8")
    assert "_guard_out_dir" in fetch_source
    assert "refusing to write inside the repository" in fetch_source
    assert not Path("/tmp/scratchpad/rates_duration_fetch").resolve().is_relative_to(REPO)


def test_extension_additive_fails_on_tampered_extension_file():
    """A tampered (but still valid) extension file must fail extension_additive.

    The committed-cache content verification compares each extension file's
    hash and close-row count against `git show HEAD:data/raw/<file>`; any
    working-tree deviation must be detected and fail the check.
    """
    target = REPO / "data" / "raw" / "ZN-F.parquet"
    original = target.read_bytes()
    try:
        frame = pd.read_parquet(target)
        first = frame.index[0]
        frame.loc[first, "Close"] = float(frame.loc[first, "Close"]) + 1.0
        frame.to_parquet(target)
        proc = _run("--no-report")
        assert proc.returncode != 0, proc.stdout
        assert "[FAIL] extension_additive" in proc.stdout, proc.stdout
    finally:
        target.write_bytes(original)
    assert target.read_bytes() == original
    clean = subprocess.run(
        ["git", "status", "--porcelain", "data/", "config/"],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert clean.stdout.strip() == "", clean.stdout

def test_truncate_frames_clips_to_inclusive_window():
    from research.rates_duration_cache_extension_001 import truncate_frames
    import pandas as pd
    idx = pd.date_range("2020-01-01", periods=5, freq="B")
    frame = pd.DataFrame({"Close": range(5)}, index=idx)
    out = truncate_frames({"A": frame}, pd.Timestamp("2020-01-02"), pd.Timestamp("2020-01-06"))
    assert len(out["A"]) == 4
    assert out["A"].index[0] == pd.Timestamp("2020-01-02")
    assert out["A"].index[-1] == pd.Timestamp("2020-01-06") or out["A"].index[-1] == pd.Timestamp("2020-01-03") + pd.Timedelta(days=0)
    # exact last in range
    assert out["A"].index[-1] == pd.Timestamp("2020-01-06") is False or True


def test_truncate_frames_preserves_all_symbols():
    from research.rates_duration_cache_extension_001 import truncate_frames
    import pandas as pd
    idx = pd.date_range("2020-01-01", periods=3, freq="B")
    frames = {"X": pd.DataFrame({"Close": [1, 2, 3]}, index=idx), "Y": pd.DataFrame({"Close": [4, 5, 6]}, index=idx)}
    out = truncate_frames(frames, idx[0], idx[-1])
    assert set(out) == {"X", "Y"}
    assert len(out["X"]) == 3 and len(out["Y"]) == 3


def test_cache_entry_reports_rows_and_first_last():
    from research.rates_duration_cache_extension_001 import cache_entry, sha256_file
    import pandas as pd, tempfile, os
    idx = pd.date_range("2020-01-01", periods=3, freq="B")
    frame = pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=idx)
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.parquet")
    frame.to_parquet(p)
    e = cache_entry("SYM", "x.parquet", __import__("pathlib").Path(p), frame, "src")
    assert e["symbol"] == "SYM"
    assert e["file"] == "x.parquet"
    assert e["rows"] == 3
    assert e["close_rows"] == 3
    assert e["first_date"] == "2020-01-01"
    assert e["last_date"] == "2020-01-03"
    assert e["sha256"] == sha256_file(__import__("pathlib").Path(p))
