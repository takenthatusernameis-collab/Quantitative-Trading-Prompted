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
import warnings
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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


# ---------------------------------------------------------------------------
# Further synthetic branch tests (session 7): block boundaries, empty
# selection, fail-closed missing inputs, CI-zero boundaries, duplicate
# benchmark folds, primary-CI selection, fingerprint paths, artifact
# removal, context formatting, and write-before-verify ordering
# ---------------------------------------------------------------------------


def _payload_folds(rp_rows, bench_rows):
    return {
        "fold_rows": {"riskparity_001": rp_rows, "one_over_n": bench_rows},
        "excess": {
            "riskparity_001": {
                "excess": 0.038820,
                "ci": {"2000": {"ci_low": -0.001639, "ci_high": 0.082736}},
            }
        },
    }


def _row(fold, sharpe):
    return {
        "fold": fold,
        "test_sharpe": sharpe,
        "test_start": f"start{fold}",
        "test_end": f"end{fold}",
    }


def test_main_block_boundary_sixteen_vs_twentyfour_folds(monkeypatch, tmp_path):
    for selected, expected_block, sub in ((16, 2, "a"), (24, 3, "b")):
        sub_path = tmp_path / sub
        sub_path.mkdir()
        rp = [_row(i, 1.0) for i in range(1, 2 * selected + 1)]
        bench = [_row(i, 0.0) for i in range(1, 2 * selected + 1)]
        calls = _setup_main(
            monkeypatch, sub_path, _payload_folds(rp, bench), _POSITIVE_CI
        )
        assert mod.main() == 0
        assert {c[1] for c in calls} == {expected_block}
        assert len(calls[0][0]) == selected


def test_main_empty_even_selection_nan_excess(monkeypatch, tmp_path, capsys):
    rp = [_row(7, 1.0), _row(9, 2.0)]
    bench = [_row(7, 0.0), _row(9, 0.0)]
    ci = {2000: {"ci_low": -0.1, "ci_high": 0.2}, 1000: {"ci_low": -0.2, "ci_high": 0.3}}
    calls = _setup_main(monkeypatch, tmp_path, _payload_folds(rp, bench), ci)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        assert mod.main() == 0
    out = capsys.readouterr().out
    assert "N_FOLDS|0" in out
    assert "EXCESS|nan" in out
    assert [c[0] for c in calls] == [[], []]
    assert {c[1] for c in calls} == {2}
    text = mod.OUT_REPORT.read_text()
    assert "| 7 |" not in text and "| 9 |" not in text
    assert "**Significance does not survive.**" in text


def test_main_missing_benchmark_fold_keyerror_no_write(monkeypatch, tmp_path):
    payload = _default_payload()
    payload["fold_rows"]["one_over_n"] = payload["fold_rows"]["one_over_n"][:1]
    _setup_main(monkeypatch, tmp_path, payload, _POSITIVE_CI)
    with pytest.raises(KeyError, match="8"):
        mod.main()
    assert not mod.OUT_REPORT.exists()


def test_main_missing_excess_key_keyerror_after_bootstrap_no_write(monkeypatch, tmp_path):
    payload = _default_payload()
    del payload["excess"]
    calls = _setup_main(monkeypatch, tmp_path, payload, _POSITIVE_CI)
    with pytest.raises(KeyError, match="excess"):
        mod.main()
    assert len(calls) == 2
    assert not mod.OUT_REPORT.exists()


def test_main_run_comparison_error_propagates_no_write(monkeypatch, tmp_path):
    _setup_main(monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI)

    def boom():
        raise RuntimeError("comparison failed")

    monkeypatch.setattr(mod, "run_comparison", boom)
    with pytest.raises(RuntimeError, match="comparison failed"):
        mod.main()
    assert not mod.OUT_REPORT.exists()


