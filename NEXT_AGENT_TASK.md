# NEXT_AGENT_TASK.md

## Status

- Cross-sectional momentum baseline COMPLETE: `research/csmomentum_baseline_001.py` and report `research/experiments/csmomentum_baseline_001.md` produced.
- Go/no-go evaluation EXECUTED: `research/go_no_go_evaluation.py` returned decision **NO-GO**, failed gates `rolling_63d_sharpe` and `psr`, side-effect-free and deterministic (verified).
- Decision RECORDED: `research/experiments/csmomentum_baseline_001.md` now has a "Go/No-Go Decision" section — REJECTED/Failed (net OOS Sharpe 0.2754 < 0.9; pooled OOS trades 78 <= 100), matching the committed `csmomentum_001` Rejected/Failed verdict in `candidate_shortlist_934.md`.
- `candidate_shortlist_934.md`: NO CHANGE required — `csmomentum_001` is already listed Rejected/Failed; the baseline only confirms that verdict (acceptance criterion 3 "if applicable" is satisfied as-is).
- Verification (this session): focused pytest `tests/test_go_no_go_evaluation.py` + `tests/test_csmomentum_baseline_001.py` = **39 passed** (green). `git status --short` clean; `data/` and `config/` untouched; Go/No-Go Decision section present at line 128. `ruff check` introduced no new lint errors (3 pre-existing errors in untouched `research/go_no_go_evaluation.py`, out of scope for this bounded verification task).
- Shortlist EXHAUSTED: all four pre-registered shortlist candidates carry committed Rejected/Failed records — `reversal_001` (Cycle 935 erratum), `pairs_001` (Cycle 936, conditions i/iii/iv fired), `liquidity_001` (conditions i/iv fired), `leadlag_001` (conditions i/ii fired). No unblocked, structurally-distinct candidate remains in the current shortlist.

## Objective — Close the current shortlist cycle and define the next candidate search

Confirm the repository is in a clean, verifiable state after the csmomentum rejection, verify that the committed shortlist is exhausted (all candidates closed), and prepare the bounded next step: a market-opportunity refresh that re-runs the committed shortlist measurement to confirm exhaustion and documents that no unblocked structurally-distinct candidate remains, ahead of a future cycle that would source a new mechanism family outside `CLOSED_FAMILIES`.

## Acceptance Criteria

1. Focused pytest passes: `tests/test_go_no_go_evaluation.py` and `tests/test_csmomentum_baseline_001.py` green.
2. `python research/candidate_shortlist_934.py` runs successfully and confirms all four shortlist candidates (reversal_001, pairs_001, liquidity_001, leadlag_001) carry committed Rejected/Failed/Blocked records with no unblocked candidate.
3. `python -m pytest -q tests/test_candidate_shortlist_934.py` green.
4. `ruff check` clean on touched Python files (no new lint errors introduced).
5. `git status --short` clean; `data/` and `config/` untouched.
6. `candidate_shortlist_934.md` documents shortlist exhaustion (all candidates closed, no unblocked structurally-distinct candidate remains).

## Validation Commands

```bash
python -m pytest -q tests/test_go_no_go_evaluation.py tests/test_csmomentum_baseline_001.py
python research/candidate_shortlist_934.py
python -m pytest -q tests/test_candidate_shortlist_934.py
python -m ruff check research/csmomentum_baseline_001.py research/go_no_go_evaluation.py research/candidate_shortlist_934.py src scripts
git status --short
grep -n "Go/No-Go Decision" research/experiments/csmomentum_baseline_001.md
grep -nE "Rejected/Failed|Blocked" research/experiments/reversal_001_evaluation.md research/experiments/pairs_001_evaluation.md research/experiments/liquidity_001_evaluation.md research/experiments/leadlag_001_evaluation.md
```

## Scope Boundaries

- No new alpha analysis, no backtest, no parameter search.
- No live trading, no credential access, no workflow or config changes.
- No data/raw or config writes.
- Do not commit (controller checkpoints).
- Do not re-open closed shortlist lines or implement a new candidate in this task; a new mechanism family belongs to a future market-opportunity-search cycle.
