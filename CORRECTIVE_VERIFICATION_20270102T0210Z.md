# Corrective Verification Record — 501→502 pre-gate readiness fix (2027-01-02T02:10Z)

- **Generated:** 2027-01-02T02:10:00Z UTC
- **Status:** PASS — focused verification genuinely re-ran and succeeded; the 501→502 gate itself is temporally unreachable in-session and was NOT run or forced
- **Mode:** corrective fix after the prior invocation produced no durable source change; full read-only rehearsal of the gate's verification path
- **Code fix commit:** `e533540` ("Fix build_readiness holiday-aware candidate availability")
- **Working tree:** clean at code commit `e533540`; this record is committed separately, leaving the tree clean; no state/data/config/workflow/gate/cost/threshold/universe change
- **State:** sha `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`; 501 sessions; `last_run_date=2026-12-31`; nav `131258.20887264865` (unchanged)

## What changed (durable)

`research/extend_paper_trading_state.py` and `tests/test_extend_paper_trading_state.py`.

**Defect:** `build_readiness` derived its reported next session and `candidate_available` from `next_trading_session`, which is documented as a weekend-only conservative upper bound and does not model NYSE holidays. Across a holiday the upper bound can be a *past complete non-session* (e.g. `2027-01-01` after `2026-12-31`), so the diagnostic could report the holiday as `next_expected_session` and report a candidate as available before the real next session (`2027-01-04`) had occurred. The extension path was already safe because it filters candidates through `_is_non_trading_day`, but the readiness diagnostic was misleading.

**Fix (additive, no behavior change to the extension):**
- Added `next_actual_trading_session(d, tz)`, which skips weekends and NYSE holidays using the same `_is_non_trading_day` calendar as the extension.
- `build_readiness` now reports the actual NYSE session as `next_expected_session` and `candidate_available` is driven by that actual session.
- The weekend-only upper bound is preserved separately as `next_upper_bound_session` / `next_upper_bound_session_weekday`, and `holidays_note` distinguishes the two fields.
- The extension logic, gate, costs, universe, thresholds, state writer, and the 2027-01-01 `holiday_hold` no-write behavior are untouched.

**Tests:** renamed the holiday test to assert the actual session plus the separate upper bound, and added `test_build_readiness_candidate_availability_uses_actual_session_across_holiday`, which pins the false-positive case (Saturday 2027-01-02: upper bound `2027-01-01` is a past complete holiday, actual `2027-01-04` is future → `candidate_available=False`) and the post-close case (`2027-01-04T22:05Z` → `candidate_available=True`).

## Verification commands and observed results

1. Focused holiday/readiness file:
   `/tmp/kilo-venv/bin/python -m pytest -q -p no:cacheprovider tests/test_extend_paper_trading_state.py`
   → `45 passed in 0.61s`, EXIT=0.
2. The two updated/new tests by name:
   `... pytest -q tests/test_extend_paper_trading_state.py::TestBuildReadiness::test_holiday_reports_actual_session_and_upper_bound tests/test_extend_paper_trading_state.py::TestBuildReadiness::test_build_readiness_candidate_availability_uses_actual_session_across_holiday`
   → `2 passed in 0.44s`, EXIT=0.
3. Lint:
   `/tmp/kilo-venv/bin/ruff check research/extend_paper_trading_state.py tests/test_extend_paper_trading_state.py`
   → `All checks passed!`, EXIT=0.
4. Full read-only rehearsal of the 502 gate verification path (extend withheld by construction):
   ```
   GATE_EPOCH=1799100000 \
   STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 \
   HANDOFF=/tmp/PREGATE_VERIFICATION_20270104_pre_gate.md \
   POST_GATE_LOCK_FILE=/tmp/post_gate_502.lock \
   PYTHON=/tmp/kilo-venv/bin/python RUFF=/tmp/kilo-venv/bin/ruff \
   bash scripts/post_gate_orchestrator.sh --force --read-only
   ```
   → `ORCH_EXIT=0`, `0` `STEP FAILED` lines, log `/tmp/readonly_rehearsal_502_final.log` ending `cycle complete` at 2027-01-02T02:07:47Z:
   - cmd5 7-module pytest: `194 passed in 60.99s`
   - cmd7c inventory pytest: `44 passed in 63.07s`
   - cmd8 ruff: `All checks passed!`
   - cmd8b drift invariant: `SUMMARY sessions=501 regime_transitions=11 ...`
   - cmd8c coverage audit: `OVERALL: PASS` (501 sessions, 466 covered, 35 attested)
   - cmd8d artifact reconciliation: `OVERALL: PASS` (501 attested/unattested 0)
   - Handoff header: `Status: OK`, `Mode: pre-gate verification (extend withheld — gate not released)`, `Gate state: NOT released`, state sha unchanged at 501/2026-12-31.

   Transparency: `--force` was used only to bypass the pre-gate exit-3 so the read-only verification steps would execute; the script still set `EXTEND_DISABLED=1` (pre-gate) and skipped cmds 2/4/4b/4c/4d. `HANDOFF` was pointed at `/tmp` so no pre-gate bridge artifact was created in the repository. The handoff footer's default "written into the repository" line is the script's wording for its default `HANDOFF` path; here the handoff was intentionally `/tmp`. No state, data, or config file was written by the rehearsal.

5. Integrity checks after the fix/commit:
   - `sha256sum data/processed/paper_trading_state.yaml` → `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90` (unchanged).
   - `data/processed/paper_trading/provider_digest_20270104.json` and `CORRECTIVE_HANDOFF_POSTGATE_20270104.md` → both absent (correct pre-gate state; not created).
   - `git status --porcelain` → empty after committing the fix and this record.

## Unresolved blocker (temporal, not a verification failure)

The 501→502 gate is `2027-01-04T22:00:00Z` (epoch `1799100000`), while this session's controller cutoff is ~`2027-01-02T06:48:47Z`. The gate is ~2 days out and cannot be reached or waited within the remaining budget. Per `NEXT_AGENT_TASK.md` step 4 and the Continuation Rule, the correct action is to verify and stop without forcing a mutating extend/bridge. The deferred full-suite order-dependent observation (`test_incumbent_numbers_match_the_committed_report`) was not reproduced in the prior clean full suite and is unaffected by this additive diagnostic change; the full suite was not re-run after this localized change to keep verification narrow (the dedicated file and the 7-module suite cover the change, and the pre-change full suite was green at 3625 passed).

## Next distinct investigation (bounded, non-recursive)

At/after `2027-01-04T22:00:00Z` (epoch `1799100000`), run the real post-gate cycle once with the pinned base sha and no `--force`:
```
GATE_EPOCH=1799100000 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 \
  bash scripts/post_gate_orchestrator.sh
```
Verify `run_history` length 502 / `last_run_date=2027-01-04` / state sha change, idempotency (`sessions extended: 0`, sha unchanged), cmd5–cmd8 and the 8b–8d audits, regenerate `research/experiments/candidate_shortlist_934.md`, then retarget to 502→503 at `2027-01-05T22:00:00Z` (epoch `1799186400`) with the post-502 sha. If the Jan 4 gate is unexpectedly a hold, do not force; verify the hold handoff and retarget to the next trading-day gate.