"""Offline tests for the Cycle 884 roll-visibility diagnostic.

No network access and no writes to ``data/`` or ``config/``: the tests
exercise the pure helpers of ``research/futures_roll_visibility.py`` and one
integration path that reads the committed futures caches and checks that the
externally verified 2026-09 roll is detected and that each product's modal
roll spacing reproduces its contract cycle.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.futures_roll_visibility as frv


def _ratio(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.bdate_range("2024-01-01", periods=len(values)))


# ======================================================================
# Pure helpers
# ======================================================================
def test_volume_ratio_is_point_in_time() -> None:
    """A session's own volume must not enter its own ratio."""
    volume = pd.Series([100.0] * 30 + [10_000.0])
    ratio = frv.volume_ratio(volume)
    # the last session's ratio uses the preceding 30 sessions only
    assert ratio.iloc[-1] == pytest.approx(10_000.0 / 100.0, rel=1e-9)
    # and the spike does not change the ratio of the previous session
    assert ratio.iloc[-2] == pytest.approx(1.0, rel=1e-9)


def test_volume_ratio_ignores_non_finite_medians() -> None:
    volume = pd.Series([float("nan")] * 5 + [100.0] * 40)
    ratio = frv.volume_ratio(volume)
    assert np.isnan(ratio.iloc[0])
    assert ratio.iloc[-1] == pytest.approx(1.0, rel=1e-9)


def test_detect_roll_events_finds_run_off_then_recovery() -> None:
    """A run-off followed by a recovery yields one event; the roll is next."""
    ratio = _ratio([1.0] * 10 + [0.4, 0.3, 1.5] + [1.1] * 6)
    events = frv.detect_roll_events(ratio)
    assert len(events) == 1
    row = events.iloc[0]
    assert row["trough_ratio"] == pytest.approx(0.3)
    assert row["recovery_ratio"] == pytest.approx(1.5)
    # the expiry session is the recovery session, the roll the session after
    assert row["expiry_date"] == ratio.index[12]
    assert row["roll_date"] == ratio.index[13]


def test_detect_roll_events_ignores_a_quiet_series() -> None:
    ratio = _ratio([1.0] * 30)
    assert frv.detect_roll_events(ratio).empty


def test_detect_roll_events_requires_the_volume_to_stay_recovered() -> None:
    """A transient spike that immediately collapses is not an expiry session.

    The run-off's local minimum is the 0.2 session, and the detector waits
    for the *sustained* recovery (1.1) instead of taking the transient 1.5
    spike, whose very next session collapses.
    """
    ratio = _ratio([1.0] * 10 + [0.4, 0.3, 1.5, 0.2] + [1.1] * 6)
    events = frv.detect_roll_events(ratio)
    assert len(events) == 1
    row = events.iloc[0]
    assert row["trough_ratio"] == pytest.approx(0.2)
    assert row["recovery_ratio"] == pytest.approx(1.1)
    assert row["expiry_date"] == ratio.index[14]
    assert row["roll_date"] == ratio.index[15]


def test_event_spacings_and_cycle_consistency() -> None:
    events = pd.DataFrame(
        {
            "roll_date": pd.to_datetime(["2024-01-10", "2024-02-09", "2024-04-08"]),
            "expiry_date": pd.to_datetime(["2024-01-09", "2024-02-08", "2024-04-07"]),
        }
    )
    spacings = frv.event_spacings(events)
    assert list(spacings) == [30.0, 59.0]
    assert frv.cycle_consistency(spacings, (25, 35)) == pytest.approx(0.5)
    assert frv.cycle_consistency(spacings, (80, 100)) == pytest.approx(0.0)
    assert frv.modal_spacing(spacings) == (30, 1)


def test_annualized_roll_count() -> None:
    """Twelve monthly events are annualized over the first-to-last span."""
    events = pd.DataFrame(
        {
            "roll_date": pd.to_datetime(
                [f"2024-{month:02d}-10" for month in range(1, 13)]
            )
        }
    )
    days = (events["roll_date"].iloc[-1] - events["roll_date"].iloc[0]).days
    assert days == 335
    assert frv.annualized_roll_count(events) == pytest.approx(
        12 * 365.25 / 335, rel=1e-9
    )


