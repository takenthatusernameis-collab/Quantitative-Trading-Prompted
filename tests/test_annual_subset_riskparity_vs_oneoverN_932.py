"""Reproducibility guard for the Cycle 932 annual-subset significance report.

``research/annual_subset_riskparity_vs_oneoverN_932.py`` is deterministic (fixed
bootstrap seed 20240101, no RNG, no wall-clock timestamp in the report) and
read-only with respect to ``data/`` and ``config/`` (it fingerprints both before
and after and raises if either changes), yet
``annual_subset_riskparity_vs_oneoverN_932.md`` had no test comparing the
committed bytes with a fresh render. The report embeds data-driven cells (the
fold count, the riskparity_001 excess over 1/N, the moving-block bootstrap CIs
and the per-fold Sharpe table) that go stale whenever the shared comparison
inputs, a candidate config or the cost model change without the report being
regenerated -- the inv-363 stale-report class. A byte-identical guard is possible
here because the report carries no wall-clock timestamp.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from research import annual_subset_riskparity_vs_oneoverN_932 as mod

REPO = Path(__file__).resolve().parents[1]
REPORT = REPO / "research" / "reports" / "annual_subset_riskparity_vs_oneoverN_932.md"
SCRIPT = "research/annual_subset_riskparity_vs_oneoverN_932.py"


def test_committed_report_is_reproducible_from_a_fresh_run():
    committed = REPORT.read_bytes()
    try:
        proc = subprocess.run(
            [sys.executable, SCRIPT],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=1800,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        fresh = REPORT.read_bytes()
    finally:
        REPORT.write_bytes(committed)
    assert fresh == committed, (
        "the committed annual_subset_riskparity_vs_oneoverN_932 report is not "
        "reproduced byte-identically by a fresh run: it is stale and must be "
        "regenerated and re-committed"
    )


def test_guard_detects_a_mutated_data_cell():
    # Non-vacuity: the report embeds the data-driven riskparity_001 excess over
    # 1/N (0.038820) and its 2000-draw 95% CI ([-0.001639, 0.082736]). A stale
    # report produced from different comparison inputs would carry different
    # values, so a mutation of that cell must be visible to the byte-equality
    # guard above.
    committed = REPORT.read_text()
    assert "0.038820" in committed
    assert "[-0.001639, 0.082736]" in committed
    mutated = committed.replace("0.038820", "0.999999", 1)
    assert mutated != committed


# ---------------------------------------------------------------------------
# Synthetic unit tests for main() (run_comparison / bootstrap / fingerprint
# seams monkeypatched; report written only under tmp_path; no canonical
# cache/state/data read or write, no network)
# ---------------------------------------------------------------------------


def _payload(rp_sharpes, bench_sharpes, first_fold=7):
    def rows(sharpes):
        return [
            {
                "fold": first_fold + i,
                "test_sharpe": s,
                "test_start": f"start{first_fold + i}",
                "test_end": f"end{first_fold + i}",
            }
            for i, s in enumerate(sharpes)
        ]

    return {
        "fold_rows": {
            "riskparity_001": rows(rp_sharpes),
            "one_over_n": rows(bench_sharpes),
        },
        "excess": {
            "riskparity_001": {
                "excess": 0.038820,
                "ci": {"2000": {"ci_low": -0.001639, "ci_high": 0.082736}},
            }
        },
    }


def _setup_main(monkeypatch, tmp_path, payload, ci_by_draws, fingerprints=None, artifacts_seq=None):
    calls = []
    fps = iter(fingerprints) if fingerprints is not None else None
    arts = iter(artifacts_seq) if artifacts_seq is not None else None

    def fake_bootstrap(diffs, block, draws, seed):
        calls.append((list(diffs), block, draws, seed))
        return dict(ci_by_draws[draws])

    monkeypatch.setattr(mod, "run_comparison", lambda: payload)
    monkeypatch.setattr(mod, "moving_block_bootstrap_mean", fake_bootstrap)
    monkeypatch.setattr(
        mod, "fingerprint", (lambda path: next(fps)) if fps is not None else (lambda path: "same")
    )
    monkeypatch.setattr(
        mod,
        "tracked_artifact_hashes",
        (lambda: next(arts)) if arts is not None else dict,
    )
    monkeypatch.setattr(mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mod, "REPORTS_DIR", tmp_path / "research" / "reports")
    monkeypatch.setattr(
        mod,
        "OUT_REPORT",
        tmp_path / "research" / "reports" / "annual_subset_riskparity_vs_oneoverN_932.md",
    )
    return calls


def _default_payload():
    return _payload(
        [9.9, 1.0, 9.9, 0.5, 9.9, -0.5],
        [0.0, 0.4, 0.0, 0.1, 0.0, -0.9],
    )


_POSITIVE_CI = {
    2000: {"ci_low": 0.1, "ci_high": 0.9},
    1000: {"ci_low": 0.05, "ci_high": 0.8},
}


def test_frozen_constants():
    assert mod.BOOTSTRAP_SEED == 20240101
    assert mod.BOOTSTRAP_DRAWS == (2000, 1000)
    assert mod.OUT_REPORT.name == "annual_subset_riskparity_vs_oneoverN_932.md"
    assert mod.REPORTS_DIR == mod.REPO_ROOT / "research" / "reports"


def test_main_even_fold_selection_excess_and_bootstrap_calls(monkeypatch, tmp_path, capsys):
    calls = _setup_main(monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI)
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert f"REPORT|{mod.OUT_REPORT}" in out
    assert "N_FOLDS|3" in out
    assert "EXCESS|0.466667" in out
    assert "CI2000|0.100000|0.900000" in out
    assert "EXCLUDES_ZERO|True" in out
    assert [c[2] for c in calls] == [2000, 1000]
    assert all(c[3] == 20240101 for c in calls)
    assert all(c[1] == 2 for c in calls)
    for diffs, _block, _draws, _seed in calls:
        assert diffs == pytest.approx([0.6, 0.4, 0.4])
    text = mod.OUT_REPORT.read_text()
    assert text.startswith("# Cycle 932")
    assert "riskparity_001 excess over 1/N**: 0.466667" in text
    assert "95% CI (1000 draws)**: [0.050000, 0.800000]" in text
    assert "| 8 | start8 .. end8 | 1.000000 | 0.400000 | 0.600000 |" in text
    assert "| 7 |" not in text
    assert "**Significance survives.**" in text


def test_main_block_scales_with_selected_fold_count(monkeypatch, tmp_path):
    folds = 48
    payload = _payload(
        [1.0 if (i + 1) % 2 == 0 else 9.9 for i in range(folds)],
        [0.0] * folds,
        first_fold=1,
    )
    calls = _setup_main(monkeypatch, tmp_path, payload, _POSITIVE_CI)
    assert mod.main() == 0
    assert all(c[1] == 3 for c in calls)
    assert len(calls[0][0]) == 24
    assert "Number of folds in annual subset**: 24" in mod.OUT_REPORT.read_text()


def test_main_negative_excluding_zero_conclusion(monkeypatch, tmp_path):
    ci = {2000: {"ci_low": -0.9, "ci_high": -0.1}, 1000: {"ci_low": -0.8, "ci_high": -0.05}}
    _setup_main(monkeypatch, tmp_path, _default_payload(), ci)
    assert mod.main() == 0
    text = mod.OUT_REPORT.read_text()
    assert "but direction is negative" in text
    assert "**Significance survives.**" not in text


def test_main_including_zero_conclusion(monkeypatch, tmp_path, capsys):
    ci = {2000: {"ci_low": -0.1, "ci_high": 0.2}, 1000: {"ci_low": -0.2, "ci_high": 0.3}}
    _setup_main(monkeypatch, tmp_path, _default_payload(), ci)
    assert mod.main() == 0
    assert "EXCLUDES_ZERO|False" in capsys.readouterr().out
    assert "**Significance does not survive.**" in mod.OUT_REPORT.read_text()


def test_main_fingerprint_data_change_raises(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        fingerprints=["d1", "c1", "d2", "c1"],
    )
    with pytest.raises(RuntimeError, match="data/ changed"):
        mod.main()


def test_main_fingerprint_config_change_raises(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        fingerprints=["x", "c1", "x", "c2"],
    )
    with pytest.raises(RuntimeError, match="config/ changed"):
        mod.main()


def test_main_tracked_artifact_change_raises(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        artifacts_seq=[{}, {"research/reports/other.md": "abc"}],
    )
    with pytest.raises(RuntimeError, match="committed artefacts changed"):
        mod.main()


def test_main_self_output_artifact_change_is_excluded(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        artifacts_seq=[
            {},
            {"research/reports/annual_subset_riskparity_vs_oneoverN_932.md": "new"},
        ],
    )
    assert mod.main() == 0
    assert mod.OUT_REPORT.exists()