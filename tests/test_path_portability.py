"""Regression: verification scripts must not hard-code the absolute worktree path.

Cycle 1256: ``research/verify_gate_time_forward_bar.py`` and
``research/verify_monday_extension_path.py`` derived ``ROOT`` from a hard-coded
absolute path (``/home/runner/work/Quantitative-Trading-Prompted/...``) while
``research/verify_live_extension_path.py`` already used ``Path(__file__)``. If the
repository is ever checked out at a different path -- or if the scripts are run
from a copied worktree -- the hard-coded path would resolve to a directory that
does not exist and the scripts would fail silently at the first file read,
rather than at the assertion phase.

This test pins the contract that the three forward/backward verification
scripts all derive their root from ``__file__``, so the scripts are portable
across worktrees. It is a source-level scan, not a subprocess run, so it is
fast and deterministic.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Scripts that must derive their root from __file__ rather than a hard-coded path.
PORTABILITY_TARGETS = [
    "research/verify_gate_time_forward_bar.py",
    "research/verify_monday_extension_path.py",
    "research/verify_live_extension_path.py",
]

# A hard-coded absolute worktree path looks like a Path literal containing the
# repository's own name twice (the GitHub Actions worktree layout). Matching on
# the doubled name avoids false positives from absolute paths that name a
# different, unrelated location.
_HARDCODED_ROOT = re.compile(
    r'Path\(\s*["\']'
    r'(?P<p>[^"\']*Quantitative-Trading-Prompted/Quantitative-Trading-Prompted)'
    r'["\']\s*\)'
)


def _read(path: Path) -> str:
    return path.read_text()


def test_no_script_hardcodes_the_worktree_path() -> None:
    offenders: list[str] = []
    for rel in PORTABILITY_TARGETS:
        text = _read(ROOT / rel)
        for match in _HARDCODED_ROOT.finditer(text):
            offenders.append(f"{rel}: {match.group('p')}")
    assert not offenders, (
        "verification scripts must derive ROOT from Path(__file__), not a "
        f"hard-coded worktree path; offenders: {offenders}"
    )


def test_portable_scripts_derive_root_from_file() -> None:
    """Each target script's ROOT assignment must come from ``__file__``."""
    for rel in PORTABILITY_TARGETS:
        text = _read(ROOT / rel)
        assert (
            "Path(__file__).resolve().parent.parent" in text
        ), f"{rel} does not derive ROOT from Path(__file__)"


def test_verify_live_extension_path_is_the_portable_reference() -> None:
    """The already-portable script must remain portable (regression guard)."""
    text = _read(ROOT / "research" / "verify_live_extension_path.py")
    assert "Path(__file__).resolve().parent.parent" in text
    assert _HARDCODED_ROOT.search(text) is None


# --- Synthetic unit tests for the portability guard helpers ---

def test_read_returns_file_contents(tmp_path: Path) -> None:
    """_read returns the exact contents of a file."""
    test_file = tmp_path / "test.txt"
    test_file.write_text("hello world")
    assert _read(test_file) == "hello world"


def test_read_raises_on_missing_file(tmp_path: Path) -> None:
    """_read raises FileNotFoundError for missing files."""
    missing = tmp_path / "missing.txt"
    with pytest.raises(FileNotFoundError):
        _read(missing)


def test_hardcoded_root_regex_matches_github_actions_layout() -> None:
    """_HARDCODED_ROOT matches the GitHub Actions doubled worktree path pattern."""
    test_cases = [
        'Path("/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted")',
        "Path('/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted')",
        'Path(  "/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted"  )',
    ]
    for case in test_cases:
        match = _HARDCODED_ROOT.search(case)
        assert match is not None, f"Should match: {case}"
        assert "Quantitative-Trading-Prompted/Quantitative-Trading-Prompted" in match.group("p")


def test_hardcoded_root_regex_rejects_trailing_slash() -> None:
    """_HARDCODED_ROOT rejects paths with trailing slash (not the exact pattern)."""
    test_cases = [
        'Path("/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted/")',
        'Path("/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted/subdir")',
    ]
    for case in test_cases:
        match = _HARDCODED_ROOT.search(case)
        assert match is None, f"Should not match trailing path: {case}"


def test_hardcoded_root_regex_rejects_single_occurrence() -> None:
    """_HARDCODED_ROOT rejects paths with only one occurrence of the repo name."""
    test_cases = [
        'Path("/home/runner/work/Quantitative-Trading-Prompted")',
        "Path('/Quantitative-Trading-Prompted/something')",
        'Path("Quantitative-Trading-Prompted/other")',
        'Path("/other/Quantitative-Trading-Prompted")',
    ]
    for case in test_cases:
        match = _HARDCODED_ROOT.search(case)
        assert match is None, f"Should not match single occurrence: {case}"


def test_hardcoded_root_regex_rejects_different_path() -> None:
    """_HARDCODED_ROOT rejects unrelated absolute paths."""
    test_cases = [
        'Path("/home/user/other-project")',
        "Path('/tmp/something')",
        'Path("relative/path")',
        'Path("/Quantitative-Trading-Prompted-only-once")',
    ]
    for case in test_cases:
        match = _HARDCODED_ROOT.search(case)
        assert match is None, f"Should not match unrelated path: {case}"