def test_block_bootstrap_is_deterministic() -> None:
    values = np.random.default_rng(7).normal(0.0, 0.004, 1200)
    a = frv.block_bootstrap_annualized_gap(values)
    b = frv.block_bootstrap_annualized_gap(values)
    assert a == b
    assert a["draws"] == frv.BOOTSTRAP_DRAWS
    assert a["ci_low"] <= a["mean"] <= a["ci_high"]


def test_block_bootstrap_refuses_a_short_series() -> None:
    out = frv.block_bootstrap_annualized_gap(np.zeros(10))
    assert out["draws"] == 0
    assert np.isnan(out["ci_low"])


def test_aggregate_roll_effect_uses_the_cached_spot_proxy() -> None:
    """The gold leg's aggregate roll effect is measurable but not significant."""
    result = frv.measure_aggregate_roll_effect("GC-F", "GLD")
    assert result["proxy_symbol"] == "GLD"
    assert result["sessions"] > 2500
    assert np.isfinite(result["annualized_gap"])
    boot = result["bootstrap"]
    assert boot["ci_low"] <= result["annualized_gap"] <= boot["ci_high"]
    # the interval contains zero: the effect is not distinguishable from zero
    assert result["distinguishable_from_zero"] is False


# ======================================================================
# Integration against the committed cache
# ======================================================================
def test_committed_cache_reproduces_the_verified_roll() -> None:
    """The externally verified 2026-09 roll must be found in the cache."""
    summary = frv.summarize_series(frv.GROUND_TRUTH_SYMBOL)
    check = frv.ground_truth_check(summary)
    assert check["applicable"] is True
    assert check["expiry_detected"] is True
    assert check["roll_detected"] is True
    assert check["pass"] is True


@pytest.mark.parametrize("symbol", frv.FUTURES_SYMBOLS)
def test_modal_spacing_reproduces_the_contract_cycle(symbol: str) -> None:
    summary = frv.summarize_series(symbol)
    low, high = frv.CYCLE_WINDOW_DAYS[symbol]
    assert len(summary.events) >= frv.MIN_EVENTS_PER_SERIES
    assert low <= summary.modal_days <= high
    assert summary.modal_count >= 3


def test_diagnostic_does_not_touch_data_or_config() -> None:
    before = frv.directory_fingerprint([REPO_ROOT / "data", REPO_ROOT / "config"])
    for symbol in frv.FUTURES_SYMBOLS:
        frv.summarize_series(symbol)
    after = frv.directory_fingerprint([REPO_ROOT / "data", REPO_ROOT / "config"])
    assert before == after


# ======================================================================
# Synthetic edge cases for the pure helpers (no cache, no network)
# ======================================================================
def test_volume_ratio_constant_series_is_unity_after_min_periods() -> None:
    volume = pd.Series([5.0] * 100)
    ratio = frv.volume_ratio(volume)
    assert ratio.iloc[:20].isna().all()
    assert ratio.iloc[20:].eq(1.0).all()


def test_volume_ratio_zero_median_yields_nan_instead_of_inf() -> None:
    volume = pd.Series([0.0] * 30 + [100.0] * 40)
    ratio = frv.volume_ratio(volume)
    assert np.isnan(ratio.iloc[30])
    assert ratio.iloc[60] == 2.0


def test_volume_ratio_all_nan_input_is_all_nan() -> None:
    ratio = frv.volume_ratio(pd.Series([float("nan")] * 100))
    assert ratio.isna().all()


def test_detect_roll_events_runoff_at_tail_yields_no_event() -> None:
    ratio = _ratio([1.0] * 25 + [0.4, 0.3])
    assert frv.detect_roll_events(ratio).empty


def test_detect_roll_events_all_nan_ratio_yields_no_event() -> None:
    ratio = _ratio([float("nan")] * 30)
    assert frv.detect_roll_events(ratio).empty


def test_detect_roll_events_hold_window_one_short_yields_no_event() -> None:
    values = [1.0] * 10 + [0.4, 0.3, 1.5, 1.5, 1.5, 0.2, 0.4, 0.4, 0.4, 0.4]
    assert frv.detect_roll_events(_ratio(values)).empty


def test_detect_roll_events_two_cycles_yield_two_events() -> None:
    values = (
        [1.0] * 10
        + [0.4, 0.3, 1.5, 1.5, 1.5, 1.5]
        + [1.0] * 5
        + [0.5, 0.2, 1.2, 1.2, 1.2, 1.2]
    )
    events = frv.detect_roll_events(_ratio(values))
    assert len(events) == 2
    assert events.iloc[0]["trough_ratio"] == pytest.approx(0.3)
    assert events.iloc[0]["recovery_ratio"] == pytest.approx(1.5)
    assert events.iloc[1]["trough_ratio"] == pytest.approx(0.2)
    assert events.iloc[1]["recovery_ratio"] == pytest.approx(1.2)


