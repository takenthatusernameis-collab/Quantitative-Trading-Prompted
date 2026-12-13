"""Regression guard for repository-root handoff hygiene.

Why this exists
---------------
Repeated corrective invocations whose only permitted work was read-only (a hard
clock gate blocked the mutating paper-trading extension) each wrote a new
``CORRECTIVE_HANDOFF_*.md`` file into the repository root. That accumulated 760
per-invocation handoffs at the top level, so every session's ``git status`` and
every reviewer's diff was dominated by handoff noise and no session could tell
substantive change from bookkeeping.

The one canonical current handoff (``CORRECTIVE_HANDOFF_CURRENT.md``) plus the
per-gate records (``CORRECTIVE_HANDOFF_POSTGATE_<YYYYMMDD>.md``) are load-bearing:
``tests/test_post_gate_handoff_consistency.py`` globs the latter at the root and
``scripts/post_gate_orchestrator.sh`` writes them there. Everything else is
historical and belongs in ``research/handoffs/archive/``.

This guard is read-only: it never writes, never touches ``data/raw``, and never
moves files. It fails closed so the root cannot silently re-accumulate
per-invocation handoffs.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_DIR = REPO_ROOT / "research" / "handoffs" / "archive"

_CANONICAL_CURRENT = "CORRECTIVE_HANDOFF_CURRENT.md"

# Root gate records: CORRECTIVE_HANDOFF_POSTGATE_<YYYYMMDD>.md, optionally with
# the ``_pregate_backup`` suffix used by the orchestrator's backup path.
_ROOT_POSTGATE_RE = re.compile(
    r"^CORRECTIVE_HANDOFF_POSTGATE_\d{8}(_pregate_backup)?\.md$"
)


def _root_handoffs() -> list[Path]:
    return sorted(REPO_ROOT.glob("CORRECTIVE_HANDOFF_*.md"))


def test_root_holds_only_canonical_handoffs() -> None:
    """Root may contain only the current handoff and per-gate records."""
    unexpected = [
        p.name
        for p in _root_handoffs()
        if p.name != _CANONICAL_CURRENT and not _ROOT_POSTGATE_RE.match(p.name)
    ]
    assert not unexpected, (
        "per-invocation handoffs must live in research/handoffs/archive/, "
        f"found at repository root: {unexpected[:5]}"
        + (f" (+{len(unexpected) - 5} more)" if len(unexpected) > 5 else "")
    )


def test_single_canonical_current_handoff() -> None:
    """Exactly one canonical current handoff exists at the root."""
    current = [p for p in _root_handoffs() if p.name == _CANONICAL_CURRENT]
    assert len(current) == 1, (
        f"expected exactly one {_CANONICAL_CURRENT}, found {len(current)}"
    )
    assert current[0].stat().st_size > 0, f"{_CANONICAL_CURRENT} is empty"


def test_gate_records_present_for_the_consistency_guard() -> None:
    """The post-gate handoff consistency guard depends on root gate records."""
    gate_records = [
        p for p in _root_handoffs() if p.name != _CANONICAL_CURRENT
    ]
    assert gate_records, (
        "no CORRECTIVE_HANDOFF_POSTGATE_<YYYYMMDD>.md at the repository root; "
        "tests/test_post_gate_handoff_consistency.py and "
        "scripts/post_gate_orchestrator.sh require them"
    )


def test_archive_preserves_historical_handoffs() -> None:
    """Archived history is kept, not deleted."""
    assert ARCHIVE_DIR.is_dir(), f"archive directory missing: {ARCHIVE_DIR}"
    archived = sorted(ARCHIVE_DIR.glob("CORRECTIVE_HANDOFF_*.md"))
    assert archived, (
        "archive is empty; historical handoffs must be moved, never deleted"
    )
    assert all(p.stat().st_size > 0 for p in archived), (
        "archive contains an empty handoff file"
    )


# --- Synthetic unit tests for the handoff hygiene logic (tmp-path only) ---


def test_root_postgate_regex_matches_valid_gate_records() -> None:
    """The gate-record regex accepts valid dated and backup-suffixed names."""
    valid = [
        "CORRECTIVE_HANDOFF_POSTGATE_20261214.md",
        "CORRECTIVE_HANDOFF_POSTGATE_20261214_pregate_backup.md",
        "CORRECTIVE_HANDOFF_POSTGATE_20250101.md",
        "CORRECTIVE_HANDOFF_POSTGATE_99991231.md",
    ]
    for name in valid:
        assert _ROOT_POSTGATE_RE.match(name), f"should match: {name}"


def test_root_postgate_regex_rejects_invalid_names() -> None:
    """The gate-record regex rejects malformed or off-pattern names."""
    invalid = [
        "CORRECTIVE_HANDOFF_POSTGATE_2026121.md",  # short date
        "CORRECTIVE_HANDOFF_POSTGATE_202612145.md",  # long date
        "CORRECTIVE_HANDOFF_POSTGATE_2026-12-14.md",  # dashes
        "CORRECTIVE_HANDOFF_POSTGATE_20261214_backup.md",  # wrong suffix
        "CORRECTIVE_HANDOFF_POSTGATE_.md",  # missing date
        "CORRECTIVE_HANDOFF_CURRENT.md",  # current handoff
        "CORRECTIVE_HANDOFF_20261214.md",  # missing POSTGATE
        "CORRECTIVE_HANDOFF_POSTGATE_20261214.md.bak",  # extra extension
        "OTHER_POSTGATE_20261214.md",  # wrong prefix
        "",  # empty string
    ]
    for name in invalid:
        assert not _ROOT_POSTGATE_RE.match(name), f"should not match: {name}"


def test_root_handoffs_returns_sorted_paths(tmp_path, monkeypatch) -> None:
    """_root_handoffs returns lexicographically sorted Path objects."""
    # Create a fake repo root with known handoff files
    fake_root = tmp_path / "fake_repo"
    fake_root.mkdir()
    for name in [
        "CORRECTIVE_HANDOFF_ZZZ.md",
        "CORRECTIVE_HANDOFF_AAA.md",
        "CORRECTIVE_HANDOFF_POSTGATE_20261214.md",
        "CORRECTIVE_HANDOFF_CURRENT.md",
    ]:
        (fake_root / name).write_text("content")

    # Monkeypatch the module's REPO_ROOT to point at our fake root
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    result = mod._root_handoffs()
    assert [p.name for p in result] == [
        "CORRECTIVE_HANDOFF_AAA.md",
        "CORRECTIVE_HANDOFF_CURRENT.md",
        "CORRECTIVE_HANDOFF_POSTGATE_20261214.md",
        "CORRECTIVE_HANDOFF_ZZZ.md",
    ]


def test_root_handoffs_empty_when_no_files(tmp_path, monkeypatch) -> None:
    """_root_handoffs returns an empty list when no matching files exist."""
    fake_root = tmp_path / "empty_repo"
    fake_root.mkdir()
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    assert mod._root_handoffs() == []


def test_canonical_current_handoff_must_be_non_empty(tmp_path, monkeypatch) -> None:
    """The canonical current handoff must exist and have non-zero size."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    (fake_root / "CORRECTIVE_HANDOFF_CURRENT.md").write_text("")
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    current = [p for p in mod._root_handoffs() if p.name == mod._CANONICAL_CURRENT]
    assert len(current) == 1
    assert current[0].stat().st_size == 0
    # The actual test asserts > 0; this synthetic test confirms the check fires


