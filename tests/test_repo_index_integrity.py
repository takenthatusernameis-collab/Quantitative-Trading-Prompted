"""Regression guard for repository index (git) integrity.

A tracked path that is not a valid filesystem path (e.g. an XML tool-call
injection artifact such as ``</rfl:parameter>home/...``) is a repository
corruption defect: it cannot be checked out cleanly, it breaks ``git status`` /
``git restore`` / ``git rm`` for that path, and it silently poisons any
downstream consumer that enumerates tracked files. It was discovered in
HEAD ``d6ad7d5`` (2026-11-15) as a single phantom entry alongside the
canonical ``research/hypotheses/futuresbasis_001.md`` (introduced by commit
``6e2b8b4``).

This guard is read-only and test-only: it never writes, never touches
``data/raw``, and never modifies the index. It fails closed if any tracked
path is not a valid, non-empty relative path composed of ordinary
filesystem characters.

Design notes:
- Ordinary dotfiles (``.gitignore``, ``.gitkeep``, ``.kilo/...``) are valid
  and MUST NOT be flagged. Only ``..`` parent-directory segments and absolute
  / trailing-slash paths are rejected as malformed.
- The index is intentionally NOT compared against ``git ls-tree HEAD``: doing
  so would fail on *any* legitimate staged change during normal development.
  Path validity and uniqueness are the properties that matter here.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# Characters that can never appear in a portable repository-relative path.
# This rejects the XML/HTML tag delimiters (``<`` ``>``), quotes, shell and
# regex metacharacters, and all C0 control characters. Ordinary dotfiles
# (``..`` is handled separately, single-dot-prefixed names are fine) pass.
_INVALID_PATH_CHARS = re.compile(r"[\x00-\x1f<>\"'`$\\|&;(){}\[\]]")

# A path is malformed if it is absolute, has a trailing slash, contains an
# empty (``//``) segment, is exactly ``.``, or contains a ``..`` segment.
_INVALID_NAME = re.compile(r"^/|/$|//|^\.$|(^|/)\.\.(/|$)")


def _tracked_paths() -> list[str]:
    """Return tracked paths, NUL-delimited to survive any exotic bytes."""
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\x00") if p]


def test_no_phantom_tracked_paths() -> None:
    """Every tracked path must be a valid relative path; fail closed otherwise."""
    bad = []
    for p in _tracked_paths():
        if not p or _INVALID_NAME.search(p) or _INVALID_PATH_CHARS.search(p):
            bad.append(repr(p))
    assert not bad, (
        "repository index contains tracked path(s) that are not valid "
        f"filesystem paths: {bad[:10]}"
    )


def test_dotfiles_are_not_flagged() -> None:
    """Ordinary dotfiles must be accepted (guards the guard against false positives)."""
    for good in (
        ".gitignore",
        ".kilo/supervisor-reports/.gitkeep",
        "research/hypotheses/futuresbasis_001.md",
        "src/data/yfinance_fetcher.py",
    ):
        assert not _INVALID_NAME.search(good), f"valid path flagged: {good!r}"
        assert not _INVALID_PATH_CHARS.search(good), f"valid path flagged: {good!r}"
    for bad in ("../escape.md", "/etc/passwd", "a//b", ".", "a/<b>.md"):
        assert _INVALID_NAME.search(bad) or _INVALID_PATH_CHARS.search(bad), (
            f"malformed path NOT flagged: {bad!r}"
        )


def test_canonical_hypothesis_file_present_and_unique() -> None:
    """``research/hypotheses/futuresbasis_001.md`` must be tracked exactly once.

    The defect this guards against was a *duplicate* phantom entry for this
    file: the canonical path was present and correct, but a second, malformed
    entry shadowed it in the index. A single canonical tracking is required.

    The legitimate ``research/experiments/futuresbasis_001.md`` experiment
    record shares the filename, so any *other* path ending in this filename is
    only accepted under a real ``research/`` subdir; a malformed shadow (e.g.
    the ``</rfl:parameter>...`` phantom) is rejected.
    """
    canonical = "research/hypotheses/futuresbasis_001.md"
    paths = _tracked_paths()
    assert paths.count(canonical) == 1, (
        f"expected exactly one tracked {canonical!r}, got {paths.count(canonical)}"
    )
    assert canonical in paths
    assert (REPO_ROOT / "research" / "hypotheses" / "futuresbasis_001.md").is_file()
    for p in paths:
        if p.endswith("futuresbasis_001.md") and p != canonical:
            assert p.startswith(("research/hypotheses/", "research/experiments/")), (
                f"unexpected tracked shadow of futuresbasis_001.md: {p!r}"
            )


# ---------------------------------------------------------------------------
# Synthetic unit coverage for the guard's regexes and path-decoding seams.
# Everything below monkeypatches ``_tracked_paths`` / ``subprocess.run`` and
# never touches the real index, the canonical state, or ``data/raw``.
# ---------------------------------------------------------------------------

_MODULE = sys.modules[__name__]
_CANONICAL = "research/hypotheses/futuresbasis_001.md"


@pytest.mark.parametrize(
    "bad",
    [
        "/etc/passwd",
        "a/",
        "a//b",
        ".",
        "..",
        "../escape.md",
        "a/../b",
        "a/..",
        "a/b/..",
        "//double-slash",
    ],
)
def test_invalid_name_regex_flags_malformed_shapes(bad: str) -> None:
    assert _INVALID_NAME.search(bad), f"malformed path NOT flagged: {bad!r}"


@pytest.mark.parametrize(
    "good",
    [
        ".gitignore",
        ".kilo/supervisor-reports/.gitkeep",
        ".../file.md",
        "..hidden/file.md",
        "x/..hidden",
        "x/.hidden/file.md",
        "a/./b",
        "a b.md",
        "research/hypotheses/futuresbasis_001.md",
    ],
)
def test_invalid_name_regex_accepts_dot_prefixed_and_dotted_names(
    good: str,
) -> None:
    # ``..`` only counts as a whole segment: ``...`` / ``..hidden`` segments
    # and a lone ``.`` segment inside a longer path are not parent escapes.
    assert not _INVALID_NAME.search(good), f"valid path flagged: {good!r}"


def test_empty_path_is_not_flagged_by_name_regex() -> None:
    # Emptiness is rejected by the ``not p`` clause in the integration test
    # (and filtered out by ``_tracked_paths``), not by this regex.
    assert _INVALID_NAME.search("") is None


@pytest.mark.parametrize(
    "bad_char",
    list('<>"\'`$\\|&;(){}[]') + ["\x00", "\t", "\n", "\x1f"],
)
def test_invalid_path_chars_regex_flags_each_metachar(bad_char: str) -> None:
    assert _INVALID_PATH_CHARS.search(f"a{bad_char}b.md"), (
        f"path with {bad_char!r} NOT flagged"
    )


@pytest.mark.parametrize(
    "good",
    [
        "a-b_c.d/e f.md",
        "src/data/yfinance_fetcher.py",
        ".gitignore",
        "a\x7fb.md",
        "capital-LETTERS-123.txt",
    ],
)
def test_invalid_path_chars_regex_accepts_ordinary_names(good: str) -> None:
    # Space and DEL (\x7f, outside the C0 range the regex covers) pass today.
    assert not _INVALID_PATH_CHARS.search(good), f"valid path flagged: {good!r}"


def test_tracked_paths_splits_on_nul_and_drops_empties(monkeypatch) -> None:
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return SimpleNamespace(stdout=b"a/b.md\x00c.md\x00\x00d.md\x00")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert _tracked_paths() == ["a/b.md", "c.md", "d.md"]
    assert seen["cmd"] == ["git", "-C", str(REPO_ROOT), "ls-files", "-z"]
    assert seen["kwargs"] == {"capture_output": True, "check": True}


def test_tracked_paths_empty_stdout_is_empty_list(monkeypatch) -> None:
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: SimpleNamespace(stdout=b"")
    )
    assert _tracked_paths() == []
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: SimpleNamespace(stdout=b"\x00\x00")
    )
    assert _tracked_paths() == []


def test_tracked_paths_surrogateescape_decodes_exotic_bytes(monkeypatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: SimpleNamespace(stdout=b"\xff\xfe.md\x00ok.md\x00"),
    )
    paths = _tracked_paths()
    assert paths == ["\udcff\udcfe.md", "ok.md"]


def test_no_phantom_passes_on_synthetic_good_list(monkeypatch) -> None:
    monkeypatch.setattr(
        _MODULE, "_tracked_paths", lambda: [".gitignore", "a/b.md", _CANONICAL]
    )
    test_no_phantom_tracked_paths()


@pytest.mark.parametrize(
    "bad_list",
    [
        [""],
        ["a/<b>.md"],
        ["/abs/path.md"],
        ["../escape.md"],
        ["good.md", "a//b.md"],
    ],
)
def test_no_phantom_fails_closed_on_synthetic_bad_list(monkeypatch, bad_list) -> None:
    monkeypatch.setattr(_MODULE, "_tracked_paths", lambda: bad_list)
    with pytest.raises(AssertionError):
        test_no_phantom_tracked_paths()


def test_no_phantom_message_truncates_to_first_ten_offenders(monkeypatch) -> None:
    bad_list = [f"a/<{i}>.md" for i in range(11)]
    monkeypatch.setattr(_MODULE, "_tracked_paths", lambda: bad_list)
    with pytest.raises(AssertionError) as excinfo:
        test_no_phantom_tracked_paths()
    message = str(excinfo.value)
    assert "'a/<0>.md'" in message
    assert "'a/<10>.md'" not in message


def test_canonical_unique_passes_with_allowed_shadows(monkeypatch) -> None:
    monkeypatch.setattr(
        _MODULE,
        "_tracked_paths",
        lambda: [
            _CANONICAL,
            "research/experiments/futuresbasis_001.md",
            "research/hypotheses/sub/futuresbasis_001.md",
            "src/other.py",
        ],
    )
    test_canonical_hypothesis_file_present_and_unique()


@pytest.mark.parametrize(
    "bad_list",
    [
        [_CANONICAL, _CANONICAL],
        ["research/experiments/futuresbasis_001.md"],
        [],
        [_CANONICAL, "evil/futuresbasis_001.md"],
        [_CANONICAL, "</rfl:parameter>research/hypotheses/futuresbasis_001.md"],
    ],
)
def test_canonical_unique_fails_on_duplicate_missing_or_shadow(
    monkeypatch, bad_list
) -> None:
    monkeypatch.setattr(_MODULE, "_tracked_paths", lambda: bad_list)
    with pytest.raises(AssertionError):
        test_canonical_hypothesis_file_present_and_unique()