def test_detect_roll_events_custom_parameter_branches() -> None:
    values = [1.0] * 6 + [0.7, 0.6, 1.3, 1.3, 1.0] + [1.0] * 6
    ratio = _ratio(values)
    events = frv.detect_roll_events(
        ratio,
        trough_ratio=0.8,
        recovery_ratio=1.1,
        hold_ratio=0.9,
        hold_sessions=2,
        max_lookahead=4,
    )
    assert len(events) == 1
    assert events.iloc[0]["trough_ratio"] == pytest.approx(0.6)
    assert events.iloc[0]["recovery_ratio"] == pytest.approx(1.3)
    # no sustained recovery within the lookahead: nothing detected
    assert frv.detect_roll_events(ratio, recovery_ratio=2.0).empty


def test_event_spacings_single_event_and_empty() -> None:
    single = pd.DataFrame({"roll_date": pd.to_datetime(["2024-01-10"])})
    assert frv.event_spacings(single).size == 0
    empty = pd.DataFrame({"roll_date": pd.DatetimeIndex([])})
    assert frv.event_spacings(empty).size == 0


def test_cycle_consistency_empty_and_boundaries() -> None:
    assert np.isnan(frv.cycle_consistency(np.array([], dtype=float), (25, 35)))
    assert frv.cycle_consistency(np.array([30.0, 30.0]), (25, 35)) == pytest.approx(1.0)
    assert frv.cycle_consistency(np.array([10.0, 100.0]), (25, 35)) == pytest.approx(0.0)
    assert frv.cycle_consistency(np.array([25.0, 35.0]), (25, 35)) == pytest.approx(1.0)


def test_modal_spacing_single_and_tie() -> None:
    assert frv.modal_spacing(np.array([30.0])) == (30, 1)
    assert frv.modal_spacing(np.array([30.0, 30.0, 60.0, 60.0])) == (30, 2)
    assert frv.modal_spacing(np.array([], dtype=float)) == (0, 0)


def test_annualized_roll_count_degenerate() -> None:
    one = pd.DataFrame({"roll_date": pd.to_datetime(["2024-01-10"])})
    assert np.isnan(frv.annualized_roll_count(one))
    same_day = pd.DataFrame({"roll_date": pd.to_datetime(["2024-01-10", "2024-01-10"])})
    assert np.isnan(frv.annualized_roll_count(same_day))
    apart = pd.DataFrame({"roll_date": pd.to_datetime(["2024-01-10", "2024-02-09"])})
    assert frv.annualized_roll_count(apart) == pytest.approx(2 * 365.25 / 30, rel=1e-9)


def test_block_bootstrap_constant_series_and_draw_boundary() -> None:
    values = np.zeros(300)
    a = frv.block_bootstrap_annualized_gap(values)
    assert a["draws"] == frv.BOOTSTRAP_DRAWS
    assert a["mean"] == 0.0 and a["sd"] == 0.0
    assert a["ci_low"] == 0.0 and a["ci_high"] == 0.0
    assert a["ci_low"] <= a["mean"] <= a["ci_high"]
    short = frv.block_bootstrap_annualized_gap(
        np.zeros(2 * frv.BOOTSTRAP_BLOCK_SESSIONS - 1)
    )
    assert short["draws"] == 0 and np.isnan(short["ci_low"])
    exact = frv.block_bootstrap_annualized_gap(
        np.zeros(2 * frv.BOOTSTRAP_BLOCK_SESSIONS)
    )
    assert exact["draws"] == frv.BOOTSTRAP_DRAWS


def test_sha256_file_known_vector_and_missing(tmp_path) -> None:
    p = tmp_path / "hello.txt"
    p.write_bytes(b"hello")
    assert (
        frv.sha256_file(p)
        == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )
    with pytest.raises(FileNotFoundError):
        frv.sha256_file(tmp_path / "does_not_exist.parquet")


def test_directory_fingerprint_missing_root_and_nested(tmp_path, monkeypatch) -> None:
    root = tmp_path / "data"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "deep.parquet").write_bytes(b"x")
    (root / "top.parquet").write_bytes(b"y")
    monkeypatch.setattr(frv, "REPO_ROOT", tmp_path)
    fp = frv.directory_fingerprint([root])
    assert set(fp) == {"data/sub/deep.parquet", "data/top.parquet"}
    assert frv.directory_fingerprint([tmp_path / "missing"]) == {}


