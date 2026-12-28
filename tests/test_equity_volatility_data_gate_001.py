"""Regression tests for the equity_volatility data gate (Cycle 953).

The tool (`research/equity_volatility_data_gate_001.py`) measures the data gate
for the `equity_volatility` segment on **upstream** history fetched into a
scratch directory by `research/equity_volatility_data_gate_fetch.py`. It
publishes no trading verdict and writes nothing under `data/` or `config/`.

The expected outcome is a BLOCKED gate: the only tradable two-maturity VIX
pair (`VXX`/`VXZ`) incepts at 2018-01-25 and supports zero folds of the
frozen 10y/12m/6m design, far below the ten-fold minimum. The tests pin that
measurement, the read-only guarantee, determinism and the committed records.

The tool is exercised with ``--no-report`` so that running the tests never
rewrites a tracked artifact.

The measurement tool reads a scratch fetch produced by
``research/equity_volatility_data_gate_fetch.py`` into
``/tmp/scratchpad/volatility_fetch``. That fetch is not a tracked artifact,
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

from research.equity_volatility_data_gate_001 import (
    COMMON_INCEPTION_DEADLINE,
    CURVE_PAIR,
    DEFAULT_SCRATCH_DIR,
    MIN_FOLDS,
    REQUIRED_BUSINESS_DAYS,
    SYMBOLS,
    GateError,
    evaluate,
    fingerprint,
    fmt,
    load_price_frame,
    measure_symbol,
    panel_measurement,
    render_experiment,
    render_report,
    session_splits,
    sha256_file,
)

TOOL = "research/equity_volatility_data_gate_001.py"
FETCH_TOOL = "research/equity_volatility_data_gate_fetch.py"
SOURCE = REPO / TOOL
OUT_REPORT = REPO / "research" / "reports" / "equity_volatility_001_data_gate.md"
OUT_EXP = REPO / "research" / "experiments" / "equity_volatility_001_data_gate.md"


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
            rel: _sha256(REPO / rel)
            for rel in (str(OUT_REPORT), str(OUT_EXP))
        },
    }


@pytest.fixture(scope="module")
def payload() -> dict:
    """The tool's own payload, computed in memory (no file is written)."""
    return evaluate()


def test_tool_fails_closed_on_blocked_gate(runs):
    proc = runs["first"]
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "OVERALL: BLOCKED" in proc.stdout
    assert "Curve common inception: 2018-01-25" in proc.stdout
    assert "required 10" in proc.stdout
    assert "(not written: --no-report)" in proc.stdout


def test_tool_prints_every_check(runs):
    lines = [ln for ln in runs["first"].stdout.splitlines() if ln.startswith("  [")]
    assert lines, "the tool printed no checks"
    assert all("PASS" in ln or "FAIL" in ln for ln in lines), lines


def test_results_are_deterministic_across_two_runs(runs):
    assert runs["second"].returncode == 1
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


def test_frozen_constants_are_pinned():
    assert MIN_FOLDS == 10
    assert REQUIRED_BUSINESS_DAYS == 3906
    assert COMMON_INCEPTION_DEADLINE == "2011-10-20"
    assert set(SYMBOLS) == {"^VIX", "VXX", "VXZ", "VIXY", "UVXY"}
    assert CURVE_PAIR == ("VXX", "VXZ")


def test_curve_panel_is_blocked_with_zero_folds(payload):
    gate = payload["gate"]
    curve = payload["curve"]
    assert curve["common_inception"] == "2018-01-25"
    assert gate["business_day_folds"] == 0
    assert gate["session_calendar_folds"] == 0
    assert gate["business_days"] < REQUIRED_BUSINESS_DAYS
    assert gate["inception_before_deadline"] is False
    assert gate["gate_passed"] is False


def test_vix_index_agrees_with_the_committed_cache(payload):
    row = next(r for r in payload["cache_comparison"] if r["symbol"] == "^VIX")
    assert row["cache_present"] is True
    assert row["overlap_sessions"] == row["identical_sessions"]
    assert row["cache_first"] == "1993-01-04"


def test_the_records_state_the_block(payload):
    report = render_report(payload, payload["checks"])
    experiment = render_experiment(payload, payload["checks"])
    for text in (report, experiment):
        assert "BLOCKED" in text
        assert "2018-01-25" in text
        assert "Blocked by data/infrastructure" in text


def test_the_committed_records_carry_the_block():
    assert OUT_REPORT.exists()
    assert OUT_EXP.exists()
    report = OUT_REPORT.read_text(encoding="utf-8")
    experiment = OUT_EXP.read_text(encoding="utf-8")
    assert "BLOCKED" in report
    assert "BLOCKED" in experiment
    assert "2018-01-25" in report
    assert "2018-01-25" in experiment


def test_the_measurement_tool_never_fetches():
    source = SOURCE.read_text(encoding="utf-8")
    assert "import yfinance" not in source
    assert "yf.download" not in source


def test_scratch_fetch_is_regenerated_outside_the_repo():
    fetch_source = (REPO / FETCH_TOOL).read_text(encoding="utf-8")
    assert "_guard_out_dir" in fetch_source
    assert "refusing to write inside the repository" in fetch_source
    assert DEFAULT_SCRATCH_DIR == Path("/tmp/scratchpad/volatility_fetch")
    assert not DEFAULT_SCRATCH_DIR.resolve().is_relative_to(REPO)

# Synthetic offline tests for the pure helpers (no scratch fetch required).

