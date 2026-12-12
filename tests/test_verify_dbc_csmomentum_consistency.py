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


def test_consistent_boundary_report_lines(tmp_path: Path, capsys) -> None:
    """sim_end == dbc_end is consistent; the report lines pin dates/rows."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02", "2020-01-03"], dbc)
    _write_parquet(["2020-01-02", "2020-01-03"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "CONSISTENT" in out
    assert "dbc=2020-01-01..2020-01-03 rows=3" in out
    assert "sim=2020-01-02..2020-01-03 rows=2" in out
    assert "INCONSISTENT" not in out


def test_consistent_when_sim_strictly_inside_dbc(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"], dbc)
    _write_parquet(["2020-01-02", "2020-01-03"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_only_sim_end_matters_not_sim_start(tmp_path: Path) -> None:
    """A sim starting before DBC but ending within it is still consistent."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-02", "2020-01-03"], dbc)
    _write_parquet(["2019-12-31", "2020-01-03"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_inconsistent_report_lines_and_owner_decision(tmp_path: Path, capsys) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01", "2020-01-05"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1
    out = capsys.readouterr().out
    assert "INCONSISTENT" in out
    assert "dbc_end=2020-01-02 sim_end=2020-01-05" in out
    assert "reason=sim_end > dbc_end" in out
    assert "owner_decision_required=" in out
    assert "CONSISTENT" not in out.replace("INCONSISTENT", "")


def test_missing_sim_only_fail_closed(tmp_path: Path, capsys) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "absent_sim.parquet"
    _write_parquet(["2020-01-01"], dbc)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2
    out = capsys.readouterr().out
    assert "MISSING_FILES" in out
    assert "dbc_exists=True sim_exists=False" in out


def test_missing_dbc_only_fail_closed(tmp_path: Path, capsys) -> None:
    dbc = tmp_path / "absent_DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2
    out = capsys.readouterr().out
    assert "MISSING_FILES" in out
    assert "dbc_exists=False sim_exists=True" in out


def test_single_row_frames_at_boundary(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-06-15"], dbc)
    _write_parquet(["2020-06-15"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_single_row_sim_after_dbc_inconsistent(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-06-15"], dbc)
    _write_parquet(["2020-06-16"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1


def test_positional_last_index_semantics(tmp_path: Path) -> None:
    """Ends are positional (index[-1]), not max(index): pins sorted-frame contract.

    DBC stored in descending order has max 2020-01-03 but positional last
    2020-01-01; a sim ending 2020-01-02 is therefore INCONSISTENT. This pins
    the script's reliance on chronologically sorted frames.
    """
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-03", "2020-01-01"], dbc)
    _write_parquet(["2020-01-01", "2020-01-02"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1


def test_str_paths_are_accepted(tmp_path: Path) -> None:
    """String paths are coerced via Path(...) exactly like Path inputs."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=str(dbc), sim_path=str(sim)) == 0


def test_default_dbc_path_pairs_with_missing_sim(tmp_path: Path, capsys) -> None:
    """Omitting dbc_path defaults to the canonical (existing) DBC parquet.

    Read-only: the missing-sim check returns 2 before any parquet is read,
    so canonical data is only stat'ed, never read or written.
    """
    assert verify_consistency(sim_path=tmp_path / "absent_sim.parquet") == 2
    out = capsys.readouterr().out
    assert "MISSING_FILES" in out
    assert "dbc_exists=True sim_exists=False" in out