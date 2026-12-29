# NEXT_AGENT_TASK.md — gate cycle 498→499 (2026-12-29T22:00:00Z, epoch 1798581600)

## Context
- Cycle 497→498 complete and verified (merged into main): state=498 sessions, last_run_date=2026-12-28,
  state sha `9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba`,
  `data/processed/paper_trading/provider_digest_20261228.json` present (session=2026-12-28, previous_session=2026-12-24, schema_version=1, 7 assets),
  drift PASS (regime_transitions=10, high_turnover=10, threshold=0.5),
  root `CORRECTIVE_HANDOFF_POSTGATE_20261228.md` Status: OK / Mode: full cycle (extend included) / Gate state: released.
- Full 3597-test suite: COMPLETE and green on the current tree — `/tmp/full_pytest_20261229.log`: 3591 passed, 6 skipped, 4207.18s, FULL_PYTEST_EXIT=0 (17:12Z; later commits 825a843/b39c6db/e54bb9e are docs-only, test count unchanged at 3597). The `/tmp/fullsuite_20261229T1755Z.log` that stalled at 12% was a background run killed when the prior session ended, not a failure. Fresh focused 9-module gate suite (7 modules + data-cost inventory 001/002): 238 passed in 179.40s, EXIT=0; ruff clean EXIT=0; drift PASS sessions=498 regime_transitions=10 high_turnover_sessions=10 threshold=0.5 EXIT=0; coverage OVERALL PASS (498/466/32/32) EXIT=0; reconciliation OVERALL PASS (498/0/0) EXIT=0.
- **This session (2026-12-29T18:32:36Z, epoch ~1798569156):** deterministic pre_gate_check.sh → PRE-GATE OK, GATE_REACHABLE=0; state sha `9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba` matches (498 sessions, last_run 2026-12-28); `git status --porcelain` empty; `git status --porcelain -- data/ config/` empty; `/tmp/kilo-venv` present (python + ruff); `.kilo-runtime/current-supervisor-recommendation.json` absent (no pending recommendation); `provider_digest_20261229.json` and root `CORRECTIVE_HANDOFF_POSTGATE_20261229.md` both absent (gate not yet reached). Gate epoch 1798581600 = 2026-12-29T22:00:00Z is FUTURE (~T-12444s / ~3.45h to gate; controller heartbeat cutoff ~19:06Z precedes the gate). The mutating gate cycle CANNOT run this session; do not force it or repeat read-only pre_gate verification.
- Worker disposition `.kilo-runtime/worker-disposition.json` set to `disposition: blocked` with the same evidence; no pending supervisor recommendation.

## Objective
Execute cycle 498→499 at/after 2026-12-29T22:00:00Z once the gate releases; otherwise re-document the clock blocker precisely and hand off.

## Acceptance criteria
1. Mutating cycle NOT run before gate release (pre_gate_check.sh / post_gate_orchestrator.sh before gate must not extend).
2. At/after gate: bridge check first — `ls data/processed/paper_trading/provider_digest_20261229.json CORRECTIVE_HANDOFF_POSTGATE_20261229.md 2>&1`. If present with `Status: OK` / `Mode: full cycle (extend included)` / `Gate state: released`, verify idempotently, do NOT re-run.
3. If absent and now >= gate: run at most one `bash scripts/post_gate_orchestrator.sh` with `GATE_EPOCH=1798581600 STATE_SHA256=9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba` (no `--force`; `--wait-until-gate` only if this run's budget reaches the gate). If `/tmp/kilo-venv/bin/python` or `/tmp/kilo-venv/bin/ruff` is missing, recreate: `python3 -m venv /tmp/kilo-venv && /tmp/kilo-venv/bin/python -m pip install --no-cache-dir numpy pandas scipy statsmodels arch yfinance pyarrow pyyaml pytest ruff`.
4. Expected success: `sessions extended: 1`, last_run 2026-12-29, run_history 499, idempotent re-extend 0/0 with sha unchanged, `provider_digest_20261229.json` (7 assets, schema_version=1), handoff `Status: OK` / `Gate state: released`, drift PASS, ruff clean, data/raw clean, 7-module gate suite green.
5. After clean cycle: regenerate `research/experiments/candidate_shortlist_934.md`, re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, retarget this file to the next gate.
6. No manual commit (controller checkpoints); no synthetic test padding; no source changes unless the gate reveals a defect; no retries of identical failed commands.

## Failure branches (do not blindly retry)
- cmd2 exits 0 but `sessions extended: 0` / sha unchanged → incomplete/blocked cycle (bar not finalized or fetch failed); inspect `/tmp/cmd2.out`, do not force a second extend.
- 8c fails → new session provider digest missing/malformed (orchestrator arms `--extend-before`); repair the digest, re-run verification only, not a full cycle.
- Handoff `Status: OK` but a committed-artifact test fails → regenerate that artifact from new state, re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, then re-target.

## Validation commands
```
date -u                                   # expect >= 2026-12-29T22:00:00Z for a real cycle
sha256sum data/processed/paper_trading_state.yaml  # expect 9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba
ls data/processed/paper_trading/provider_digest_20261229.json CORRECTIVE_HANDOFF_POSTGATE_20261229.md 2>&1
git status --porcelain -- data/ config/   # expect empty
```
At/after gate:
```
GATE_EPOCH=1798581600 STATE_SHA256=9ae2e2c07855be6b45ae57666019a65ca245062bb7fb2f93ca46ce15db733cba bash scripts/post_gate_orchestrator.sh
```
