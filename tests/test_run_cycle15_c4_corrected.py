"""Regression tests for the pure helper contracts of research/run_cycle15_c4_corrected.py.

That module is the corrected Cycle-15 C4 sector-rotation re-execution runner. It
has zero dedicated test coverage (no test file and no references from tests/),
despite being cited in several experiment reports. These tests exercise only its
pure helpers (formatting, hashing, the month-end schedule, and the net-return /
turnover decomposition) with synthetic data; no canonical state, ``data/raw``,
or report is read or written.
"""

from __future__ import annotations

import hashlib

import pandas as pd
import pytest

from research import run_cycle15_c4_corrected as rc


def test_fmt_handles_none_strings_and_nonfinite():
    assert rc._fmt(None) == "N/A"
    assert rc._fmt("12.5") == "12.5"
    assert rc._fmt(float("nan")) == "N/A"
    assert rc._fmt(float("inf")) == "N/A"
    assert rc._fmt(float("-inf")) == "N/A"


def test_fmt_formats_finite_values_with_requested_precision():
    assert rc._fmt(1.23456, 2) == "1.23"
    assert rc._fmt(0.0, 4) == "0.0000"
    assert rc._fmt(-1.5, 1) == "-1.5"


def test_frame_hash_is_deterministic_and_index_sensitive():
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    h1 = rc._frame_hash(df)
    h2 = rc._frame_hash(df.copy())
    assert h1 == h2
    assert len(h1) == 16
    assert all(c in "0123456789abcdef" for c in h1)

    reordered = df.iloc[::-1]
    assert rc._frame_hash(reordered) != h1


def test_frame_hash_changes_with_values():
    df = pd.DataFrame({"a": [1.0, 2.0]})
    changed = pd.DataFrame({"a": [1.0, 2.5]})
    assert rc._frame_hash(changed) != rc._frame_hash(df)


def test_config_hash_is_twelve_hex_chars_and_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "REPO_ROOT", tmp_path)
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg = cfg_dir / "sectorrotation_candidate_001.yaml"
    cfg.write_text("universe: [XLK, XLC]\nlookback: 252\n")

    h1 = rc._config_hash()
    h2 = rc._config_hash()
    assert h1 == h2
    assert len(h1) == 12
    assert all(c in "0123456789abcdef" for c in h1)

    cfg.write_text("universe: [XLK, XLC]\nlookback: 189\n")
    assert rc._config_hash() != h1


