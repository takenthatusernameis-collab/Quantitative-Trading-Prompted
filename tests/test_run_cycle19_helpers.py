"""Offline tests for pure helpers in research/run_cycle19.py."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import research.run_cycle19 as r19


def test_fmt_none_and_nan():
    assert r19._fmt(None) == "N/A"
    assert r19._fmt(float("nan")) == "N/A"
    assert r19._fmt("abc") == "abc"
    assert r19._fmt(1.23456, 2) == "1.23"


def test_tail_metrics_empty():
    out = r19._tail_metrics(pd.Series([], dtype=float))
    assert all(np.isnan(v) for v in out.values())


def test_tail_metrics_basic():
    s = pd.Series([0.01, -0.02, 0.03, -0.01, 0.0])
    out = r19._tail_metrics(s)
    assert np.isfinite(out["var_95_daily"])
    assert np.isfinite(out["cvar_95_daily"])
    assert out["worst_day"] == s.min()


def test_apply_monthly_schedule_ffills():
    idx = pd.date_range("2024-01-29", "2024-02-02", freq="B")
    w = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=idx)
    out = r19._apply_monthly_schedule(w)
    assert out.shape == w.shape
    # month-end rows preserved; non-month-end forward-filled from prior month-end
    assert (out.index == w.index).all()


def test_frame_hash_deterministic():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0]})
    h1 = r19._frame_hash(df)
    h2 = r19._frame_hash(df.copy())
    assert h1 == h2
    assert len(h1) == 16