def test_sha256_file_round_trips(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    import hashlib
    assert sha256_file(p) == hashlib.sha256(b"abc").hexdigest()


def test_fingerprint_empty_for_missing_root(tmp_path):
    assert fingerprint(tmp_path / "nope") == {}


def test_fingerprint_records_files(tmp_path):
    root = REPO / ".tmp_fingerprint_probe"
    root.mkdir(exist_ok=True)
    try:
        (root / "a.txt").write_text("hi")
        out = fingerprint(root)
        assert len(out) == 1
        assert next(iter(out.values())) == hashlib.sha256(b"hi").hexdigest()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def test_load_price_frame_normalises_naive_index(tmp_path):
    import pandas as pd
    df = pd.DataFrame({"Close": [1.0, 2.0]}, index=pd.to_datetime(["2020-01-02", "2020-01-03"]))
    path = tmp_path / "f.parquet"
    df.to_parquet(path)
    out = load_price_frame(path)
    assert out.index.tz is not None
    assert "Close" in out.columns


def test_load_price_frame_requires_close(tmp_path):
    import pandas as pd
    df = pd.DataFrame({"Open": [1.0]}, index=pd.to_datetime(["2020-01-02"]))
    path = tmp_path / "f.parquet"
    df.to_parquet(path)
    with pytest.raises(GateError):
        load_price_frame(path)


def test_measure_symbol_counts(tmp_path):
    import pandas as pd
    idx = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"])
    df = pd.DataFrame({"Close": [10.0, 11.0, 12.0]}, index=idx)
    out = measure_symbol("X", df)
    assert out["symbol"] == "X"
    assert out["rows"] == 3
    assert out["close_rows"] == 3
    assert out["missing_prices"] == 0


def test_measure_symbol_uses_valid_close_window(tmp_path):
    import pandas as pd
    idx = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])
    df = pd.DataFrame({"Close": [10.0, 11.0, 12.0, float("nan")]}, index=idx)
    out = measure_symbol("X", df)
    assert out["rows"] == 4
    assert out["close_rows"] == 3
    assert out["missing_prices"] == 0
    assert out["trailing_incomplete_rows"] == 1
    assert out["first"] == "2020-01-02"
    assert out["last"] == "2020-01-06"


def test_measure_symbol_counts_interior_missing_not_trailing():
    import pandas as pd
    idx = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])
    df = pd.DataFrame(
        {"Close": [10.0, float("nan"), 12.0, float("nan")]}, index=idx
    )
    out = measure_symbol("X", df)
    assert out["rows"] == 4
    assert out["close_rows"] == 2
    assert out["missing_prices"] == 1
    assert out["trailing_incomplete_rows"] == 1
    assert out["first"] == "2020-01-02"
    assert out["last"] == "2020-01-06"


def test_panel_measurement_ignores_trailing_nan_close_session():
    import pandas as pd
    idx = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]).tz_localize("UTC")
    with_nan_idx = idx.append(pd.DatetimeIndex([pd.Timestamp("2020-01-07", tz="UTC")]))
    with_nan = pd.DataFrame(
        {"Close": [1.0, 2.0, 3.0, float("nan")]},
        index=with_nan_idx,
    )
    clean = pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=idx)
    out = panel_measurement({"A": with_nan, "B": clean})
    assert out["common_end"] == "2020-01-06"
    assert out["session_count"] == 3


def test_session_splits_too_short():
    import pandas as pd
    sessions = pd.DatetimeIndex(pd.to_datetime(["2020-01-02"]))
    assert session_splits(sessions) == []


def test_panel_measurement_basic():
    import pandas as pd
    idx = pd.to_datetime(["2020-01-02", "2020-01-03"]).tz_localize("UTC")
    frames = {"A": pd.DataFrame({"Close": [1.0, 2.0]}, index=idx)}
    out = panel_measurement(frames)
    assert "common_inception" in out
    assert out["symbols"] == ("A",)


def test_sha256_file_empty_and_known_vector(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    assert sha256_file(p) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    p2 = tmp_path / "abc.bin"
    p2.write_bytes(b"abc")
    assert sha256_file(p2) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_fingerprint_missing_root(tmp_path, monkeypatch):
    import research.equity_volatility_data_gate_001 as m
    monkeypatch.setattr(m, "REPO_ROOT", tmp_path)
    assert fingerprint(tmp_path / "nope") == {}


def test_load_price_frame_missing_close(tmp_path):
    import pandas as pd
    p = tmp_path / "x.parquet"
    pd.DataFrame({"Open": [1.0, 2.0]}).to_parquet(p)
    with pytest.raises(GateError):
        load_price_frame(p)


def test_load_price_frame_naive_to_utc(tmp_path):
    import pandas as pd
    idx = pd.to_datetime(["2020-01-01", "2020-01-02"])
    df = pd.DataFrame({"Close": [1.0, 2.0]}, index=idx)
    p = tmp_path / "x.parquet"
    df.to_parquet(p)
    out = load_price_frame(p)
    assert str(out.index.tz) == "UTC"
    assert out.index.is_monotonic_increasing


def test_fmt_none_nan():
    assert fmt(float("nan")) == "-"
    assert fmt(None) == "-"


def test_fmt_rounding():
    assert fmt(1.23456789, 3) == "1.235"


def test_session_splits_too_short_bdate():
    import pandas as pd
    idx = pd.bdate_range("2020-01-01", periods=5, tz="UTC")
    assert session_splits(idx) == []


def test_sha256_file_empty(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    assert sha256_file(p) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
