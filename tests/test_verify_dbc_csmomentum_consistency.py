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


import hashlib

import pytest


def _write_frame(frame: pd.DataFrame, path: Path) -> Path:
    frame.to_parquet(path)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_both_missing_report_lines(tmp_path: Path, capsys) -> None:
    dbc = tmp_path / "absent_DBC.parquet"
    sim = tmp_path / "absent_sim.parquet"

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2
    out = capsys.readouterr().out
    assert "MISSING_FILES" in out
    assert "dbc_exists=False sim_exists=False" in out
    assert "CONSISTENT" not in out.replace("INCONSISTENT", "")


def test_str_paths_missing_both_fail_closed(tmp_path: Path, capsys) -> None:
    assert (
        verify_consistency(
            dbc_path=str(tmp_path / "absent_DBC.parquet"),
            sim_path=str(tmp_path / "absent_sim.parquet"),
        )
        == 2
    )
    assert "dbc_exists=False sim_exists=False" in capsys.readouterr().out


def test_missing_sim_short_circuits_before_reading_corrupt_dbc(
    tmp_path: Path,
) -> None:
    """Existence is checked before any parquet read: corrupt bytes unseen."""
    dbc = tmp_path / "DBC.parquet"
    dbc.write_bytes(b"not a parquet file")
    sim = tmp_path / "absent_sim.parquet"

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2


def test_missing_dbc_short_circuits_before_reading_corrupt_sim(
    tmp_path: Path,
) -> None:
    dbc = tmp_path / "absent_DBC.parquet"
    sim = tmp_path / "sim.parquet"
    sim.write_bytes(b"not a parquet file")

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 2


def test_default_sim_path_pairs_with_missing_dbc(tmp_path: Path, capsys) -> None:
    """Omitting sim_path defaults to the canonical (existing) sim parquet.

    Read-only symmetric to the default-DBC test: the missing-DBC check
    returns 2 before any parquet is read, so only stat() touches canon.
    """
    assert verify_consistency(dbc_path=tmp_path / "absent_DBC.parquet") == 2
    out = capsys.readouterr().out
    assert "MISSING_FILES" in out
    assert "dbc_exists=False sim_exists=True" in out