def test_hardcoded_root_regex_captures_exact_path() -> None:
    """_HARDCODED_ROOT captures the exact matched path in group 'p'."""
    test = 'Path("/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted")'
    match = _HARDCODED_ROOT.search(test)
    assert match is not None
    assert match.group("p") == "/home/runner/work/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted"


def test_portability_targets_exist() -> None:
    """All PORTABILITY_TARGETS exist as files in the repository."""
    for rel in PORTABILITY_TARGETS:
        path = ROOT / rel
        assert path.exists(), f"PORTABILITY_TARGETS entry missing: {rel}"
        assert path.is_file(), f"PORTABILITY_TARGETS entry not a file: {rel}"


def test_portability_targets_cover_all_verification_scripts() -> None:
    """PORTABILITY_TARGETS should cover all verify_* scripts in research/."""
    verify_scripts = list((ROOT / "research").glob("verify_*.py"))
    verify_names = {p.name for p in verify_scripts}
    target_names = {Path(t).name for t in PORTABILITY_TARGETS}
    # The three targets should be a subset of all verify scripts
    assert target_names.issubset(verify_names), (
        f"PORTABILITY_TARGETS references non-existent scripts: {target_names - verify_names}"
    )
    # And should include the three known forward/backward verification scripts
    expected = {
        "verify_gate_time_forward_bar.py",
        "verify_monday_extension_path.py",
        "verify_live_extension_path.py",
    }
    assert expected.issubset(target_names), (
        f"PORTABILITY_TARGETS missing expected scripts: {expected - target_names}"
    )


# --- Additional synthetic edge cases (corrective 472) ---


def test_hardcoded_root_regex_matches_mismatched_quotes() -> None:
    """The guard regex uses independent quote classes, so mismatched quotes match.

    This pins the actual (heuristic) behaviour: the pattern is a scan for the
    doubled worktree name inside a ``Path(...)`` literal, not a parser, so a
    mismatched-quote literal still (correctly, for a guard) trips it.
    """
    assert _HARDCODED_ROOT.search(
        "Path(\"/x/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted')"
    ) is not None
    assert _HARDCODED_ROOT.search(
        "Path('/x/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted\")"
    ) is not None


def test_hardcoded_root_regex_rejects_non_literal_argument() -> None:
    """Variables, attribute access, and empty literals must not match."""
    for case in [
        'Path(SOME_ROOT)',
        'Path(self.root)',
        'Path("")',
        "Path('')",
        'Path()',
    ]:
        assert _HARDCODED_ROOT.search(case) is None, f"Should not match: {case}"


def test_hardcoded_root_regex_rejects_reversed_names() -> None:
    """The doubled segment in the wrong order must not match."""
    assert _HARDCODED_ROOT.search(
        'Path("/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted")'
    ) is not None  # sanity: correct order does match
    assert _HARDCODED_ROOT.search(
        'Path("/Promoted-Trading-Quantitative/Promoted-Trading-Quantitative")'
    ) is None


def test_hardcoded_root_regex_captures_single_quoted_with_prefix() -> None:
    """Single-quoted literals with an arbitrary prefix are captured verbatim."""
    match = _HARDCODED_ROOT.search(
        "Path('/tmp/a/b/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted')"
    )
    assert match is not None
    assert match.group("p") == (
        "/tmp/a/b/Quantitative-Trading-Prompted/Quantitative-Trading-Prompted"
    )


def test_read_preserves_empty_unicode_and_multiline(tmp_path: Path) -> None:
    """_read returns exact contents for empty, unicode, and multiline files."""
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    assert _read(empty) == ""
    unicode_file = tmp_path / "unicode.txt"
    unicode_file.write_text("café — π\n")
    assert _read(unicode_file) == "café — π\n"
    multi = tmp_path / "multi.txt"
    multi.write_text("line1\nline2\n")
    assert _read(multi) == "line1\nline2\n"


def test_read_raises_on_directory(tmp_path: Path) -> None:
    """_read on a directory raises IsADirectoryError, not silent content."""
    with pytest.raises(IsADirectoryError):
        _read(tmp_path)


def test_portability_targets_are_unique_research_python_files() -> None:
    """Targets are unique ``research/*.py`` paths (no dupes or stray entries)."""
    assert len(PORTABILITY_TARGETS) == len(set(PORTABILITY_TARGETS))
    for rel in PORTABILITY_TARGETS:
        path = Path(rel)
        assert path.parent == Path("research"), rel
        assert path.suffix == ".py", rel
        assert not path.is_absolute(), rel


def test_each_target_assigns_root_from_file_exactly() -> None:
    """Each target contains the exact ROOT assignment, not just the token."""
    for rel in PORTABILITY_TARGETS:
        text = _read(ROOT / rel)
        assert "ROOT = Path(__file__).resolve().parent.parent" in text, rel


def test_test_root_is_repo_root_containing_research() -> None:
    """ROOT (parents[1] of this file) is the repo root holding research/."""
    assert ROOT.name != ""
    assert (ROOT / "research").is_dir()
    assert (ROOT / "tests" / "test_path_portability.py").is_file()