# Corrective handoff (2026-12-26)

## What changed
- Added `research/rates_duration_001_evaluation.py`: read-only evaluation of the frozen
  `rates_duration_001` pre-registration (commit 6312303) on the committed cache.
  Writes `research/reports/rates_duration_001_evaluation.md` and
  `research/experiments/rates_duration_001_evaluation.md`.
- Added `tests/test_rates_duration_001_evaluation.py` (12 tests, all passing).

## Result
- Data gate: PASS (inception 2005-01-03, 5482 sessions, 24 folds).
- Verdict: **Rejected/Failed** (fired: wf_mean_oos_sharpe -0.204381 < 0.9;
  benchmark_relative_excess_ci [-0.000036, 0.000172] includes zero;
  fold_or_trade_gate: 32 pooled OOS trades <= 100).
- Gross capture per unit 0.002293 >= 0.0003 passes that gate.
- Expense sensitivity: also Rejected/Failed.
- DSR (1 declared trial): -0.204381 threshold 0.000000.
- No change to data/, config/, src/, pre-registration or promotion gates.

## Verification commands and outputs
- `ruff check research/rates_duration_001_evaluation.py tests/test_rates_duration_001_evaluation.py` -> All checks passed!
- `/tmp/kilo-venv/bin/python research/rates_duration_001_evaluation.py --no-report` -> OVERALL: PASS; 7/7 checks PASS; VERDICT: Rejected/Failed.
- `/tmp/kilo-venv/bin/python -m pytest -q tests/test_rates_duration_001_evaluation.py` -> 12 passed in 11.77s.
- `git status --porcelain data/ config/` -> empty (exit 0).
- Reproducibility: re-run yields identical metrics and identical report SHA256.

## Unresolved blockers
- The 2026-12-26T22:00:00Z gate remains unreachable in-session (T ~75k s, budget ~3.2k s).
  The post-gate cycle target remains 2026-12-28T22:00:00Z (epoch 1798495200).
- No manual commit (controller checkpoints).

## Next task
Advance to the next pre-registered candidate or the post-gate cycle per NEXT_AGENT_TASK.md.
The rates_duration_001 line is now closed (Rejected/Failed) and must not be re-run.
EOF