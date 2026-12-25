"""Regression tests for the rates_duration data gate (Cycle 954).

The tool (`research/rates_duration_data_gate_001.py`) measures the data gate
for the `rates_duration` segment on **upstream** history fetched into a scratch
directory by `research/rates_duration_data_gate_fetch.py`. It publishes no
trading verdict and writes nothing under `data/` or `config/`.

The expected outcome is a PASS on the upstream tradable panel: `TLT+ZN=F+ZT=F`
incepts at 2005-01-03 and supports 24 business-day / 22 session folds, while
the committed `TLT+ZB-F` cache panel starts at the 2015-01-02 fetch window and
supports only 3 folds. The committed cache is a superset of `TLT` and
byte-identical to upstream on the overlap for `TLT` and `ZB-F`.

The tool is exercised with ``--no-report`` so that running the tests never
rewrites a tracked artifact.

The measurement tool reads a scratch fetch produced by
``research/rates_duration_data_gate_fetch.py`` into
``/tmp/scratchpad/rates_duration_fetch``. That fetch is not a tracked artifact,
so a fresh checkout has none and the tool fails closed with ``ERROR: scratch
provenance report not found``. The ``runs`` fixture therefore regenerates the
fetch first, making the suite self-contained rather than dependent on a side
effect of a prior manual run.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from research.rates_duration_data_gate_001 import (
    CACHE_FILES,
    COMMON_INCEPTION_DEADLINE,
    CURVE,
    FILE_FOR,
    MIN_FOLDS,
    REQUIRED_BUSINESS_DAYS,
    SHORT_RATE,
    TRADABLE,
    evaluate,
)
from research.rates_duration_data_gate_fetch import SYMBOLS as FETCH_SYMBOLS

TOOL = "research/rates_duration_data_gate_001.py"
FETCH_TOOL = "research/rates_duration_data_gate_fetch.py"
OUT_REPORT = REPO / "research" / "reports" / "rates_duration_001_data_gate.md"
OUT_EXP = REPO / "research" / "experiments" / "rates_duration_001_data_gate.md"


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
    return evaluate()


def test_tool_passes_on_the_upstream_tradable_panel(runs):
    proc = runs["first"]
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OVERALL: PASS" in proc.stdout
    assert "Tradable panel common inception: 2005-01-03" in proc.stdout
    assert "required 10" in proc.stdout
    assert "(not written: --no-report)" in proc.stdout


def test_frozen_constants_are_pinned():
    assert MIN_FOLDS == 10
    assert REQUIRED_BUSINESS_DAYS == 3906
    assert COMMON_INCEPTION_DEADLINE == "2011-10-20"
    assert TRADABLE == ("TLT", "ZN=F", "ZT=F")
    assert CURVE == ("^FVX", "^TNX", "^TYX")
    assert SHORT_RATE == "^IRX"
    assert FILE_FOR["ZN=F"] == "ZN-F.parquet"
    assert FILE_FOR["ZB=F"] == "ZB-F.parquet"
    assert CACHE_FILES == {"TLT": "TLT.parquet", "ZB=F": "ZB-F.parquet"}
    assert set(FETCH_SYMBOLS) == set(FILE_FOR)


def test_tradable_panel_satisfies_the_gate(payload):
    gate = payload["gate"]
    tradable = payload["tradable"]
    assert gate["gate_passed"] is True
    assert gate["futures_continuous"] is True
    assert gate["curve_covers_tradable_span"] is True
    assert gate["cache_overlap_identical"] is True
    assert tradable["common_inception"] == "2005-01-03"
    assert tradable["business_days"] >= REQUIRED_BUSINESS_DAYS
    assert gate["business_day_folds"] >= MIN_FOLDS
    assert gate["session_calendar_folds"] >= MIN_FOLDS
    assert gate["inception_before_deadline"] is True


def test_legacy_cache_panel_is_the_2015_fetch_window(payload):
    legacy = payload["legacy_cache"]
    gate = payload["gate"]
    assert legacy["common_inception"] == "2015-01-02"
    assert gate["legacy_cache"]["business_day_folds"] < MIN_FOLDS
    assert legacy["business_day_folds"] < MIN_FOLDS


def test_cache_overlap_is_identical_on_both_cached_instruments(payload):
    rows = {row["symbol"]: row for row in payload["cache_comparison"]}
    assert set(rows) == {"TLT", "ZB=F"}
    for row in rows.values():
        assert row["cache_present"] is True
        assert row["overlap_sessions"] == row["identical_sessions"]
        assert row["max_abs_diff"] <= 1e-9
    # ZB=F is the 30-year future; its upstream series extends the 2015 cache.
    assert rows["ZB=F"]["extension_sessions"] > 0
    assert rows["ZB=F"]["extension_first"] == "2005-01-03"


def test_curve_and_short_rate_are_measured(payload):
    curve = payload["curve"]
    short = payload["short_rate"]
    assert curve["common_inception"] == "2005-01-03"
    assert curve["business_day_folds"] >= MIN_FOLDS
    assert short["common_inception"] == "2005-01-03"


def test_results_are_deterministic_across_two_runs(runs):
    assert runs["second"].returncode == 0
    assert runs["first"].stdout == runs["second"].stdout


def test_tool_does_not_write_tracked_artifacts(runs):
    assert runs["artifacts_after"] == runs["artifacts_before"]


def test_data_and_config_are_byte_identical_before_and_after(runs):
    assert runs["data_after"] == runs["data_before"]
    assert runs["config_after"] == runs["config_before"]


def test_working_tree_under_data_and_config_is_clean():
    result = subprocess.run(
        ["git", "status", "--porcelain", "data/", "config/"],
        check=False,
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == ""


def test_the_records_state_the_data_ready_verdict():
    assert OUT_REPORT.exists()
    assert OUT_EXP.exists()
    report = OUT_REPORT.read_text(encoding="utf-8")
    experiment = OUT_EXP.read_text(encoding="utf-8")
    for text in (report, experiment):
        assert "DATA_READY" in text
        assert "2005-01-03" in text
        assert "2015-01-02" in text
        assert "not a rejection" in text


def test_the_measurement_tool_never_fetches():
    source = (REPO / TOOL).read_text(encoding="utf-8")
    assert "import yfinance" not in source
    assert "yf.download" not in source


def test_scratch_fetch_is_regenerated_outside_the_repo():
    fetch_source = (REPO / FETCH_TOOL).read_text(encoding="utf-8")
    assert "_guard_out_dir" in fetch_source
    assert "refusing to write inside the repository" in fetch_source
    assert "rates_duration_fetch_report.json" in fetch_source
    assert not Path("/tmp/scratchpad/rates_duration_fetch").resolve().is_relative_to(
        REPO
    )