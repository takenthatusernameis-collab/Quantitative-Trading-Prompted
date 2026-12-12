import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research import paper_trading_record_status_audit as audit_mod

STATE_PATH = Path("data/processed/paper_trading_state.yaml")
REPORT_PATH = Path("research/reports/paper_trading_record_status_001.md")
EXPERIMENT_PATH = Path("research/experiments/paper_trading_record_status_001.md")


def test_tool():
    state = yaml.safe_load(STATE_PATH.read_text())
    sessions = len(state["cumulative_returns"])
    last_run_date = state["last_run_date"]
    assert REPORT_PATH.read_text() == (
        f"# Paper trading record status\n\nsessions: {sessions}\nlast_run_date: {last_run_date}\n"
    )
    assert EXPERIMENT_PATH.read_text() == (
        f"# Paper trading record status experiment\n\nsessions: {sessions}\n"
    )

    r = subprocess.run(
        [sys.executable, "research/paper_trading_record_status_audit.py"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0
    assert "OVERALL: PASS" in r.stdout
    assert REPORT_PATH.exists()
    assert EXPERIMENT_PATH.exists()


def test_real_audit_regenerates_from_post_extend_state(tmp_path: Path) -> None:
    # The orchestrator's cmd4b runs the real audit script after cmd2 appends a
    # session. Its only prior coverage (tests/test_post_gate_orchestrator.py)
    # uses stub interpreters and asserts call ordering, never the real script's
    # output on a real post-extend state. This exercises the real script in an
    # isolated tree (its REPO_ROOT derives from __file__) against a simulated
    # post-extend state (sessions 3 / 2026-11-17) and asserts the regenerated
    # artifacts match the state, then proves the regen is load-bearing: leaving
    # stale pre-extend artifacts (sessions 2 / 2026-11-16) must NOT match.
    research = tmp_path / "research"
    research.mkdir()
    audit = research / "paper_trading_record_status_audit.py"
    audit.write_text(Path("research/paper_trading_record_status_audit.py").read_text())
    state_path = tmp_path / "data" / "processed" / "paper_trading_state.yaml"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(
        yaml.safe_dump(
            {"cumulative_returns": [0.0, 0.01, -0.005], "last_run_date": "2026-11-17"}
        )
    )

    r = subprocess.run(
        [sys.executable, str(audit)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert "OVERALL: PASS" in r.stdout

    report = tmp_path / "research" / "reports" / "paper_trading_record_status_001.md"
    experiment = (
        tmp_path / "research" / "experiments" / "paper_trading_record_status_001.md"
    )
    expected_report = (
        "# Paper trading record status\n\nsessions: 3\nlast_run_date: 2026-11-17\n"
    )
    assert report.read_text() == expected_report
    assert experiment.read_text() == (
        "# Paper trading record status experiment\n\nsessions: 3\n"
    )

    # Load-bearing: a stale pre-extend artifact must not match the post-extend
    # state, so cmd4b regeneration is genuinely required after an extend.
    stale = "# Paper trading record status\n\nsessions: 2\nlast_run_date: 2026-11-16\n"
    assert stale != expected_report


def _run_audit_in_tmp(tmp_path: Path, state: dict) -> subprocess.CompletedProcess[str]:
    """Run a copy of the real audit script in tmp_path against ``state``."""
    research = tmp_path / "research"
    research.mkdir()
    audit = research / "paper_trading_record_status_audit.py"
    audit.write_text(Path("research/paper_trading_record_status_audit.py").read_text())
    state_path = tmp_path / "data" / "processed" / "paper_trading_state.yaml"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(yaml.safe_dump(state))
    return subprocess.run(
        [sys.executable, str(audit)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )


def test_divergent_session_arrays_fail_closed(tmp_path: Path) -> None:
    # The artifact reports one "sessions" count, but the state carries that count
    # in parallel arrays (cumulative_returns / cumulative_dates / run_history).
    # The committed handoff's runs= anchor is len(run_history); the drift
    # computation already defends against the arrays diverging. A present
    # run_history whose length disagrees with cumulative_returns must fail the
    # audit closed rather than silently report the misleading count as PASS.
    r = _run_audit_in_tmp(
        tmp_path,
        {
            "cumulative_returns": [0.0, 0.01, -0.005],
            "cumulative_dates": ["2026-11-13", "2026-11-14", "2026-11-17"],
            "run_history": [{"date": "2026-11-13"}, {"date": "2026-11-14"}],
            "last_run_date": "2026-11-17",
        },
    )
    assert r.returncode != 0, r.stdout
    assert "OVERALL: PASS" not in r.stdout, r.stdout
    assert "divergence" in r.stderr, r.stderr


def test_divergent_cumulative_dates_fail_closed(tmp_path: Path) -> None:
    # Symmetric case: a present cumulative_dates that disagrees with
    # cumulative_returns must also fail closed (not only run_history).
    r = _run_audit_in_tmp(
        tmp_path,
        {
            "cumulative_returns": [0.0, 0.01, -0.005],
            "cumulative_dates": ["2026-11-13", "2026-11-14"],
            "last_run_date": "2026-11-17",
        },
    )
    assert r.returncode != 0, r.stdout
    assert "OVERALL: PASS" not in r.stdout, r.stdout
    assert "divergence" in r.stderr, r.stderr


def test_agreeing_session_arrays_still_pass(tmp_path: Path) -> None:
    # Positive complement: parallel arrays that agree on the count must pass, so
    # the fail-closed guard is not a net regression on healthy states.
    r = _run_audit_in_tmp(
        tmp_path,
        {
            "cumulative_returns": [0.0, 0.01, -0.005],
            "cumulative_dates": ["2026-11-13", "2026-11-14", "2026-11-17"],
            "run_history": [
                {"date": "2026-11-13"},
                {"date": "2026-11-14"},
                {"date": "2026-11-17"},
            ],
            "last_run_date": "2026-11-17",
        },
    )
    assert r.returncode == 0, r.stderr
    assert "OVERALL: PASS" in r.stdout, r.stdout
    report = tmp_path / "research" / "reports" / "paper_trading_record_status_001.md"
    assert report.read_text() == (
        "# Paper trading record status\n\nsessions: 3\nlast_run_date: 2026-11-17\n"
    )


def _bind_tmp_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: dict):
    """Point the audit module at a tmp state/artifacts; return artifact paths."""
    state_path = tmp_path / "data" / "processed" / "paper_trading_state.yaml"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(yaml.safe_dump(state))
    report_path = tmp_path / "research" / "reports" / "paper_trading_record_status_001.md"
    experiment_path = (
        tmp_path / "research" / "experiments" / "paper_trading_record_status_001.md"
    )
    monkeypatch.setattr(audit_mod, "STATE_PATH", state_path)
    monkeypatch.setattr(audit_mod, "REPORT_PATH", report_path)
    monkeypatch.setattr(audit_mod, "EXPERIMENT_PATH", experiment_path)
    return state_path, report_path, experiment_path


def test_constants_pin_canonical_paths() -> None:
    assert audit_mod.REPO_ROOT == REPO_ROOT
    assert audit_mod.STATE_PATH == REPO_ROOT / "data/processed/paper_trading_state.yaml"
    assert audit_mod.REPORT_PATH == (
        REPO_ROOT / "research/reports/paper_trading_record_status_001.md"
    )
    assert audit_mod.EXPERIMENT_PATH == (
        REPO_ROOT / "research/experiments/paper_trading_record_status_001.md"
    )


def test_main_single_session_writes_exact_artifacts_and_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {"cumulative_returns": [0.0], "last_run_date": "2026-11-13"},
    )
    assert audit_mod.main() == 0
    assert capsys.readouterr().out == "OVERALL: PASS\n"
    assert report.read_text() == (
        "# Paper trading record status\n\nsessions: 1\nlast_run_date: 2026-11-13\n"
    )
    assert experiment.read_text() == (
        "# Paper trading record status experiment\n\nsessions: 1\n"
    )


def test_main_agreeing_parallel_arrays_report_exact_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {
            "cumulative_returns": [0.0, 0.01, -0.005],
            "cumulative_dates": ["2026-11-13", "2026-11-14", "2026-11-17"],
            "run_history": [
                {"date": "2026-11-13"},
                {"date": "2026-11-14"},
                {"date": "2026-11-17"},
            ],
            "last_run_date": "2026-11-17",
        },
    )
    assert audit_mod.main() == 0
    assert "sessions: 3\n" in report.read_text()
    assert experiment.read_text() == (
        "# Paper trading record status experiment\n\nsessions: 3\n"
    )


def test_main_absent_parallel_arrays_pass_minimal_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Absent cumulative_dates/run_history keys are skipped (state.get -> None),
    # so a minimal state carrying only cumulative_returns is still valid.
    _, report, _ = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {"cumulative_returns": [0.0, 0.01], "last_run_date": "2026-11-14"},
    )
    assert audit_mod.main() == 0
    assert "sessions: 2\n" in report.read_text()


def test_main_none_parallel_arrays_are_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Explicit nulls take the same `is not None` skip as absent keys.
    _, report, _ = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {
            "cumulative_returns": [0.0],
            "cumulative_dates": None,
            "run_history": None,
            "last_run_date": "2026-11-13",
        },
    )
    assert audit_mod.main() == 0
    assert "sessions: 1\n" in report.read_text()