def test_load_cached_series_missing_file_and_normalize(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(frv, "RAW_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="missing committed price cache"):
        frv.load_cached_series("XXX")
    idx = pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-01", "2024-01-02"])
    df = pd.DataFrame(
        {
            "Open": [1.0, 2.0, 2.0, 3.0],
            "High": [2.0, 3.0, 3.0, 4.0],
            "Low": [0.0, 1.0, 1.0, 2.0],
            "Close": [1.5, 2.5, 9.9, 3.5],
            "Volume": [100.0, 200.0, 200.0, 300.0],
            "Extra": [7, 8, 9, 10],
        },
        index=idx,
    )
    df.to_parquet(tmp_path / "GC-F.parquet")
    out = frv.load_cached_series("GC-F")
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert str(out.index.tz) == "UTC"
    assert out.index.is_monotonic_increasing and out.index.is_unique
    assert len(out) == 3
    assert out.loc[pd.Timestamp("2024-01-01", tz="UTC"), "Close"] == 2.5


def test_ground_truth_check_not_applicable_and_missed_roll() -> None:
    summary = frv.SeriesSummary(
        symbol="NG-F",
        label="x",
        sessions=10,
        start="2024-01-01",
        end="2024-01-10",
        events=pd.DataFrame({"roll_date": [], "expiry_date": []}),
        spacings=np.array([], dtype=float),
        consistency=0.0,
        modal_days=0,
        modal_count=0,
        rolls_per_year=0.0,
        cycle_label="m",
        cycle_window=(25, 35),
    )
    assert frv.ground_truth_check(summary) == {"applicable": False}
    cl = frv.SeriesSummary(
        symbol="CL-F",
        label="x",
        sessions=10,
        start="2024-01-01",
        end="2024-01-10",
        events=pd.DataFrame(
            {
                "roll_date": pd.to_datetime(["2024-01-10"]),
                "expiry_date": pd.to_datetime(["2024-01-09"]),
            }
        ),
        spacings=np.array([], dtype=float),
        consistency=0.0,
        modal_days=0,
        modal_count=0,
        rolls_per_year=0.0,
        cycle_label="m",
        cycle_window=(25, 35),
    )
    check = frv.ground_truth_check(cl)
    assert check["applicable"] is True
    assert check["expiry_detected"] is False
    assert check["roll_detected"] is False
    assert check["pass"] is False


def test_build_report_renders_checks_and_sections() -> None:
    summary = frv.SeriesSummary(
        symbol="CL-F",
        label="x",
        sessions=10,
        start="2024-01-01",
        end="2024-01-10",
        events=pd.DataFrame({"roll_date": [], "expiry_date": []}),
        spacings=np.array([], dtype=float),
        consistency=0.0,
        modal_days=0,
        modal_count=0,
        rolls_per_year=0.0,
        cycle_label="m",
        cycle_window=(25, 35),
    )
    checks = [{"name": "widget check", "pass": True, "detail": "all good"}]
    report = frv.build_report([summary], checks)
    assert "# Roll-Date Visibility" in report
    assert "## 1. Question and pass criteria" in report
    assert "| widget check | PASS — all good |" in report
    assert report.count("**Generated:**") == 1


def test_measure_aggregate_roll_effect_monkeypatched_deterministic(
    monkeypatch,
) -> None:
    n = 300
    idx = pd.bdate_range("2024-01-01", periods=n)
    chain = pd.DataFrame({"Close": 1.001 ** np.arange(n)}, index=idx)
    spot = pd.DataFrame({"Close": 1.0}, index=idx)

    def fake_load(symbol: str) -> pd.DataFrame:
        return chain if symbol == "GC-F" else spot

    monkeypatch.setattr(frv, "load_cached_series", fake_load)
    a = frv.measure_aggregate_roll_effect("GC-F", "GLD")
    b = frv.measure_aggregate_roll_effect("GC-F", "GLD")
    assert a == b
    assert a["sessions"] == n
    assert a["bootstrap"]["draws"] == frv.BOOTSTRAP_DRAWS
    boot = a["bootstrap"]
    assert boot["ci_low"] - 1e-4 <= boot["mean"] <= boot["ci_high"] + 1e-4
