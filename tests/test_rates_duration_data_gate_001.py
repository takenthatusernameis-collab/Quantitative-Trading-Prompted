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

import pandas as pd
import pytest

import research.rates_duration_data_gate_001 as mod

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


# --- Synthetic offline tests for the pure helpers (no scratch fetch, no network) ---


def _price_frame(rows: list[tuple[str, float]]) -> pd.DataFrame:
    """Build a Close-only frame from (date, close) rows.

    The index is normalized to naive-free UTC, matching what
    ``mod.load_frame`` produces for committed/fetched frames, so the
    tz-aware comparisons inside ``panel_measurement`` and
    ``compare_with_cache`` do not raise.
    """
    index = pd.DatetimeIndex([pd.Timestamp(r[0]) for r in rows]).tz_localize("UTC")
    return pd.DataFrame({"Close": [r[1] for r in rows]}, index=index)


def _write_parquet(root: Path, name: str, frame: pd.DataFrame) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    frame.to_parquet(path)
    return path


class TestMeasurePrice:
    """Tests for ``measure_price`` integrity counters and fail-closed edges."""

    def test_basic_counts_and_bounds(self):
        frame = _price_frame(
            [
                ("2020-01-02", 100.0),
                ("2020-01-03", 110.0),
                ("2020-01-06", 90.0),
            ]
        )
        out = mod.measure_price("TLT", frame)
        assert out["symbol"] == "TLT"
        assert out["rows"] == 3
        assert out["close_rows"] == 3
        assert out["first"] == "2020-01-02"
        assert out["last"] == "2020-01-06"
        assert out["missing_prices"] == 0
        assert out["dup_timestamps"] == 0
        assert out["non_positive_prices"] == 0
        assert out["first_close"] == 100.0
        assert out["last_close"] == 90.0
        assert 0.18 < out["max_abs_1d_return"] < 0.19
        assert out["jumps_gt_3pct"] == 2

    def test_non_positive_close_counted(self):
        frame = _price_frame(
            [
                ("2020-01-02", 100.0),
                ("2020-01-03", 0.0),
                ("2020-01-06", -5.0),
            ]
        )
        out = mod.measure_price("ZN=F", frame)
        assert out["non_positive_prices"] == 2
        assert out["close_rows"] == 3

    def test_missing_close_dropped_from_close_rows(self):
        frame = _price_frame(
            [
                ("2020-01-02", 100.0),
                ("2020-01-03", float("nan")),
                ("2020-01-06", 110.0),
            ]
        )
        out = mod.measure_price("ZT=F", frame)
        assert out["rows"] == 3
        assert out["close_rows"] == 2
        assert out["missing_prices"] == 1

    def test_single_row_has_nan_max_return(self):
        frame = _price_frame([("2020-01-02", 100.0)])
        out = mod.measure_price("TLT", frame)
        assert pd.isna(out["max_abs_1d_return"])
        assert out["jumps_gt_3pct"] == 0

    def test_duplicate_timestamps_counted(self):
        frame = _price_frame(
            [
                ("2020-01-02", 100.0),
                ("2020-01-02", 101.0),
                ("2020-01-03", 102.0),
            ]
        )
        out = mod.measure_price("TLT", frame)
        assert out["dup_timestamps"] == 1


class TestMeasureYield:
    """Tests for ``measure_yield`` integrity counters and range checks."""

    def test_in_range_no_outliers(self):
        frame = _price_frame(
            [
                ("2020-01-02", 2.0),
                ("2020-01-03", 2.5),
                ("2020-01-06", 3.0),
            ]
        )
        out = mod.measure_yield("^FVX", frame)
        assert out["value_rows"] == 3
        assert out["missing_values"] == 0
        assert out["non_finite"] == 0
        assert out["outside_plausible_range"] == 0
        assert out["outliers_gt_25pct"] == 0
        assert out["min_value"] == 2.0
        assert out["max_value"] == 3.0

    def test_non_finite_and_out_of_range_counted(self):
        frame = pd.DataFrame(
            {"Close": [2.0, float("inf"), -10.0, 50.0, 3.0]},
            index=pd.DatetimeIndex(
                [
                    pd.Timestamp("2020-01-02"),
                    pd.Timestamp("2020-01-03"),
                    pd.Timestamp("2020-01-06"),
                    pd.Timestamp("2020-01-07"),
                    pd.Timestamp("2020-01-08"),
                ]
            ),
        )
        out = mod.measure_yield("^TNX", frame)
        assert out["non_finite"] == 1
        assert out["outside_plausible_range"] == 2
        assert out["value_rows"] == 4