def test_apply_monthly_schedule_carries_forward_and_zeroes_lead():
    idx = pd.to_datetime(
        ["2024-01-01", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"]
    )
    weights = pd.DataFrame(
        [[100.0, 200.0], [1.0, 2.0], [3.0, 4.0], [7.0, 8.0], [9.0, 10.0]],
        index=idx,
        columns=["A", "B"],
    )
    out = rc._apply_monthly_schedule(weights)

    assert list(out.columns) == ["A", "B"]
    # Before the first month-end there is no schedule to carry: zero.
    assert out.loc["2024-01-01"].tolist() == [0.0, 0.0]
    # Month-end rows are kept verbatim.
    assert out.loc["2024-01-31"].tolist() == [1.0, 2.0]
    assert out.loc["2024-02-29"].tolist() == [7.0, 8.0]
    # Intra-month rows are carried forward from the prior month-end.
    assert out.loc["2024-02-01"].tolist() == [1.0, 2.0]
    assert out.loc["2024-03-01"].tolist() == [7.0, 8.0]
    # Input is not mutated.
    assert weights.loc["2024-02-01"].tolist() == [3.0, 4.0]


def test_apply_monthly_schedule_handles_single_row_month_end():
    idx = pd.DatetimeIndex(["2024-02-29"])
    weights = pd.DataFrame([[5.0, 6.0]], index=idx, columns=["A", "B"])
    out = rc._apply_monthly_schedule(weights)
    assert out.loc["2024-02-29"].tolist() == [5.0, 6.0]


def test_net_returns_decomposes_gross_turnover_and_cost():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame(
        {
            "A": [110.0, 121.0],
            "B": [45.0, 54.0],
        },
        index=idx,
    )
    weights = pd.DataFrame(
        {
            "A": [0.0, 1.0],
            "B": [1.0, 1.0],
        },
        index=idx,
    )

    net_ret, weights_a, gross_ret, turnover = rc._net_returns(close, weights)

    assert list(weights_a.index) == list(idx)
    # First row: no prior weights, and pandas sum skips the NaN diff -> 0.
    assert turnover.iloc[0] == pytest.approx(0.0)
    assert gross_ret.iloc[0] == pytest.approx(0.0)
    assert net_ret.iloc[0] == pytest.approx(0.0)
    # Second row: gross = 1*0.10 + 1*0.20 = 0.30; turnover = |1-0| + |1-1| = 1.
    assert gross_ret.iloc[1] == pytest.approx(0.30)
    assert turnover.iloc[1] == pytest.approx(1.0)
    assert net_ret.iloc[1] == pytest.approx(0.30 - 1.0 * rc.TOTAL_COST)
    assert net_ret.iloc[1] == pytest.approx(0.2997)


def test_net_returns_intersects_close_and_weights_index():
    close_idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    weights_idx = pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 110.0, 121.0]}, index=close_idx)
    weights = pd.DataFrame({"A": [0.0, 0.0, 1.0]}, index=weights_idx)

    net_ret, weights_a, _, _ = rc._net_returns(close, weights)
    assert weights_a.index.equals(
        pd.DatetimeIndex(["2024-01-03", "2024-01-04"])
    )
    assert len(net_ret) == 2


def test_net_returns_handles_single_asset_and_zero_weight():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 105.0]}, index=idx)
    weights = pd.DataFrame({"A": [0.0, 0.0]}, index=idx)

    net_ret, _, gross_ret, turnover = rc._net_returns(close, weights)
    assert gross_ret.iloc[1] == pytest.approx(0.0)
    assert turnover.iloc[1] == pytest.approx(0.0)
    assert net_ret.iloc[1] == pytest.approx(0.0)


def test_net_returns_constant_prices_produce_zero_returns():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [50.0, 50.0], "B": [20.0, 20.0]}, index=idx)
    weights = pd.DataFrame({"A": [1.0, 1.0], "B": [0.0, 0.0]}, index=idx)

    net_ret, _, gross_ret, turnover = rc._net_returns(close, weights)
    assert gross_ret.iloc[1] == pytest.approx(0.0)
    assert turnover.iloc[1] == pytest.approx(0.0)
    assert net_ret.iloc[1] == pytest.approx(0.0)


def test_net_returns_returns_frame_matching_common_calendar():
    idx = pd.to_datetime(["2024-01-03", "2024-01-04"])
    close = pd.DataFrame({"A": [100.0, 101.0], "B": [10.0, 11.0]}, index=idx)
    weights = pd.DataFrame({"A": [0.5, 0.5], "B": [0.5, 0.5]}, index=idx)

    net_ret, weights_a, gross_ret, turnover = rc._net_returns(close, weights)
    assert isinstance(net_ret, pd.Series)
    assert isinstance(weights_a, pd.DataFrame)
    assert isinstance(gross_ret, pd.Series)
    assert isinstance(turnover, pd.Series)
    assert net_ret.index.equals(weights_a.index)
    assert gross_ret.index.equals(turnover.index)
    # Identity: net == gross - cost * turnover, row-wise (excluding leading row).
    expected = gross_ret - turnover * rc.TOTAL_COST
    assert net_ret.iloc[1] == pytest.approx(expected.iloc[1])


def test_config_hash_matches_independent_sha256_prefix(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "REPO_ROOT", tmp_path)
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg = cfg_dir / "sectorrotation_candidate_001.yaml"
    payload = b"lookback: 315\nskip: 42\n"
    cfg.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()[:12]
    assert rc._config_hash() == expected