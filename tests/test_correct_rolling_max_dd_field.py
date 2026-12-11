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

``main()`` without ``--dry-run`` on a stale field is deliberately not invoked:
it rewrites its target state file.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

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