class TestSessionSplits:
    """Tests for the session-calendar split generator."""

    def test_too_short_returns_empty(self):
        sessions = pd.DatetimeIndex(pd.bdate_range("2020-01-02", periods=10))
        assert mod.session_splits(sessions) == []

    def test_enough_sessions_yields_folds(self):
        sessions = pd.DatetimeIndex(pd.bdate_range("2000-01-01", "2012-01-01"))
        folds = mod.session_splits(sessions)
        assert len(folds) >= 1
        assert set(folds[0]) == {
            "fold",
            "train_start",
            "train_end",
            "test_start",
            "test_end",
        }


class TestCompareWithCache:
    """Tests for the committed-cache comparison, including the absent branches."""

    def test_symbol_not_cached_returns_absent(self, tmp_path):
        frame = _price_frame([("2020-01-02", 100.0)])
        out = mod.compare_with_cache("^FVX", frame, tmp_path / "raw")
        assert out["cache_present"] is False
        assert out["symbol"] == "^FVX"
        assert out["overlap_sessions"] == 0

    def test_cache_file_missing_returns_absent(self, tmp_path):
        frame = _price_frame([("2020-01-02", 100.0)])
        out = mod.compare_with_cache("TLT", frame, tmp_path / "raw")
        assert out["cache_present"] is False

    def test_identical_overlap_and_extension_before_cache(self, tmp_path):
        raw = tmp_path / "raw"
        _write_parquet(
            raw,
            "TLT.parquet",
            _price_frame(
                [
                    ("2020-01-06", 102.0),
                    ("2020-01-07", 103.0),
                ]
            ),
        )
        upstream = _price_frame(
            [
                ("2020-01-02", 100.0),
                ("2020-01-03", 101.0),
                ("2020-01-06", 102.0),
            ]
        )
        out = mod.compare_with_cache("TLT", upstream, raw)
        assert out["cache_present"] is True
        assert out["overlap_sessions"] == 1
        assert out["identical_sessions"] == 1
        assert out["max_abs_diff"] == 0.0
        assert out["extension_sessions"] == 2
        assert out["extension_first"] == "2020-01-02"
        assert out["extension_last"] == "2020-01-03"


class TestLoadFrame:
    """Tests for frame loading and index normalisation."""

    def test_requires_close_column(self, tmp_path):
        path = tmp_path / "f.parquet"
        pd.DataFrame(
            {"Open": [1.0]},
            index=pd.DatetimeIndex([pd.Timestamp("2020-01-02")]),
        ).to_parquet(path)
        with pytest.raises(mod.GateError):
            mod.load_frame(path)

    def test_normalises_naive_index_to_utc(self, tmp_path):
        path = tmp_path / "f.parquet"
        pd.DataFrame(
            {"Close": [1.0, 2.0]},
            index=pd.DatetimeIndex(
                [pd.Timestamp("2020-01-02"), pd.Timestamp("2020-01-03")]
            ),
        ).to_parquet(path)
        out = mod.load_frame(path)
        assert out.index.tz is not None
        assert str(out.index.tz) == "UTC"


class TestPanelMeasurement:
    """Tests for multi-instrument panel measurement."""

    def test_common_inception_is_latest_start(self):
        early = _price_frame(
            [
                ("2010-01-01", 1.0),
                ("2010-01-02", 2.0),
            ]
        )
        late = _price_frame(
            [
                ("2010-03-01", 3.0),
                ("2010-03-02", 4.0),
            ]
        )
        out = mod.panel_measurement({"A": early, "B": late})
        assert out["common_inception"] == "2010-03-01"

    def test_too_short_zero_folds(self):
        frame = _price_frame([("2020-01-02", 1.0), ("2020-01-03", 2.0)])
        out = mod.panel_measurement({"X": frame})
        assert out["business_day_folds"] == 0
        assert out["session_calendar_folds"] == 0