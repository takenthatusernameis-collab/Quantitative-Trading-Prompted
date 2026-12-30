# NEXT_AGENT_TASK.md — gate cycle 500→501 (2026-12-31T22:00:00Z, epoch 1798754400)

## Current Cycle Contract (from AGENTS.md)

### Objective
Execute the 500→501 paper-trading gate cycle at/after 2026-12-31T22:00:00Z (epoch `1798754400`) with baseline state sha `0670a8706597d7c6ff80e8c6b54af845b8690e0e6b84f31fb0a47aa1fd55fc01` (500 sessions, last_run 2026-12-30, nav 131258.20887264865). The prior 499→500 cycle (epoch 1798668000) completed successfully: Status: OK, Mode: full cycle (extend included), all verification steps passed, state advanced to 500 sessions / last_run 2026-12-30.

### Steps
1. **Bridge-check first**: verify whether `data/processed/paper_trading/provider_digest_20261231.json` and root `CORRECTIVE_HANDOFF_POSTGATE_20261231.md` already exist (from a prior run). If both exist with `Status: OK`, skip to step 3.
2. **If artifacts absent and now >= gate**: run at most one:
   ```
   GATE_EPOCH=1798754400 STATE_SHA256=0670a8706597d7c6ff80e8c6b54af845b8690e0e6b84f31fb0a47aa1fd55fc01 bash scripts/post_gate_orchestrator.sh --wait-until-gate
   ```
   (no `--force`; use `--wait-until-gate` only if this run's budget reaches the gate; otherwise run without it and re-document if still before the gate).
3. **After a clean cycle**: regenerate `research/experiments/candidate_shortlist_934.md` (run `research/candidate_shortlist_934.py`), re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, then retarget this file to the next gate 501→502 at 2027-01-01T22:00:00Z (epoch 1798840800) using the new post-500 state sha.
4. **If still before the gate**: run `pre_gate_check.sh` (read-only), re-document the blocker, and stop. No mutating extend/bridge, no manual commit. Do NOT rewrite this file for timestamp-only reasons (see Continuation Rule below).

### Acceptance Criteria
- `CORRECTIVE_HANDOFF_POSTGATE_20261231.md` exists with `Status: OK` and `Mode: full cycle (extend included)`.
- `data/processed/paper_trading/provider_digest_20261231.json` exists.
- State file advanced: `last_run_date` = 2026-12-31, `run_history` length = 501, state sha changed from baseline.
- Idempotency re-run (cmd4) shows `sessions extended: 0` and state sha unchanged.
- 7-module pytest (cmd5) passes; data-cost inventory (cmd7) passes; ruff (cmd8) clean.
- `git status --porcelain -- data/ config/` empty (no unintended data/config changes).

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

### Baseline (post-500 cycle)
- State sha: `0670a8706597d7c6ff80e8c6b54af845b8690e0e6b84f31fb0a47aa1fd55fc01`
- Sessions: 500, last_run: 2026-12-30, nav: 131258.20887264865
- Prior cycle handoff: `CORRECTIVE_HANDOFF_POSTGATE_20261230.md` (Status: OK, Mode: full cycle)
- Bridge artifacts for 2026-12-31: absent (gate not yet run)
