# NEXT_AGENT_TASK.md

## Status

- Cross-sectional momentum baseline COMPLETE: `research/csmomentum_baseline_001.py` and report `research/experiments/csmomentum_baseline_001.md` produced.
- Go/no-go evaluation EXECUTED: `research/go_no_go_evaluation.py` returned decision **NO-GO**, failed gates `rolling_63d_sharpe` and `psr`, side-effect-free and deterministic (verified).
- Decision RECORDED: `research/experiments/csmomentum_baseline_001.md` now has a "Go/No-Go Decision" section — REJECTED/Failed (net OOS Sharpe 0.2754 < 0.9; pooled OOS trades 78 <= 100), matching the committed `csmomentum_001` Rejected/Failed verdict in `candidate_shortlist_934.md`.
- `candidate_shortlist_934.md`: NO CHANGE required — `csmomentum_001` is already listed Rejected/Failed; the baseline only confirms that verdict (acceptance criterion 3 "if applicable" is satisfied as-is).
- Tests PASS: `tests/test_go_no_go_evaluation.py` 25 passed + `tests/test_csmomentum_baseline_001.py` 14 passed = 39 passed.

## Objective — Verify green state after recording the rejection

Confirm the repository is in a clean, verifiable state after recording the csmomentum rejection, before the next research cycle proceeds to the next shortlist candidate (`reversal_001` is already pre-registered and evaluated Rejected/Failed with erratum; subsequent shortlist candidates are `pairs_001`, `liquidity_001`, `leadlag_001`).

## Acceptance Criteria

1. Focused pytest passes: `tests/test_go_no_go_evaluation.py` and `tests/test_csmomentum_baseline_001.py` green.
2. `ruff check` clean on changed/touched Python files (no new lint errors introduced).
3. `git status --short` shows only the intended change to `research/experiments/csmomentum_baseline_001.md`; `data/` and `config/` untouched.
4. Rejection decision section present and legible in `research/experiments/csmomentum_baseline_001.md`.

## Validation Commands

```bash
python -m pytest -q tests/test_go_no_go_evaluation.py tests/test_csmomentum_baseline_001.py
python -m ruff check research/csmomentum_baseline_001.py research/go_no_go_evaluation.py src scripts
git status --short
grep -n "Go/No-Go Decision" research/experiments/csmomentum_baseline_001.md
```

## Scope Boundaries

- No new alpha analysis, no backtest, no parameter search.
- No live trading, no credential access, no workflow or config changes.
- No data/raw or config writes.
- Do not commit (controller checkpoints).
