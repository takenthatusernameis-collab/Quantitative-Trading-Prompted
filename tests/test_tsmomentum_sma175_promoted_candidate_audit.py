"""Tests for the SMA-175 promoted candidate (Cycle 917, hardened Cycle 918).

Cycle 917 promoted the SMA-175 variant of ``tsmomentum_spytrend_001`` as a
*separate tracked candidate* (``tsmomentum_sma175_promoted_001``) while leaving
the incumbent baseline (SPY SMA window 200 in ``research/run_cycle6.py``)
unchanged. The original audit test asserted only that the two doc files exist,
so a later edit that (a) dropped the "NOT the incumbent baseline" disclaimer,
(b) flipped the incumbent to SMA-175, or (c) silently upgraded the candidate to
"promotable" would have left the suite green. These tests pin the safety
invariants that make the Cycle-915 "NOT PROMOTED" decision durable.

The critical property is the *separation* between "tracked candidate" and
"incumbent baseline": promoting SMA-175 into ``run_cycle6.py`` would break the
committed-artifact / anchor-reproduction guarantees of the incumbent-phase-
stability audits (see ``research/reports/tsmomentum_sma175_decision_001.md``),
so the incumbent must stay at SMA-200 and the candidate must remain non-
promotable until a future cycle regenerates those anchors.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXP = REPO / "research" / "experiments" / "tsmomentum_sma175_promoted_candidate_001.md"
REPORT = REPO / "research" / "reports" / "tsmomentum_sma175_promoted_candidate_001.md"
DECISION = REPO / "research" / "reports" / "tsmomentum_sma175_decision_001.md"
PROMOTION_EVAL = (
    REPO / "research" / "experiments" / "tsmomentum_sma175_promotion_gate_eval_001.md"
)
RUN_CYCLE6 = REPO / "research" / "run_cycle6.py"


def test_promoted_candidate_files_exist():
    assert EXP.exists()
    assert REPORT.exists()


def test_candidate_is_not_the_incumbent_baseline():
    """The promoted candidate must be documented as a separate track.

    Dropping this disclaimer would let a reader mistake the candidate for the
    production baseline, which the Cycle-915 decision explicitly forbids.
    """
    report = REPORT.read_text()
    assert "NOT the incumbent baseline" in report
    assert "Incumbent (SMA-200) baseline in run_cycle6.py unchanged" in report

    experiment = EXP.read_text()
    assert "NOT incumbent baseline" in experiment
    assert "Incumbent baseline unchanged" in experiment


def test_incumbent_baseline_stays_sma_200():
    """``run_cycle6.py`` must keep SPY_SMA_WINDOW = 200 (the incumbent).

    The SMA-175 variant lives only in the separate candidate track. If this
    ever flips to 175 the incumbent baseline has been promoted without the
    committed-artifact regeneration plan the decision record requires, and the
    anchor-reproduction guarantees break.
    """
    source = RUN_CYCLE6.read_text()
    match = re.search(r"^SPY_SMA_WINDOW\s*=\s*(\d+)", source, re.MULTILINE)
    assert match is not None, "SPY_SMA_WINDOW assignment not found in run_cycle6.py"
    assert int(match.group(1)) == 200


def test_candidate_is_not_promotable():
    """The candidate must remain non-promotable until a future cycle.

    Cycle 920's promotion-gate eval found the SMA-175 candidate fails the
    ``rolling_63d_sharpe`` and ``psr`` gates (candidate_promotable = False,
    Decision = NO-GO). The decision record and the eval experiment must both
    keep saying so; a silent upgrade to "promotable" would contradict the gate
    evaluation.
    """
    decision = DECISION.read_text()
    assert "NOT PROMOTED" in decision

    experiment = PROMOTION_EVAL.read_text()
    assert "candidate_promotable (every promotion gate passes): False" in experiment
    assert "Decision: NO-GO" in experiment
    assert "rolling_63d_sharpe" in experiment
    assert "psr" in experiment


def test_promoted_candidate_records_phase_stability():
    """The candidate's phase-stability evidence must remain recorded.

    Phase A (odd folds) and Phase B (even folds) both pass gate-1, which is the
    property that distinguishes SMA-175 from the phase-unstable SMA-200
    incumbent. Pinning the headline numbers guards against a doc regression
    that would erase the justification for tracking the candidate at all.
    """
    report = REPORT.read_text()
    assert "1.539964" in report  # WF mean OOS Sharpe
    assert "1.539145" in report  # phase A mean
    assert "1.540784" in report  # phase B mean
    assert "NOT the incumbent baseline" in report


def test_candidate_definition_is_pinned():
    """Parent, variant, cost model, and PIT design must not drift silently."""
    report = REPORT.read_text()
    assert "Parent: tsmomentum_spytrend_001" in report
    assert "Variant: SPY SMA window = 175 (baseline SMA = 200)" in report
    assert "Cost model: repository default (get_cost_params)" in report
    assert "Point-in-time: published WF splits, purge 21d / embargo 21d" in report
    assert "Costs applied via repository cost params (fees + slippage)" in report
    assert "no lookahead" in report


def test_candidate_experiment_identity_is_pinned():
    experiment = EXP.read_text()
    assert "Candidate ID: tsmomentum_sma175_promoted_001" in experiment
    assert "Status: promoted candidate (NOT incumbent baseline)" in experiment
    assert "WF mean OOS Sharpe (SMA-175): 1.539964 across 48 folds" in experiment
    assert "Phase-stable gate-1: YES (phase A 1.539145, phase B 1.540784)" in experiment
    assert "Thin-trade robust: YES" in experiment
    assert "Read-only: data/config/committed artifacts unchanged" in experiment
    assert (
        "research/reports/tsmomentum_sma175_promoted_candidate_001.md" in experiment
    )


def test_phase_means_average_to_published_mean():
    """(phase A + phase B) / 2 must reproduce the published WF mean."""
    report = REPORT.read_text()
    phase_a = float(re.search(r"Phase A \(odd folds\) mean: ([\d.]+)", report).group(1))
    phase_b = float(re.search(r"Phase B \(even folds\) mean: ([\d.]+)", report).group(1))
    published = float(re.search(r"WF mean OOS Sharpe: ([\d.]+)", report).group(1))
    assert (phase_a + phase_b) / 2 == published or abs(
        (phase_a + phase_b) / 2 - published
    ) < 1e-6


def test_phase_fold_and_trade_counts_are_pinned():
    report = REPORT.read_text()
    assert "Folds: 48" in report
    assert "Phase A (odd folds) mean: 1.539145 (24 folds, 2922 pooled trades)" in report
    assert "Phase B (even folds) mean: 1.540784 (24 folds, 3024 pooled trades)" in report
    assert "Gate-1 unchanged between phases: YES" in report
    assert "Phase means average to published mean: YES" in report


def test_thin_trade_fold_is_pinned():
    report = REPORT.read_text()
    assert "Thin-trade folds (<=10 trades): [12]" in report
    assert "excluding them mean 1.566792, gate-1 PASS" in report
    assert "Thin-trade exclusion does not change gate-1: YES" in report


def test_migration_path_is_future_only():
    """Promotion into run_cycle6 is a future plan, not a completed step."""
    report = REPORT.read_text()
    assert "## Migration path to incumbent (future)" in report
    assert "Update SPY_SMA_WINDOW in research/run_cycle6.py from 200 to 175" in report
    assert "Regenerate committed artifacts dependent on baseline" in report
    assert "Update anchor tests (test_incumbent_phase_stability_audit.py)" in report
    assert "Tracked as separate candidate for independent evaluation" in report


def test_decision_915_rationale_is_pinned():
    decision = DECISION.read_text()
    assert "Change proposed: SPY SMA window 200 -> 175" in decision
    assert "WF SMA-200 mean Sharpe 0.9473 (48 folds)" in decision
    assert "WF SMA-175 mean Sharpe 1.5400 (48 folds)" in decision
    assert "plateau passes 6/6 (robust)" in decision
    assert "would change the committed candidate definition" in decision
    assert "baseline remains SPY_SMA_WINDOW=200" in decision


def test_decision_next_task_is_separate_track():
    decision = DECISION.read_text()
    assert "## Next task (concrete, bounded)" in decision
    assert "separate experiment track" in decision
    assert "without modifying `run_cycle6.py`" in decision
    assert "phase-stable" in decision


def test_promotion_gate_eval_numbers_are_pinned():
    experiment = PROMOTION_EVAL.read_text()
    for line in (
        "Decision: NO-GO",
        "full_period_sharpe: 1.607739",
        "rolling_63d_sharpe: -0.594564",
        "max_drawdown: -0.094633",
        "rolling_63d_max_dd: -0.046634",
        "psr_normal: 0.902880",
        "psr_target: 1.4178",
        "psr_zone: grey_zone",
        "failed_gates: rolling_63d_sharpe, psr",
        "structural_pass: True",
        "OVERALL: PASS (verdict on the tool's own internal checks)",
    ):
        assert line in experiment, line
    assert "config/promotion_gates.yaml" in experiment


def test_incumbent_run_cycle6_frozen_design_is_pinned():
    """The abusive edit would be flipping the incumbent design, not just SMA."""
    source = RUN_CYCLE6.read_text()

    def _int_assignment(name):
        m = re.search(rf"^{name}\s*=\s*(\d+)", source, re.MULTILINE)
        assert m is not None, name
        return int(m.group(1))

    assert _int_assignment("SPY_SMA_WINDOW") == 200
    assert "LOOKBACK, SKIP, TOP_FRACTION = 226, 21, 0.5" in source
    assert "SMA_WINDOWS = [150, 175, 200, 226, 250, 277]" in source
    assert "WF_PURGE_DAYS = 21" in source
    assert "WF_EMBARGO_DAYS = 21" in source
    # 175 may appear only as a plateau candidate, never as the baseline value.
    assert source.count("SPY_SMA_WINDOW = 200") == 1
    assert "SPY_SMA_WINDOW = 175" not in source