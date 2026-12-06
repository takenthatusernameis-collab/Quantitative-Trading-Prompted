# Corrective invocation 324 — handoff (2026-12-06T08:24Z)

## Situation inherited
Invocation 323 exited status 1; its log
(`/home/runner/work/_temp/kilo-session-23-recovery-323.log`) contains only the
upstream provider error (`Error: Sign up for free to continue ...`), i.e. an
authentication/quota failure, not a code or test failure. The worktree was
clean at HEAD (`0746281`). Gate clock at start: epoch 1796545173
(2026-12-06T08:19:33Z) vs mutating gate 1796680800 (2026-12-07T22:00:00Z) —
gate **not** released, so no mutating `extend` / idempotent re-extend step was
run (correct: pre-gate cheap path).

## What was different from prior invocations
Prior corrective invocations were either verification-only (no durable change,
loop re-invoked) or added reproducibility-guard tests to other report writers.
This invocation audited deterministic report-writers against `tests/` and found
a genuine, previously-undetected defect: `research/rebalance_schedule_audit.py`
→ `research/reports/rebalance_schedule_001.md` had **zero** test coverage AND
had silently gone stale on two axes.

## Defect confirmed (evidence)
1. **Provenance mismatch.** The committed report pinned:
   - `src/backtest/rebalance.py`: `445b7b1aaf2c0e427174f94d859a342d5cf12a5eeffcb1121516dc75717a3820`
   - `src/backtest/engine.py`:    `34bca554ae4dda5bf3fd92c95092b5f407b8692b6611c209e191362288af107a`
   but the committed files at HEAD are:
   - `src/backtest/rebalance.py`: `f5d8dfe222aeec4169874b42c98d2c06b7ee9d9e19927350ccb8f8d9c889b6e9`
   - `src/backtest/engine.py`:    `824f7f45d7ae352d91183f279f615de5717fa3492cac31969bf61dcbe46930d6`
   (`git show HEAD:` confirms the actual committed bytes; report + source were
   committed together in `10b72c3` without regenerating the report.)
2. **Data staleness.** Full-sample cells drifted as the raw cache grew:
   8501→8504 sessions, 2026-11-05→2026-11-10, full-sample Sharpe
   `0.5544866131202392`→`0.5602214749842194`, PSR `9.38e-09`→`1.01e-08`, and
   the raw-cache fingerprints.

## What changed (minimal, safe)
| File | Change |
|---|---|
| `research/reports/rebalance_schedule_001.md` | Regenerated from current committed state. Diff is purely data-driven (sample counts/dates, full-sample Sharpe/PSR, raw-cache fingerprints, corrected source SHA-256). PASS count 13/13 unchanged; verdict NO-GO unchanged; `incumbent_default_path_unchanged` reference-sample numbers (`0.5646255767978904` / `-0.6224126346564325` / `2.2219753177036448e-08`) unchanged. |
| `tests/test_rebalance_schedule_audit.py` | New guard: (a) byte-identical reproducibility from a fresh run; (b) provenance — pinned source SHA-256 must equal the committed files; (c) non-vacuity. |

No strategy, gate, threshold, cost model, universe, config, state, `data/` or
workflow file was modified. `data/raw` is byte-identical. No commit (controller
checkpoints).

## Verification (exact commands and observed results)
```
$ /tmp/kilo-venv/bin/python research/rebalance_schedule_audit.py   # x2
OVERALL: PASS   (both runs); report sha256 = 01355e12eace7c5fa7a540a09cee0ef4b627b5c6eae93a7fd0695b6134f0f1f7 (identical)

$ /tmp/kilo-venv/bin/python -m pytest -q tests/test_rebalance_schedule_audit.py
3 passed in 15.21s

$ /tmp/kilo-venv/bin/ruff check tests/test_rebalance_schedule_audit.py
All checks passed!

# Non-vacuity against the exact defect:
$ git show HEAD:research/reports/rebalance_schedule_001.md > research/reports/rebalance_schedule_001.md
$ /tmp/kilo-venv/bin/python -m pytest -q tests/test_rebalance_schedule_audit.py::test_report_source_hashes_match_committed_source
1 failed  -- "the report pins src/backtest/rebalance.py at 445b7b1a... but the committed file is f5d8dfe2..."
$ cp /tmp/rebalance_fixed.md research/reports/rebalance_schedule_001.md   # restore; sha 01355e12...

$ /tmp/kilo-venv/bin/python -m pytest -q tests/test_post_gate_orchestrator.py tests/test_pre_gate_check.py \
    tests/test_post_gate_handoff_consistency.py tests/test_drift_persistence.py \
    tests/test_drift_invariant_check.py tests/test_rebalance_schedule_audit.py
144 passed in 41.40s

$ /tmp/kilo-venv/bin/python -m pytest -q tests/test_rebalance_schedule.py
9 passed in 18.32s

$ /tmp/kilo-venv/bin/python research/drift_invariant_check.py
SUMMARY sessions=479 regime_transitions=7 high_turnover_sessions=7 threshold=0.5   (exit 0)

$ GATE_EPOCH=1796680800 STATE_SHA256=00a38aba... bash scripts/pre_gate_check.sh
PRE-GATE OK ... GATE_REACHABLE=0: T-135354s > budget 2985s (cutoff 2026-12-06T09:13:51Z); state sha256 matches 00a38aba...; data/raw clean. (exit 0)

$ git status --porcelain -- data/raw
(empty)
```

## Unresolved blockers / next distinct investigation
- **Mutating extend 479→480 is structurally blocked** until the gate at
  2026-12-07T22:00:00Z (epoch 1796680800). The controller-side fix (suppress
  worker invocation while `GATE_REACHABLE=0`) is outside worker scope.
- The per-session `paper_trading_validation_NNN.md` reports and
  `corrective_*`/monitoring handoffs are intentionally non-reproducible
  point-in-time records — not guard candidates.
- Remaining known data-integrity item (unchanged, out of scope for this gated
  cycle): 2026-11-02 drawdown reconstruction discrepancy
  (`risk_state_20261102.parquet` all-time max vs session running max), tracked
  in `NEXT_AGENT_TASK.md` scoped future tasks.