def test_main_empty_cumulative_returns_fails_closed_without_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {"cumulative_returns": [], "last_run_date": "2026-11-13"},
    )
    with pytest.raises(AssertionError):
        audit_mod.main()
    assert not report.exists()
    assert not experiment.exists()


def test_main_missing_cumulative_returns_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # state.get("cumulative_returns", []) defaults to [] -> n == 0 assert fires.
    _bind_tmp_state(tmp_path, monkeypatch, {"last_run_date": "2026-11-13"})
    with pytest.raises(AssertionError):
        audit_mod.main()


@pytest.mark.parametrize("last_run_date", [None, ""])
def test_main_missing_or_empty_last_run_date_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, last_run_date: object
) -> None:
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {"cumulative_returns": [0.0], "last_run_date": last_run_date},
    )
    with pytest.raises(AssertionError):
        audit_mod.main()
    assert not report.exists()
    assert not experiment.exists()


def test_main_longer_parallel_array_fails_closed_with_divergence_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {
            "cumulative_returns": [0.0, 0.01],
            "cumulative_dates": ["2026-11-13", "2026-11-14", "2026-11-17"],
            "last_run_date": "2026-11-14",
        },
    )
    with pytest.raises(AssertionError, match="state session-count divergence") as exc:
        audit_mod.main()
    assert "3 entries in 'cumulative_dates' != 2 cumulative_returns" in str(exc.value)
    assert not report.exists()
    assert not experiment.exists()