def test_main_ci_low_exactly_zero_includes_zero(monkeypatch, tmp_path, capsys):
    ci = {2000: {"ci_low": 0.0, "ci_high": 0.5}, 1000: {"ci_low": 0.0, "ci_high": 0.4}}
    _setup_main(monkeypatch, tmp_path, _default_payload(), ci)
    assert mod.main() == 0
    assert "EXCLUDES_ZERO|False" in capsys.readouterr().out
    assert "**Significance does not survive.**" in mod.OUT_REPORT.read_text()


def test_main_ci_high_exactly_zero_includes_zero(monkeypatch, tmp_path, capsys):
    ci = {2000: {"ci_low": -0.5, "ci_high": 0.0}, 1000: {"ci_low": -0.4, "ci_high": 0.0}}
    _setup_main(monkeypatch, tmp_path, _default_payload(), ci)
    assert mod.main() == 0
    assert "EXCLUDES_ZERO|False" in capsys.readouterr().out
    assert "**Significance does not survive.**" in mod.OUT_REPORT.read_text()


def test_main_duplicate_benchmark_fold_last_wins(monkeypatch, tmp_path):
    payload = _payload([2.0, 2.0], [0.0, 10.0])
    payload["fold_rows"]["one_over_n"].append(_row(8, 0.5))
    calls = _setup_main(monkeypatch, tmp_path, payload, _POSITIVE_CI)
    assert mod.main() == 0
    assert calls[0][0] == pytest.approx([1.5])
    assert "| 8 | start8 .. end8 | 2.000000 | 0.500000 | 1.500000 |" in (
        mod.OUT_REPORT.read_text()
    )


def test_main_primary_ci_is_first_draws_entry(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mod, "BOOTSTRAP_DRAWS", (1000, 2000))
    calls = _setup_main(monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI)
    assert mod.main() == 0
    assert [c[2] for c in calls] == [1000, 2000]
    assert "CI2000|0.050000|0.800000" in capsys.readouterr().out
    text = mod.OUT_REPORT.read_text()
    assert "- **95% CI (2000 draws)**: [0.050000, 0.800000]" in text
    assert "- **95% CI (1000 draws)**: [0.050000, 0.800000]" in text


def test_main_fingerprint_paths_data_config_before_after(monkeypatch, tmp_path):
    _setup_main(monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI)
    seen = []

    def fake_fp(path):
        seen.append(Path(path))
        return "same"

    monkeypatch.setattr(mod, "fingerprint", fake_fp)
    assert mod.main() == 0
    assert seen == [
        tmp_path / "data",
        tmp_path / "config",
        tmp_path / "data",
        tmp_path / "config",
    ]


def test_main_artifact_removed_raises(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        artifacts_seq=[{"research/reports/other.md": "abc"}, {}],
    )
    with pytest.raises(RuntimeError, match="committed artefacts changed"):
        mod.main()


def test_main_context_uses_payload_excess_formatting(monkeypatch, tmp_path):
    payload = _payload([1, 2, 3, 4], [0, 0, 0, 0])
    payload["excess"]["riskparity_001"]["excess"] = -0.1234567
    payload["excess"]["riskparity_001"]["ci"]["2000"] = {
        "ci_low": -1.5,
        "ci_high": 2.25,
    }
    _setup_main(monkeypatch, tmp_path, payload, _POSITIVE_CI)
    assert mod.main() == 0
    text = mod.OUT_REPORT.read_text()
    assert "excess over 1/N is +-0.123457" in text
    assert "bootstrap 95% CI [-1.500000, 2.250000]" in text
    assert "| 8 | start8 .. end8 | 2.000000 | 0.000000 | 2.000000 |" in text


def test_main_fingerprint_failure_after_write_leaves_report(monkeypatch, tmp_path):
    _setup_main(
        monkeypatch, tmp_path, _default_payload(), _POSITIVE_CI,
        fingerprints=["d1", "c1", "d2", "c1"],
    )
    with pytest.raises(RuntimeError, match="data/ changed"):
        mod.main()
    assert mod.OUT_REPORT.exists()
    assert mod.OUT_REPORT.read_text().startswith("# Cycle 932")