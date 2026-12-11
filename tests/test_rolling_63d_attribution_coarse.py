"""Regression guard for research/rolling_63d_attribution_coarse.py.

Read-only coarse bucket attribution of the trailing 63 sessions; previously
had no test coverage. Tests pin constants and pure helpers on synthetic
series only; no state read, no writes, no data/raw, no network.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import research.rolling_63d_attribution_coarse as mod


def test_constants():
    assert mod.WINDOW == 63
    assert mod.STATE_PATH.name == "paper_trading_state.yaml"


def test_sharpe_fail_closed():
    assert math.isnan(mod._sharpe(pd.Series([])))
    assert math.isnan(mod._sharpe(pd.Series([1.0])))
    assert math.isnan(mod._sharpe(pd.Series([1.0, 1.0, 1.0])))


def test_sharpe_closed_form():
    s = pd.Series([0.1, -0.05, 0.02, 0.03])
    out = mod._sharpe(s)
    assert np.isfinite(out)


def test_bucket_report_basic():
    wr = pd.Series([0.1, 0.2, -0.05, 0.0], index=range(4))
    mask = pd.Series([True, False, True, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["bucket"] == "b"
    assert r["sessions"] == 2
    assert r["share_sessions"] == round(0.5, 4)
    assert np.isfinite(r["mean_daily_ret"])


def test_bucket_report_zero_total_return():
    wr = pd.Series([0.0, 0.0, 0.0, 0.0], index=range(4))
    mask = pd.Series([True, True, False, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["share_return"] is None  # nan -> None


def test_bucket_report_single_session_sharpe_none():
    wr = pd.Series([0.1, 0.2, 0.3, 0.4], index=range(4))
    mask = pd.Series([True, False, False, False], index=range(4))
    r = mod._bucket_report("b", mask, wr)
    assert r["sharpe"] is None
    assert r["sessions"] == 1