def test_empty_dbc_index_fail_closed(tmp_path: Path) -> None:
    dbc = _write_frame(
        pd.DataFrame({"weight": []}, index=pd.DatetimeIndex([])),
        tmp_path / "DBC.parquet",
    )
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    with pytest.raises(IndexError):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_empty_sim_index_fail_closed(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    _write_parquet(["2020-01-01"], dbc)
    sim = _write_frame(
        pd.DataFrame({"weight": []}, index=pd.DatetimeIndex([])),
        tmp_path / "sim.parquet",
    )

    with pytest.raises(IndexError):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_corrupt_dbc_parquet_error_propagates(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    dbc.write_bytes(b"not a parquet file")
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    with pytest.raises(Exception, match="(?i)parquet"):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_corrupt_sim_parquet_error_propagates(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    sim = tmp_path / "sim.parquet"
    sim.write_bytes(b"not a parquet file")

    with pytest.raises(Exception, match="(?i)parquet"):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_directory_as_dbc_path_fail_closed(tmp_path: Path) -> None:
    """A directory passes exists() but reads as an empty frame -> IndexError."""
    dbc = tmp_path / "DBC.parquet"
    dbc.mkdir()
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    with pytest.raises(IndexError):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_intraday_later_same_date_inconsistent(tmp_path: Path, capsys) -> None:
    """Comparison uses full timestamps, not the printed .date() values."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-02 09:30"], dbc)
    _write_parquet(["2020-01-02 16:00"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1
    out = capsys.readouterr().out
    assert "INCONSISTENT" in out
    assert "dbc_end=2020-01-02 sim_end=2020-01-02" in out


def test_intraday_earlier_same_date_consistent(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-02 09:30"], dbc)
    _write_parquet(["2020-01-02 08:00"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_tz_aware_both_consistent_report_lines(tmp_path: Path, capsys) -> None:
    dbc = _write_frame(
        pd.DataFrame(
            {"weight": [0.1, 0.1]},
            index=pd.DatetimeIndex(["2020-01-01", "2020-01-03"], tz="UTC"),
        ),
        tmp_path / "DBC.parquet",
    )
    sim = _write_frame(
        pd.DataFrame(
            {"weight": [0.1, 0.1]},
            index=pd.DatetimeIndex(["2020-01-01", "2020-01-02"], tz="UTC"),
        ),
        tmp_path / "sim.parquet",
    )

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "dbc=2020-01-01..2020-01-03 rows=2" in out
    assert "sim=2020-01-01..2020-01-02 rows=2" in out


def test_tz_local_date_in_report_lines(tmp_path: Path, capsys) -> None:
    """Printed dates are the tz-local .date(), not the UTC date."""
    dbc = _write_frame(
        pd.DataFrame(
            {"weight": [0.1, 0.1]},
            index=pd.DatetimeIndex(
                ["2019-12-31 20:00:00-05:00", "2020-01-01 20:00:00-05:00"]
            ),
        ),
        tmp_path / "DBC.parquet",
    )
    sim = _write_frame(
        pd.DataFrame(
            {"weight": [0.1]},
            index=pd.DatetimeIndex(["2019-12-31 20:00:00-05:00"]),
        ),
        tmp_path / "sim.parquet",
    )

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "dbc=2019-12-31..2020-01-01 rows=2" in out
    assert "sim=2019-12-31..2019-12-31 rows=1" in out


def test_tz_aware_dbc_vs_naive_sim_typeerror(tmp_path: Path) -> None:
    dbc = _write_frame(
        pd.DataFrame(
            {"weight": [0.1]},
            index=pd.DatetimeIndex(["2020-01-01"], tz="UTC"),
        ),
        tmp_path / "DBC.parquet",
    )
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    with pytest.raises(TypeError):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_naive_dbc_vs_tz_aware_sim_typeerror(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    _write_parquet(["2020-01-01"], dbc)
    sim = _write_frame(
        pd.DataFrame(
            {"weight": [0.1]},
            index=pd.DatetimeIndex(["2020-01-01"], tz="UTC"),
        ),
        tmp_path / "sim.parquet",
    )

    with pytest.raises(TypeError):
        verify_consistency(dbc_path=dbc, sim_path=sim)


def test_string_index_parquet_consistent(tmp_path: Path, capsys) -> None:
    """pd.Timestamp(str) coerces a string index exactly like datetimes."""
    dbc = _write_frame(
        pd.DataFrame(
            {"weight": [0.1, 0.1]}, index=pd.Index(["2020-01-01", "2020-01-02"])
        ),
        tmp_path / "DBC.parquet",
    )
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "dbc=2020-01-01..2020-01-02 rows=2" in out


def test_int_index_nanosecond_coercion_inconsistent(
    tmp_path: Path, capsys
) -> None:
    """pd.Timestamp(int) is ns since epoch: both ends print 1970-01-01."""
    dbc = _write_frame(
        pd.DataFrame({"weight": [0.1, 0.1]}, index=pd.Index([0, 1])),
        tmp_path / "DBC.parquet",
    )
    sim = _write_frame(
        pd.DataFrame({"weight": [0.1, 0.1]}, index=pd.Index([0, 2])),
        tmp_path / "sim.parquet",
    )

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1
    out = capsys.readouterr().out
    assert "dbc_end=1970-01-01 sim_end=1970-01-01" in out


def test_unsorted_sim_positional_end_consistent(tmp_path: Path, capsys) -> None:
    """Sim stored descending: positional sim_end is its first row's date."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-03"], dbc)
    _write_parquet(["2020-01-05", "2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "sim=2020-01-05..2020-01-01 rows=2" in out


def test_sim_entirely_before_dbc_consistent(tmp_path: Path) -> None:
    """Only sim_end matters: a sim ending before DBC starts is consistent."""
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-02-01", "2020-02-02"], dbc)
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_empty_columns_frame_uses_index_only(tmp_path: Path, capsys) -> None:
    dbc = _write_frame(
        pd.DataFrame(index=pd.DatetimeIndex(["2020-01-01", "2020-01-05"])),
        tmp_path / "DBC.parquet",
    )
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    assert "dbc=2020-01-01..2020-01-05 rows=2" in capsys.readouterr().out


def test_column_values_and_nan_irrelevant(tmp_path: Path) -> None:
    dbc = _write_frame(
        pd.DataFrame(
            {"price": [float("nan"), float("nan")]},
            index=pd.DatetimeIndex(["2020-01-01", "2020-01-03"]),
        ),
        tmp_path / "DBC.parquet",
    )
    sim = _write_frame(
        pd.DataFrame(
            {"other": [999.0]},
            index=pd.DatetimeIndex(["2020-01-02"]),
        ),
        tmp_path / "sim.parquet",
    )

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0


def test_duplicate_index_rows_counted(tmp_path: Path, capsys) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02", "2020-01-02"], dbc)
    _write_parquet(["2020-01-02", "2020-01-02"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "dbc=2020-01-01..2020-01-02 rows=3" in out
    assert "sim=2020-01-02..2020-01-02 rows=2" in out


def test_inconsistent_branch_full_lines_no_row_lines(
    tmp_path: Path, capsys
) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01", "2020-01-05"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1
    out = capsys.readouterr().out
    assert (
        "reason=sim_end > dbc_end (frozen artifacts vs extended DBC)" in out
    )
    assert (
        "owner_decision_required=(a) truncate DBC to sim_end_cutoff "
        "or (b) regenerate artifacts or (c) amend records" in out
    )
    assert "rows=" not in out
    assert "dbc=2020" not in out


def test_consistent_branch_omits_reason_and_owner_lines(
    tmp_path: Path, capsys
) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01"], sim)

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    out = capsys.readouterr().out
    assert "reason=" not in out
    assert "owner_decision_required=" not in out
    assert "dbc_end=" not in out


def test_inputs_not_mutated_in_either_branch(tmp_path: Path) -> None:
    dbc = tmp_path / "DBC.parquet"
    sim = tmp_path / "sim.parquet"
    _write_parquet(["2020-01-01", "2020-01-02"], dbc)
    _write_parquet(["2020-01-01"], sim)
    before = (_sha256(dbc), _sha256(sim))

    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 0
    assert (_sha256(dbc), _sha256(sim)) == before

    _write_parquet(["2020-01-01", "2020-01-09"], sim)
    before = (_sha256(dbc), _sha256(sim))
    assert verify_consistency(dbc_path=dbc, sim_path=sim) == 1
    assert (_sha256(dbc), _sha256(sim)) == before