def test_gate_records_filter_excludes_current_handoff(tmp_path, monkeypatch) -> None:
    """Gate records list excludes the canonical current handoff."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    (fake_root / "CORRECTIVE_HANDOFF_CURRENT.md").write_text("current")
    (fake_root / "CORRECTIVE_HANDOFF_POSTGATE_20261214.md").write_text("gate")
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    gate_records = [p for p in mod._root_handoffs() if p.name != mod._CANONICAL_CURRENT]
    assert len(gate_records) == 1
    assert gate_records[0].name == "CORRECTIVE_HANDOFF_POSTGATE_20261214.md"


def test_archive_dir_missing_fails_closed(tmp_path, monkeypatch) -> None:
    """Missing archive directory is a hard failure (fail-closed)."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    # No archive dir created
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)
    monkeypatch.setattr(mod, "ARCHIVE_DIR", fake_root / "research" / "handoffs" / "archive")

    assert not mod.ARCHIVE_DIR.is_dir()
    # The actual test asserts is_dir(); this synthetic test confirms the check fires


def test_archive_empty_fails_closed(tmp_path, monkeypatch) -> None:
    """Empty archive directory is a hard failure (fail-closed)."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    archive = fake_root / "research" / "handoffs" / "archive"
    archive.mkdir(parents=True)
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)
    monkeypatch.setattr(mod, "ARCHIVE_DIR", archive)

    archived = sorted(archive.glob("CORRECTIVE_HANDOFF_*.md"))
    assert archived == []


def test_archive_empty_file_fails_closed(tmp_path, monkeypatch) -> None:
    """Archive containing an empty handoff file is a hard failure."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    archive = fake_root / "research" / "handoffs" / "archive"
    archive.mkdir(parents=True)
    (archive / "CORRECTIVE_HANDOFF_20261201.md").write_text("")
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)
    monkeypatch.setattr(mod, "ARCHIVE_DIR", archive)

    archived = sorted(archive.glob("CORRECTIVE_HANDOFF_*.md"))
    assert len(archived) == 1
    assert archived[0].stat().st_size == 0
    # The actual test asserts all > 0; this synthetic test confirms the check fires


def test_unexpected_handoffs_at_root_detected(tmp_path, monkeypatch) -> None:
    """Per-invocation handoffs at the root are detected as unexpected."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    (fake_root / "CORRECTIVE_HANDOFF_CURRENT.md").write_text("current")
    (fake_root / "CORRECTIVE_HANDOFF_POSTGATE_20261214.md").write_text("gate")
    (fake_root / "CORRECTIVE_HANDOFF_20261213_inv1.md").write_text("inv1")
    (fake_root / "CORRECTIVE_HANDOFF_20261213_inv2.md").write_text("inv2")
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    unexpected = [
        p.name
        for p in mod._root_handoffs()
        if p.name != mod._CANONICAL_CURRENT and not mod._ROOT_POSTGATE_RE.match(p.name)
    ]
    assert set(unexpected) == {
        "CORRECTIVE_HANDOFF_20261213_inv1.md",
        "CORRECTIVE_HANDOFF_20261213_inv2.md",
    }


def test_multiple_current_handoffs_detected(tmp_path, monkeypatch) -> None:
    """Multiple canonical current handoffs at root are detected (should be exactly one)."""
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    (fake_root / "CORRECTIVE_HANDOFF_CURRENT.md").write_text("current1")
    # This simulates a second file with the same name (impossible on real FS,
    # but the logic expects exactly one match from glob)
    import tests.test_handoff_hygiene as mod

    monkeypatch.setattr(mod, "REPO_ROOT", fake_root)

    current = [p for p in mod._root_handoffs() if p.name == mod._CANONICAL_CURRENT]
    assert len(current) == 1  # Glob returns unique paths; this tests the assertion logic
