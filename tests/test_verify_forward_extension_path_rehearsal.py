"""End-to-end regression test for the Monday forward-extension rehearsal.

Runs ``research/verify_forward_extension_path.py``, which builds a synthetic
finalized bar for the session after the committed state's ``last_run_date`` and
exercises the real extension path. The rehearsal asserts the full acceptance
path: one extension with one state write, a valid provider digest (schema 1 and
a complete universe), a byte-identical idempotent re-run (orchestrator cmd4),
and that the canonical state and ``data/raw`` are untouched.

The rehearsal is offline: it seeds a scratch cache from the committed
``data/raw`` and never writes the canonical dataset.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "research" / "verify_forward_extension_path.py"


def test_forward_extension_rehearsal_passes_end_to_end() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    assert "RESULT: PASS" in output, output
    assert "idempotent RESULT" in output, output
    assert "canonical state hash unchanged: True" in output, output
    assert "canonical data/raw unchanged: True" in output, output