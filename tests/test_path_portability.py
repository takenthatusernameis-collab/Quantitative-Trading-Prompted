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