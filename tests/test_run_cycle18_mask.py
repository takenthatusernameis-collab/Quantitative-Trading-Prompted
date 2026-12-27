"""Offline regression tests for the Cycle 18 turn-of-month calendar mask.

Guards the zero/negative ``pre_days`` slicing hazard in
``research/run_cycle18.py`` (and its public ``compute_calendar_mask`` wrapper),
where ``dates[-0:]`` silently marked the entire month. No network access and
no writes to ``data/``/``config/``; synthetic frames only.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.run_cycle18 as r18


def _close(index: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame({"SPY": 100.0}, index=index)


def _business_days(start: str = "2024-01-01", end: str = "2024-03-31") -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.bdate_range(start, end))


def _expected(idx: pd.DatetimeIndex, pre_days: int, post_days: int) -> pd.Series:
    expected = pd.Series(False, index=idx)
    months = list(dict.fromkeys(zip(idx.year, idx.month)))
    for k, (year, month) in enumerate(months):
        this_dates = idx[(idx.year == year) & (idx.month == month)]
        if pre_days > 0:
            for d in this_dates[-pre_days:]:
                expected.loc[d] = True
        if post_days > 0 and k + 1 < len(months):
            ny, nm = months[k + 1]
            next_dates = idx[(idx.year == ny) & (idx.month == nm)]
            for d in next_dates[:post_days]:
                expected.loc[d] = True
    return expected


def test_pre_days_zero_marks_only_post_window_not_whole_month() -> None:
    idx = _business_days()
    mask = r18.compute_calendar_mask(_close(idx), 0, 2)
    assert mask.equals(_expected(idx, 0, 2))
    # Regression: the old `dates[-0:]` sliced the whole month, so with
    # pre_days=0 every trading day in every month was marked.
    assert not mask.all()


def test_negative_pre_days_is_a_no_op_not_a_full_month() -> None:
    idx = _business_days()
    mask = r18.compute_calendar_mask(_close(idx), -3, 1)
    assert mask.equals(_expected(idx, 0, 1))


def test_post_days_zero_marks_only_pre_window() -> None:
    idx = _business_days()
    mask = r18.compute_calendar_mask(_close(idx), 2, 0)
    assert mask.equals(_expected(idx, 2, 0))


def test_positive_windows_are_unchanged() -> None:
    idx = _business_days()
    mask = r18.compute_calendar_mask(_close(idx), 1, 3)
    assert mask.equals(_expected(idx, 1, 3))
    assert mask.sum() > 0


def test_build_calendar_weights_respects_zero_pre_days() -> None:
    idx = _business_days()
    close = _close(idx)
    weights = r18.build_calendar_weights(close, 0, 2)
    expected_mask = _expected(idx, 0, 2)
    assert (weights["SPY"] > 0).equals(expected_mask)


def test_committed_grid_uses_only_positive_windows() -> None:
    # The committed grid never passes a non-positive window, which is why the
    # fix is a no-op for the existing Cycle 18 results.
    assert all(p > 0 for p in r18.PRE_DAYS_GRID)
    assert all(pp > 0 for pp in r18.POST_DAYS_GRID)
    assert (r18.PRE_DAYS_BASE, r18.POST_DAYS_BASE) in [
        (p, pp) for p in r18.PRE_DAYS_GRID for pp in r18.POST_DAYS_GRID
    ]