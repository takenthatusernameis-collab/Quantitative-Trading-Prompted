# NEXT_AGENT_TASK.md — gate cycle 501→502 (2027-01-04T22:00:00Z, epoch 1799100000)

## Current Cycle Contract (from AGENTS.md)

### Objective
Execute the 501→502 paper-trading gate cycle at/after 2027-01-04T22:00:00Z (epoch `1799100000`) with baseline state sha `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90` (501 sessions, last_run 2026-12-31, nav 131258.20887264865). The 2027-01-01 gate was a legitimate holiday hold: 2027-01-01 is an NYSE holiday, so the extend returned `no_op_reason: holiday_hold`, state stayed at 501/2026-12-31, and `CORRECTIVE_HANDOFF_POSTGATE_20270101.md` was written with Status: OK, Mode: full cycle (holiday hold; no new session; state at last completed session). The next completed US trading session after 2026-12-31 is 2027-01-04, so the 502 extension lands at this gate. Do not re-run the 2027-01-01 gate.

### Steps
1. **Bridge-check first**: verify whether `data/processed/paper_trading/provider_digest_20270104.json` and root `CORRECTIVE_HANDOFF_POSTGATE_20270104.md` already exist (from a prior run). If both exist with `Status: OK`, skip to step 3.
2. **If artifacts absent and now >= gate**: run at most one:
   ```
   GATE_EPOCH=1799100000 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 bash scripts/post_gate_orchestrator.sh --wait-until-gate
   ```
   (no `--force`; use `--wait-until-gate` only if this run's budget reaches the gate; otherwise run without it and re-document if still before the gate).
3. **After a clean cycle**: regenerate `research/experiments/candidate_shortlist_934.md` (run `research/candidate_shortlist_934.py`), re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, then retarget this file to the next gate 502→503 at 2027-01-05T22:00:00Z (epoch 1799186400) using the new post-502 state sha.
4. **If still before the gate**: run `pre_gate_check.sh` (read-only), re-document the blocker, and stop. No mutating extend/bridge, no manual commit. Do NOT rewrite this file for timestamp-only reasons (see Continuation Rule below).

### Acceptance Criteria
- `CORRECTIVE_HANDOFF_POSTGATE_20270104.md` exists with `Status: OK` and `Mode: full cycle (extend included)`.
- `data/processed/paper_trading/provider_digest_20270104.json` exists.
- State file advanced: `last_run_date` = 2027-01-04, `run_history` length = 502, state sha changed from baseline `f3c00933…`.
- Idempotency re-run (cmd4) shows `sessions extended: 0` and state sha unchanged.
- 7-module pytest (cmd5) passes; data-cost inventory (cmd7) passes; ruff (cmd8) clean.
- `git status --porcelain -- data/ config/` empty (no unintended data/config changes).

### Scope Boundaries
- Research/backtesting only. Never place live trades.
- No threshold/gate/cost/universe/workflow changes.
- Do not edit workflow scheduling or agent counts.
- One cycle per gate; do not re-run a completed cycle (including the 2027-01-01 holiday hold).
- If the gate is unreachable in-session (cutoff before gate), verify and stop; do not force.

### Continuation Rule (all pre-gate sessions)
- If the gate is not released AND state sha, gate epoch, and source/test/data/config tree are unchanged from the committed baseline, do NOT rewrite this file and do NOT create bridge artifacts. Re-run `scripts/pre_gate_check.sh` (read-only) or rely on the latest recorded verdict, then stop.
- Update this file only when one of these changes: the state sha, the gate epoch, a source/test/data/config edit, or a completed cycle. Timestamp-only edits produce commits with no project progress and are prohibited.
- Pre-gate bridge artifacts (`provider_digest_YYYYMMDD.json` / `CORRECTIVE_HANDOFF_POSTGATE_YYYYMMDD.md` for the current gate date) must remain absent until the gate is released. Do not create them with `--read-only` or `--force`; if a pre-gate verification record is required, use a distinct `PREGATE_VERIFICATION_*` name.

### Baseline (post-501 / holiday-hold cycle)
- State sha: `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`
- Sessions: 501, last_run: 2026-12-31, nav: 131258.20887264865
- Prior cycle handoff: `CORRECTIVE_HANDOFF_POSTGATE_20270101.md` (Status: OK, Mode: full cycle (holiday hold; no new session; state at last completed session), generated 2027-01-01T22:11:30Z)
- Bridge artifacts for 2027-01-04: absent (gate not yet run)

### Notes
- 2027-01-01 is an NYSE holiday; the Jan 1 gate held correctly. Do not attempt to re-run it.
- Deferred, non-blocking observations from the supervisor (out of scope for this cycle; do not let them block the gate run): `next_trading_session` in `research/extend_paper_trading_state.py` models weekends but not NYSE holidays, so `build_readiness` can report a holiday as `next_expected_session` even though the candidate scan filters holidays out; and a full-suite order-dependent failure in `tests/test_rebalance_schedule.py::test_incumbent_numbers_match_the_committed_report` should be localized with a minimal isolation check. Neither affects the extend path.
(End of file - total 74 lines)