def test_main_empty_run_history_diverges_from_one_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An empty (present, non-None) run_history is NOT skipped: len 0 != 1.
    _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {
            "cumulative_returns": [0.0],
            "run_history": [],
            "last_run_date": "2026-11-13",
        },
    )
    with pytest.raises(AssertionError, match="state session-count divergence"):
        audit_mod.main()


def test_main_second_array_divergence_writes_neither_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # cumulative_dates agrees but run_history diverges: the check loop runs
    # before any write, so a late divergence leaves no partial artifacts.
    _, report, experiment = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {
            "cumulative_returns": [0.0, 0.01],
            "cumulative_dates": ["2026-11-13", "2026-11-14"],
            "run_history": [{"date": "2026-11-13"}],
            "last_run_date": "2026-11-14",
        },
    )
    with pytest.raises(AssertionError, match="'run_history'"):
        audit_mod.main()
    assert not report.exists()
    assert not experiment.exists()


def test_main_never_mutates_state_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state_path, _, _ = _bind_tmp_state(
        tmp_path,
        monkeypatch,
        {"cumulative_returns": [0.0], "last_run_date": "2026-11-13"},
    )
    before = hashlib.sha256(state_path.read_bytes()).hexdigest()
    assert audit_mod.main() == 0
    assert hashlib.sha256(state_path.read_bytes()).hexdigest() == before
