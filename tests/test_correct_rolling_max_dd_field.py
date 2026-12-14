"""Regression guard for research/correct_rolling_max_dd_field.py.

That script is the Cycle-1140 correction cited in the corrective handoffs as
rewriting the stored ``rolling_max_dd_63d`` from the old full-history
definition to the trailing-63-session window the field name and the promotion
gate describe. It had no test coverage at all, so a regression in its window
slicing, drawdown closed form, atomic write, or dry-run/idempotence guards
could silently rewrite the canonical field with the wrong window. These tests
pin, on synthetic inputs only:

- ``trailing_63_max_dd`` / ``full_history_max_dd`` closed forms, including
  that an early crash outside the trailing window moves only the full-history
  number;
- ``sha256_file`` and ``_atomic_write`` round-trips on ``tmp_path``;
- ``main()`` fail-closed / no-write paths (short history, already-correct
  field, ``--dry-run``) against a monkeypatched synthetic state — never the
  canonical state, never ``data/raw``, never the network.

``main()`` without ``--dry-run`` on a stale field is invoked only against a
monkeypatched synthetic state under ``tmp_path`` (never the canonical state),
pinning that it rewrites only ``rolling_max_dd_63d`` and is idempotent.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import correct_rolling_max_dd_field as corr


def test_pinned_window_and_state_path() -> None:
    assert corr.WINDOW == 63
    assert corr.STATE_PATH.name == "paper_trading_state.yaml"
    assert corr.STATE_PATH.parent.name == "processed"


def test_drawdown_closed_form_known_path() -> None:
    # cum: 1.10, 1.21, 0.605 -> trough is 50% below the 1.21 peak.
    rets = [0.10, 0.10, -0.50]
    assert corr.full_history_max_dd(rets) == pytest.approx(-0.50, rel=1e-12)
    assert corr.trailing_63_max_dd(rets) == pytest.approx(-0.50, rel=1e-12)


def test_drawdown_nonnegative_paths_are_zero() -> None:
    assert corr.full_history_max_dd([0.0] * 10) == 0.0
    assert corr.trailing_63_max_dd([0.01, 0.02, 0.03]) == 0.0
    assert corr.trailing_63_max_dd([-0.20]) == 0.0


def test_trailing_window_excludes_early_crash() -> None:
    # Rise then crash ~100 sessions ago is outside the trailing 63 (cum peaks
    # at 1.10, troughs at 0.55): only full-history sees the -50% drawdown.
    rets = [0.10, -0.50] + [0.0] * 98
    assert corr.full_history_max_dd(rets) == pytest.approx(-0.50, rel=1e-12)
    assert corr.trailing_63_max_dd(rets) == 0.0


def test_trailing_window_includes_recent_crash() -> None:
    rets = [0.0] * 99 + [-0.20]
    assert corr.trailing_63_max_dd(rets) == pytest.approx(-0.20, rel=1e-12)
    assert corr.full_history_max_dd(rets) == pytest.approx(-0.20, rel=1e-12)


def test_sha256_file_roundtrip(tmp_path: Path) -> None:
    payload = b"synthetic-state\n"
    path = tmp_path / "state.yaml"
    path.write_bytes(payload)
    assert corr.sha256_file(path) == hashlib.sha256(payload).hexdigest()


def test_atomic_write_replaces_and_leaves_no_tmp(tmp_path: Path) -> None:
    path = tmp_path / "state.yaml"
    path.write_text("old\n")
    corr._atomic_write(path, "new\n")
    assert path.read_text() == "new\n"
    corr._atomic_write(path, "newer\n")
    assert path.read_text() == "newer\n"
    assert list(tmp_path.glob("*.tmp")) == []


def _write_synthetic_state(tmp_path: Path, doc: dict) -> Path:
    path = tmp_path / "paper_trading_state.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    return path


def _run_main(monkeypatch, tmp_path: Path, doc: dict, argv: list[str]) -> tuple[int, Path]:
    path = _write_synthetic_state(tmp_path, doc)
    monkeypatch.setattr(corr, "STATE_PATH", path)
    monkeypatch.setattr(sys, "argv", ["correct_rolling_max_dd_field.py", *argv])
    return corr.main(), path


def test_main_already_correct_is_noop(monkeypatch, tmp_path: Path) -> None:
    doc = {"cumulative_returns": [0.0] * 70, "rolling_max_dd_63d": 0.0}
    code, path = _run_main(monkeypatch, tmp_path, doc, [])
    assert code == 0
    assert yaml.safe_load(path.read_text())["rolling_max_dd_63d"] == 0.0


def test_main_dry_run_does_not_write_stale_field(monkeypatch, tmp_path: Path) -> None:
    # Stored value is the old full-history number; corrected trailing-63 is 0.0.
    doc = {"cumulative_returns": [0.10, -0.50] + [0.0] * 98, "rolling_max_dd_63d": -0.50}
    before = _write_synthetic_state(tmp_path, doc).read_bytes()
    code, path = _run_main(monkeypatch, tmp_path, doc, ["--dry-run"])
    assert code == 0
    assert path.read_bytes() == before


def test_main_short_history_fails_closed(monkeypatch, tmp_path: Path) -> None:
    doc = {"cumulative_returns": [0.01], "rolling_max_dd_63d": 0.0}
    before = _write_synthetic_state(tmp_path, doc).read_bytes()
    code, path = _run_main(monkeypatch, tmp_path, doc, [])
    assert code == 1
    assert path.read_bytes() == before


def test_trailing_window_boundary_63_includes_crash_64_excludes_it() -> None:
    # Exactly 63 returns: the crash is inside returns[-63:].
    rets63 = [0.10, -0.50] + [0.0] * 61
    assert len(rets63) == 63
    assert corr.trailing_63_max_dd(rets63) == pytest.approx(-0.50, rel=1e-12)
    # 64 returns: returns[-63:] starts at the -0.50 return itself, whose
    # cumulative value is its own peak inside the window, so trailing DD is 0
    # while full-history still sees the -50% peak-to-trough move.
    rets64 = [0.10, -0.50] + [0.0] * 62
    assert len(rets64) == 64
    assert corr.trailing_63_max_dd(rets64) == 0.0
    assert corr.full_history_max_dd(rets64) == pytest.approx(-0.50, rel=1e-12)


def test_drawdown_second_peak_deeper_trough_closed_form() -> None:
    # cum: 1.10, 0.88, 1.144, 0.6864 -> deepest DD is 0.6864/1.144 - 1 = -0.40.
    rets = [0.10, -0.20, 0.30, -0.40]
    assert corr.trailing_63_max_dd(rets) == pytest.approx(-0.40, rel=1e-12)
    assert corr.full_history_max_dd(rets) == pytest.approx(-0.40, rel=1e-12)


def test_drawdown_monotonic_decline_and_single_return() -> None:
    # cum: 0.9, 0.81, 0.729; peak inside the series is the first cum value,
    # so DD = 0.729/0.9 - 1 = -0.19 (not -0.271 from a 1.0 starting peak).
    rets = [-0.10, -0.10, -0.10]
    assert corr.trailing_63_max_dd(rets) == pytest.approx(-0.19, rel=1e-12)
    assert corr.full_history_max_dd(rets) == pytest.approx(-0.19, rel=1e-12)
    # A single return is its own peak: no drawdown by this definition.
    assert corr.trailing_63_max_dd([-0.20]) == 0.0
    assert corr.full_history_max_dd([-0.20]) == 0.0


def test_drawdown_accepts_tuple_and_numpy_array() -> None:
    assert corr.trailing_63_max_dd((0.10, -0.50)) == pytest.approx(-0.50, rel=1e-12)
    arr = np.array([0.10, -0.50])
    assert corr.full_history_max_dd(arr) == pytest.approx(-0.50, rel=1e-12)
    assert corr.trailing_63_max_dd(arr) == pytest.approx(-0.50, rel=1e-12)


def test_drawdown_empty_returns_raises_value_error() -> None:
    # Characterisation pin: .min() on a zero-size array. main() guards
    # len(returns) < 2 before calling these, so this is unreachable there.
    with pytest.raises(ValueError, match="zero-size array"):
        corr.trailing_63_max_dd([])
    with pytest.raises(ValueError, match="zero-size array"):
        corr.full_history_max_dd([])


def test_sha256_missing_file_fails_closed_and_empty_vector(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        corr.sha256_file(tmp_path / "missing.yaml")
    empty = tmp_path / "empty.yaml"
    empty.write_bytes(b"")
    assert corr.sha256_file(empty) == hashlib.sha256(b"").hexdigest()


def test_atomic_write_failure_cleans_tmp_and_preserves_original(
    monkeypatch, tmp_path: Path
) -> None:
    path = tmp_path / "state.yaml"
    path.write_text("old\n")

    def _boom(src, dst):
        raise OSError("synthetic replace failure")

    monkeypatch.setattr(corr.os, "replace", _boom)
    with pytest.raises(OSError, match="synthetic replace failure"):
        corr._atomic_write(path, "new\n")
    assert path.read_text() == "old\n"
    assert list(tmp_path.glob("*.tmp")) == []


def test_main_stale_field_rewrites_only_rolling_field_on_tmp(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    doc = {
        "cumulative_dates": ["2026-01-01", "2026-01-02"],
        "cumulative_returns": [0.10, -0.50] + [0.0] * 98,
        "rolling_max_dd_63d": -0.50,
        "other_key": {"nested": [1, 2]},
        "nav": 123.5,
    }
    code, path = _run_main(monkeypatch, tmp_path, doc, [])
    assert code == 0
    loaded = yaml.safe_load(path.read_text())
    assert loaded["rolling_max_dd_63d"] == 0.0
    assert loaded["cumulative_returns"] == doc["cumulative_returns"]
    assert loaded["cumulative_dates"] == doc["cumulative_dates"]
    assert loaded["other_key"] == doc["other_key"]
    assert loaded["nav"] == doc["nav"]
    assert set(loaded) == set(doc)
    assert list(tmp_path.glob("*.tmp")) == []
    out = capsys.readouterr().out
    assert "rewrote rolling_max_dd_63d only" in out
    assert "stored == trailing-63:     False" in out


def test_main_rewrite_is_idempotent_on_second_run(
    monkeypatch, tmp_path: Path
) -> None:
    doc = {
        "cumulative_returns": [0.10, -0.50] + [0.0] * 98,
        "rolling_max_dd_63d": -0.50,
        "other_key": "keep-me",
    }
    code, path = _run_main(monkeypatch, tmp_path, doc, [])
    assert code == 0
    after_first = path.read_bytes()
    # Second invocation against the already-rewritten file (no fresh write).
    monkeypatch.setattr(sys, "argv", ["correct_rolling_max_dd_field.py"])
    assert corr.main() == 0
    assert path.read_bytes() == after_first
    assert yaml.safe_load(path.read_text())["other_key"] == "keep-me"


def test_main_missing_field_defaults_zero_and_two_returns_rewrite(
    monkeypatch, tmp_path: Path
) -> None:
    # len == 2 is the passing boundary for the len < 2 guard. A missing
    # rolling_max_dd_63d key defaults to stored=0.0, which differs from the
    # corrected -0.50, so the non-dry-run path rewrites just that field.
    doc = {"cumulative_returns": [0.10, -0.50], "other_key": 7}
    code, path = _run_main(monkeypatch, tmp_path, doc, [])
    assert code == 0
    loaded = yaml.safe_load(path.read_text())
    assert loaded["rolling_max_dd_63d"] == pytest.approx(-0.50, rel=1e-12)
    assert loaded["cumulative_returns"] == [0.10, -0.50]
    assert loaded["other_key"] == 7


def test_main_missing_or_none_returns_fails_closed(monkeypatch, tmp_path: Path) -> None:
    for doc in [{}, {"cumulative_returns": None}, {"cumulative_returns": []}]:
        code, path = _run_main(monkeypatch, tmp_path, doc, [])
        assert code == 1
        assert yaml.safe_load(path.read_text()) == doc


def test_main_tolerance_boundary_within_noop_outside_rewrites(
    monkeypatch, tmp_path: Path
) -> None:
    # Corrected value for all-zero returns is 0.0; |stored - 0| <= 1e-12 is
    # already-correct (5e-13 within -> no rewrite), 2e-12 is outside -> rewrite.
    within = {
        "cumulative_returns": [0.0] * 70,
        "rolling_max_dd_63d": 5e-13,
        "other_key": "within",
    }
    code, path = _run_main(monkeypatch, tmp_path, within, [])
    assert code == 0
    assert yaml.safe_load(path.read_text())["rolling_max_dd_63d"] == 5e-13

    outside = {
        "cumulative_returns": [0.0] * 70,
        "rolling_max_dd_63d": 2e-12,
        "other_key": "outside",
    }
    code, path = _run_main(monkeypatch, tmp_path, outside, [])
    assert code == 0
    loaded = yaml.safe_load(path.read_text())
    assert loaded["rolling_max_dd_63d"] == 0.0
    assert loaded["other_key"] == "outside"


def test_main_numeric_string_returns_coerced(monkeypatch, tmp_path: Path, capsys) -> None:
    doc = {
        "cumulative_returns": ["0.10", "-0.50"] + ["0.0"] * 98,
        "rolling_max_dd_63d": -0.50,
    }
    before = _write_synthetic_state(tmp_path, doc).read_bytes()
    code, path = _run_main(monkeypatch, tmp_path, doc, ["--dry-run"])
    assert code == 0
    assert path.read_bytes() == before
    out = capsys.readouterr().out
    assert "trailing-63 max dd:       0.000000000000" in out
    assert "DRY RUN: no state file written" in out
