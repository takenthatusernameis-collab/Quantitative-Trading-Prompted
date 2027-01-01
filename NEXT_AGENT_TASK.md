# NEXT_AGENT_TASK.md — gate cycle 501→502 (2027-01-01T22:00:00Z, epoch 1798840800)

## Current Cycle Contract (from AGENTS.md)

### Objective
Execute the 501→502 paper-trading gate cycle at/after 2027-01-01T22:00:00Z (epoch `1798840800`) with baseline state sha `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90` (501 sessions, last_run 2026-12-31, nav 131258.20887264865). The prior 500→501 cycle (epoch 1798754400) completed successfully: Status: OK, Mode: full cycle (extend included), provider_digest_20261231.json written, state advanced to 501 sessions / last_run 2026-12-31 / sha f3c00933…, idempotency re-run showed "sessions extended: 0", handoff `CORRECTIVE_HANDOFF_POSTGATE_20261231.md` written (generated 2026-12-31T22:06:41Z).

### Steps
1. **Bridge-check first**: verify whether `data/processed/paper_trading/provider_digest_20270101.json` and root `CORRECTIVE_HANDOFF_POSTGATE_20270101.md` already exist (from a prior run). If both exist with `Status: OK`, skip to step 3.
2. **If artifacts absent and now >= gate**: run at most one:
   ```
   GATE_EPOCH=1798840800 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 bash scripts/post_gate_orchestrator.sh --wait-until-gate
   ```
   (no `--force`; use `--wait-until-gate` only if this run's budget reaches the gate; otherwise run without it and re-document if still before the gate).
3. **After a clean cycle**: if the gate appended session 502, regenerate `research/experiments/candidate_shortlist_934.md` (run `research/candidate_shortlist_934.py`), re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, then retarget this file to 502→503 at 2027-01-05T22:00:00Z (epoch 1799186400) using the new post-502 state sha. If the gate is a legitimate holiday hold (the expected 2027-01-01 outcome), do NOT regenerate the shortlist (state unchanged at 501) and instead verify the hold handoff and retarget this file to 501→502 at 2027-01-04T22:00:00Z (epoch 1799100000), then to 502→503 at 2027-01-05T22:00:00Z after that advance.
4. **If still before the gate**: run `pre_gate_check.sh` (read-only), re-document the blocker, and stop. No mutating extend/bridge, no manual commit. Do NOT rewrite this file for timestamp-only reasons (see Continuation Rule below).

### Acceptance Criteria
- `CORRECTIVE_HANDOFF_POSTGATE_20270101.md` exists with `Status: OK` and `Mode: full cycle (extend included)`.
- `data/processed/paper_trading/provider_digest_20270101.json` exists.
- State file advanced: `last_run_date` = 2027-01-01, `run_history` length = 502, state sha changed from baseline `f3c00933…`.
- Idempotency re-run (cmd4) shows `sessions extended: 0` and state sha unchanged.
- 7-module pytest (cmd5) passes; data-cost inventory (cmd7) passes; ruff (cmd8) clean.
- `git status --porcelain -- data/ config/` empty (no unintended data/config changes).

### Holiday-hold exception (2027-01-01 gate)
- 2027-01-01 is an NYSE holiday (New Year's Day). The 501→502 gate at 2027-01-01T22:00:00Z is therefore expected to produce a legitimate no-op: `extend_paper_trading_state.py` must report `no_op_reason: holiday_hold` with 0 sessions / 0 writes and an unchanged state sha, and the orchestrator must record `Mode: full cycle (holiday hold; no new session; state at last completed session)` with `Status: OK` (pinned by `tests/test_post_gate_orchestrator.py::test_holiday_hold_noop_records_ok_handoff` and the two `test_holiday_hold_*` extend tests).
- Under this exception, the original criteria for run_history 502 / last_run 2027-01-01 / a new provider_digest_20270101.json are correctly NOT met on 2027-01-01. The 502 advancement is deferred to the next trading-day gate 2027-01-04T22:00:00Z (epoch 1799100000). Do not force, backfill, or fabricate a 2027-01-01 session.
- 2027-01-02T22:00:00Z (epoch 1798927200) is a Saturday and is not a valid state-advancement gate.

### Scope Boundaries
- Research/backtesting only. Never place live trades.
- No threshold/gate/cost/universe/workflow changes.
- Do not edit workflow scheduling or agent counts.
- One cycle per gate; do not re-run a completed cycle.
- If the gate is unreachable in-session (cutoff before gate), verify and stop; do not force.

### Continuation Rule (all pre-gate sessions)
- If the gate is not released AND state sha, gate epoch, and source/test/data/config tree are unchanged from the committed baseline, do NOT rewrite this file and do NOT create bridge artifacts. Re-run `scripts/pre_gate_check.sh` (read-only) or rely on the latest recorded verdict, then stop.
- Update this file only when one of these changes: the state sha, the gate epoch, a source/test/data/config edit, or a completed cycle. Timestamp-only edits produce commits with no project progress and are prohibited.
- Pre-gate bridge artifacts (`provider_digest_YYYYMMDD.json` / `CORRECTIVE_HANDOFF_POSTGATE_YYYYMMDD.md` for the current gate date) must remain absent until the gate is released. Do not create them with `--read-only` or `--force`; if a pre-gate verification record is required, use a distinct `PREGATE_VERIFICATION_*` name.

### Baseline (post-501 cycle)
- State sha: `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`
- Sessions: 501, last_run: 2026-12-31, nav: 131258.20887264865
- Prior cycle handoff: `CORRECTIVE_HANDOFF_POSTGATE_20261231.md` (Status: OK, Mode: full cycle (extend included), generated 2026-12-31T22:06:41Z)
- Bridge artifacts for 2027-01-01: absent (gate not yet run)
