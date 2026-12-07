"""Regression guard for scripts/verify_dbc_csmomentum_consistency.py.

This script is the machine-checkable invariant for the DBC/csmomentum governance
blocker (see research/reports/dbc_csmomentum_governance_001.md). It is load-bearing
but had no test coverage, so a regression in its three-way contract could silently
mis-report governance consistency. These tests pin the contract:

- exit 0 ``CONSISTENT`` when ``sim_end <= dbc_end`` (both files present),
- exit 1 ``INCONSISTENT`` when ``sim_end > dbc_end``,
- exit 2 ``MISSING_FILES`` when either input is absent (fail-closed).

The tests build tiny synthetic parquet files under ``tmp_path`` only; they never
read or write ``data/raw`` or the canonical paper-trading state.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from scripts.verify_dbc_csmomentum_consistency import main as verify_consistency


def _write_parquet(index, path: Path) -> None:
    frame = pd.DataFrame({"weight": [0.1] * len(index)}, index=pd.DatetimeIndex(index))
    frame.to_parquet(path)


def test_consistent_when_sim_within_dbc(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01", "2020-01-02"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_inconsistent_when_sim_extends_beyond_dbc(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01", "2020-01-03"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1


def test_missing_files_fail_closed(tmp_path: Path) -> None:
    dbc = tmp_path / "absent_DBC.parquet"
    sim = tmp_path / "absent_sim.parquet"

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2