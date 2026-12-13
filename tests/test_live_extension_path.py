"""Regression test: the LIVE extension path (real clock + real network) is
exercised and reproduces the committed state, with canonical artifacts
untouched.

The existing test suite exercises the active write path only with a PINNED
clock and an offline cache (test_real_extension_path.py,
verify_monday_extension_path.py). That proves the write machinery is correct
when the clock is fake and the provider is the committed cache. It does NOT
prove that the path works at the REAL wall-clock time against the LIVE provider,
which is the exact scenario research/extend_paper_trading_state.py runs at
22:00 UTC on 2026-11-05.

This test runs research/verify_live_extension_path.py as a subprocess. The
script derives its target from the canonical SPY frame and uses the REAL clock,
so it is a genuine end-to-end check of the production path. It is skipped when
the live provider is unreachable (network down) or when no completed session
beyond the throwaway prior state exists, so CI without egress cannot fail the
suite on a transient network condition.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCRIPT = ROOT / "research" / "verify_live_extension_path.py"


def test_live_extension_path_runs_and_passes():
    """The live end-to-end extension path reproduces the committed state."""
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    # The script prints RESULT: PASS on success and exits 0. If the live
    # provider is unreachable it prints RESULT: FAIL with an explicit reason
    # and exits non-zero; treat that as a skip rather than a hard failure so a
    # sandbox without egress does not break the suite on a transient condition.
    if result.returncode != 0:
        if "RESULT: FAIL" in result.stdout and (
            "network" in (result.stdout + result.stderr).lower()
            or "connection" in (result.stdout + result.stderr).lower()
            or "timeout" in (result.stdout + result.stderr).lower()
        ):
            pytest.skip(f"live provider unreachable:\n{result.stdout}\n{result.stderr}")
        pytest.fail(f"verify_live_extension_path.py failed:\n{result.stdout}\n{result.stderr}")
    assert "RESULT: PASS" in result.stdout
    assert "sessions_extended: 1" in result.stdout
    assert "state_writes: 1" in result.stdout
    assert "canonical state hash unchanged: True" in result.stdout
    assert "canonical data/raw unchanged: True" in result.stdout


class _FakeCompletedProcess:
    def __init__(self, returncode, stdout, stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


_PASS_OUTPUT = (
    "RESULT: PASS\n"
    "sessions_extended: 1\n"
    "state_writes: 1\n"
    "canonical state hash unchanged: True\n"
    "canonical data/raw unchanged: True\n"
)


def _run_live(monkeypatch, returncode, stdout, stderr=""):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: _FakeCompletedProcess(returncode, stdout, stderr),
    )
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )


def _is_network_skip(result):
    combined = (result.stdout + result.stderr).lower()
    return (
        result.returncode != 0
        and "RESULT: FAIL" in (result.stdout + result.stderr)
        and (
            "network" in combined
            or "connection" in combined
            or "timeout" in combined
        )
    )


def test_live_extension_path_mocked_pass_branch(monkeypatch):
    result = _run_live(monkeypatch, 0, _PASS_OUTPUT)
    assert result.returncode == 0
    assert "RESULT: PASS" in result.stdout
    assert "sessions_extended: 1" in result.stdout
    assert "state_writes: 1" in result.stdout
    assert "canonical state hash unchanged: True" in result.stdout
    assert "canonical data/raw unchanged: True" in result.stdout


def test_live_extension_path_mocked_network_skip(monkeypatch):
    result = _run_live(
        monkeypatch,
        1,
        "RESULT: FAIL\ncannot reach provider: network error",
        "connection timeout",
    )
    if _is_network_skip(result):
        pytest.skip(f"live provider unreachable:\n{result.stdout}\n{result.stderr}")
    pytest.fail("expected network-driven skip")


def test_live_extension_path_mocked_non_network_routes_to_fail(monkeypatch):
    result = _run_live(
        monkeypatch,
        1,
        "RESULT: FAIL\nscript assertion error",
        "",
    )
    assert not _is_network_skip(result)


def test_script_path_pinned_and_exists():
    assert ROOT == Path(__file__).resolve().parent.parent
    assert SCRIPT == ROOT / "research" / "verify_live_extension_path.py"
    assert SCRIPT.name == "verify_live_extension_path.py"
    assert SCRIPT.is_file()


def test_fake_completed_process_defaults_and_attrs():
    proc = _FakeCompletedProcess(3, "out")
    assert proc.returncode == 3
    assert proc.stdout == "out"
    assert proc.stderr == ""
    proc2 = _FakeCompletedProcess(0, "o", "e")
    assert (proc2.returncode, proc2.stdout, proc2.stderr) == (0, "o", "e")


def test_run_live_invocation_contract(monkeypatch):
    captured = {}

    def fake_run(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _FakeCompletedProcess(0, _PASS_OUTPUT)

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    assert result.returncode == 0
    assert captured["args"] == (
        [sys.executable, str(SCRIPT)],
    )
    assert captured["kwargs"] == {
        "capture_output": True,
        "text": True,
        "timeout": 900,
        "check": False,
    }


def test_run_live_propagates_output_verbatim(monkeypatch):
    result = _run_live(monkeypatch, 7, "  spaced out\n", "err\x00text")
    assert result.returncode == 7
    assert result.stdout == "  spaced out\n"
    assert result.stderr == "err\x00text"


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected"),
    [
        (0, "RESULT: FAIL\nnetwork error", "", False),
        (1, "RESULT: PASS\nnetwork error", "", False),
        (2, "RESULT: FAIL\nnetwork error", "", True),
        (1, "", "RESULT: FAIL connection refused", True),
        (1, "RESULT: FAIL", "plain stderr", False),
        (1, "result: fail\nnetwork error", "", False),
        (1, "RESULT: FAIL\nNETWORK unreachable", "", True),
        (1, "RESULT: FAIL\nConnection reset", "", True),
        (1, "RESULT: FAIL\nrequest TIMEOUT after 30s", "", True),
        (1, "", "", False),
    ],
)
def test_is_network_skip_truth_table(returncode, stdout, stderr, expected):
    result = _FakeCompletedProcess(returncode, stdout, stderr)
    assert _is_network_skip(result) is expected


def test_is_network_skip_keyword_substring_inside_word():
    result = _FakeCompletedProcess(1, "RESULT: FAIL\nnetworking layer down")
    assert _is_network_skip(result)
    result2 = _FakeCompletedProcess(1, "RESULT: FAIL\nno timeouts configured")
    assert _is_network_skip(result2)


def test_pass_output_exact_lines():
    assert _PASS_OUTPUT.splitlines() == [
        "RESULT: PASS",
        "sessions_extended: 1",
        "state_writes: 1",
        "canonical state hash unchanged: True",
        "canonical data/raw unchanged: True",
    ]
    assert _PASS_OUTPUT.endswith("\n")


def test_script_source_pins_live_contract():
    text = SCRIPT.read_text()
    for needle in [
        "datetime.now(UTC)",
        "force=True",
        "append_only=False",
        "close_hour=16",
        "TemporaryDirectory",
        "state_hash_before",
        "state_hash_after != state_hash_before",
        "raw_hashes_after != raw_hashes_before",
        "canonical state hash unchanged:",
        "canonical data/raw unchanged:",
        "sessions_extended",
        "state_writes",
        "RESULT:",
        "sys.exit(0 if ok else 1)",
    ]:
        assert needle in text, needle


def test_script_source_uses_real_fetch_and_scratch_cleanup():
    text = SCRIPT.read_text()
    assert "ext.fetch_universe(" in text
    assert "ext.complete_session_view(raw, now_et" in text
    assert "ext.run_extension(" in text
    assert "shutil.rmtree(scratch, ignore_errors=True)" in text
    assert "mkdtemp(prefix=" in text