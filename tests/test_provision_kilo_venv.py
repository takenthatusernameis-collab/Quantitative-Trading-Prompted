"""Regression tests for scripts/provision_kilo_venv.sh."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "provision_kilo_venv.sh"


def _stub_venv(root: Path) -> Path:
    venv = root / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text("#!/usr/bin/env bash\nexit 0\n")
    (venv / "bin" / "python").chmod(0o755)
    (venv / "bin" / "ruff").write_text("#!/usr/bin/env bash\necho ruff 0.0.0\nexit 0\n")
    (venv / "bin" / "ruff").chmod(0o755)
    return venv


def _stub_python3(stubbin: Path, *, fail_venv: bool = False, install_log: Path | None = None) -> None:
    stubbin.mkdir(parents=True, exist_ok=True)
    script = stubbin / "python3"
    lines = ["#!/usr/bin/env bash"]
    if install_log is not None:
        lines.append(f'printf \'%s\\n\' "$*" >> {install_log}')
    if fail_venv:
        lines.append("exit 1")
    else:
        lines.append('if [[ "$1" == "-m" && "$2" == "venv" ]]; then')
        lines.append('  dir="$3"')
        lines.append('  mkdir -p "$dir/bin"')
        lines.append('  printf \'#!/usr/bin/env bash\\nprintf "%%s\\\\n" "$*" >> "$STUB_LOG"\\nexit 0\\n\' > "$dir/bin/python"')
        lines.append('  printf \'#!/usr/bin/env bash\\necho ruff 0.0.0\\n\' > "$dir/bin/ruff"')
        lines.append('  chmod +x "$dir/bin/python" "$dir/bin/ruff"')
        lines.append("fi")
        lines.append("exit 0")
    script.write_text("\n".join(lines) + "\n")
    script.chmod(0o755)


def _run(venv: Path, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(SCRIPT), "--venv", str(venv)],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _stub_venv_incomplete(root: Path) -> Path:
    venv = root / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$*" == *"-c"* ]]; then exit 1; fi\n'
        "echo 'Python fake'\n"
        "exit 0\n"
    )
    (venv / "bin" / "python").chmod(0o755)
    (venv / "bin" / "ruff").write_text("#!/usr/bin/env bash\necho ruff 0.0.0\nexit 0\n")
    (venv / "bin" / "ruff").chmod(0o755)
    return venv


def _run_args(args: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_existing_provisioned_venv_is_noop(tmp_path: Path) -> None:
    venv = _stub_venv(tmp_path)
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "python3").write_text("#!/usr/bin/env bash\nexit 1\n")
    (tmp_path / "bin" / "python3").chmod(0o755)
    proc = _run(venv, {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "already provisioned" in proc.stdout


def test_provisions_when_venv_missing(tmp_path: Path) -> None:
    venv = tmp_path / "venv"
    log = tmp_path / "pip.log"
    stubbin = tmp_path / "bin"
    _stub_python3(stubbin, install_log=log)
    env = {"PATH": f"{stubbin}:{os.environ['PATH']}", "STUB_LOG": str(log)}
    proc = _run(venv, env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert venv.exists() and (venv / "bin" / "python").exists() and (venv / "bin" / "ruff").exists()
    assert "provisioned OK" in proc.stdout
    assert log.exists()
    assert any("pip install" in line for line in log.read_text().splitlines())


def test_venv_creation_failure_propagates(tmp_path: Path) -> None:
    venv = tmp_path / "venv"
    stubbin = tmp_path / "bin"
    _stub_python3(stubbin, fail_venv=True)
    env = {"PATH": f"{stubbin}:{os.environ['PATH']}"}
    proc = _run(venv, env)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "FATAL" in proc.stderr or "FATAL" in proc.stdout


def test_unprovisionable_venv_fails(tmp_path: Path) -> None:
    venv = tmp_path / "venv"
    stubbin = tmp_path / "bin"
    stubbin.mkdir(parents=True, exist_ok=True)
    # venv python exits 1 on import checks (-c) but succeeds for pip install
    script = stubbin / "python3"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == '-m' && \"$2\" == 'venv' ]]; then\n"
        "  dir=\"$3\"\n"
        "  mkdir -p \"$dir/bin\"\n"
        "  printf '#!/usr/bin/env bash\\nif [[ \"$1\" == \"-c\" ]]; then exit 1; fi\\nexit 0\\n' > \"$dir/bin/python\"\n"
        "  printf '#!/usr/bin/env bash\\necho ruff 0.0.0\\n' > \"$dir/bin/ruff\"\n"
        "  chmod +x \"$dir/bin/python\" \"$dir/bin/ruff\"\n"
        "fi\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = {"PATH": f"{stubbin}:{os.environ['PATH']}", "STUB_LOG": str(tmp_path / "pip.log")}
    proc = _run(venv, env)
    assert proc.returncode != 0, proc.stdout + proc.stderr


def test_check_mode_accepts_complete_environment(tmp_path: Path) -> None:
    venv = _stub_venv(tmp_path)
    proc = _run_args(["--check", "--venv", str(venv)])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ready:" in proc.stdout


def test_check_mode_rejects_incomplete_environment(tmp_path: Path) -> None:
    venv = _stub_venv_incomplete(tmp_path)
    proc = _run_args(["--check", "--venv", str(venv)])
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "incomplete:" in proc.stdout


def test_check_mode_missing_venv_is_incomplete(tmp_path: Path) -> None:
    proc = _run_args(["--check", "--venv", str(tmp_path / "absent")])
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "incomplete:" in proc.stdout
