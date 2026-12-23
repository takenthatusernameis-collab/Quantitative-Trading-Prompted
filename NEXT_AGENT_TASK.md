## Post-gate runbook — gate 2026-12-23T22:00:00Z (epoch 1798063200)

**Next gate after this runbook:** 2026-12-24T22:00:00Z (epoch 1798149600).

**Entry (as of 2026-12-23T20:02Z).** HEAD `43e9ddc` == `origin/main` (controller checkpoint of the 19:58Z session-24 addenda; code/state byte-identical to full-suite-green `2586b93` plus the committed test-only extension `tests/test_plateau_analysis.py` 15 → 22 collected, +65 lines: formatter edge cases and baseline fail-closed propagation). Worktree clean; `git status --porcelain -- data/raw` empty. State sha `0bdef2fd17a943fd64057dc446e3b2467dda643911c8d985d69a807d6f7b1d69` (495 sessions, last_run 2026-12-22, NAV 131189.64902767597); `/tmp/kilo-venv` present; no bridge/orchestrator process; no `provider_digest_20261223.json` (only the pre-gate verification handoff exists). Latest per-session artifact is `risk_state_20261222.parquet` (12-23 not yet appended). Gate unreachable before 22:00Z (`pre_gate_check.sh` → `GATE_REACHABLE=0`); do NOT force.

**Pre-flight status at final HEAD (2026-12-23T18:03Z, all EXIT=0):** 7-module cycle suite 192 passed; inventory pytest 43 passed; offline mutating success-path (exact extend-1 / state-write-1 / idempotent no-op contract) 155 passed; focused gate suite incl. 70 orchestrator full-cycle/no-op/read-only tests + candidate-shortlist reproducibility guard + handoff hygiene 133 passed; ruff clean; drift 495/9/9/0.5; pre-gate EXIT=0 `GATE_REACHABLE=0` (T-14449s > budget 9150s). The post-gate orchestration logic and the real extend contract are both positively covered, so a pre-gate sandbox rehearsal would not add verifiable coverage.

**If the next session starts before 2026-12-23T22:00:00Z:** re-run the pre-gate check (same GATE_EPOCH and current state sha) and STOP — no mutating cycle, no bridge, no `--force`, no `data/raw` edit.

**Scheduling note:** the next automated run is expected ~02:26Z on 2026-12-24 (per the 18:50Z addendum), because the run active across the 22:00Z gate starts ~20:31Z and STOPs. A session starting between 22:00Z and ~02:26Z should still follow Step 0/1 if the gate/bar is released and no digest/handoff exists, but must not launch a second cycle or bridge after a successful one.

**If the next session starts at/after 2026-12-23T22:00:00Z:** Step 0 still applies. If a bridge ran the cycle, verify Step 2 and STOP (no second run). If no digest/handoff exists, run Step 1 exactly once.

**Step 0 — check whether a bridge already ran the cycle (before any mutating command).** Confirm bridge/orchestrator liveness first (`ps aux | grep -E 'post_gate|bridge|orchestrator'` must return nothing; observed zero processes at 20:00Z), per the outstanding supervisor recommendation. Then look for: state sha → 496 / `last_run_date` 2026-12-23 / `provider_digest_20261223.json` (session 2026-12-23, 7 assets, schema_version=1) / `CORRECTIVE_HANDOFF_POSTGATE_20261223.md` with `Status: OK` and `Mode: full cycle (extend included)`. If yes, verify the Step 2 acceptance and STOP (no second mutating run, no `--force`). If no, proceed to Step 1.

**Step 1 — run exactly one full mutating cycle.**
```
GATE_EPOCH=1798063200 STATE_SHA256=<current state sha> bash scripts/post_gate_orchestrator.sh
```
No `--read-only`, no `--force`, no second bridge. It runs cmds 1, 2 (extend), 3, 4 (idempotent re-extend), 4b, 4c, 5, 6, 7, 8, 8b, 8c, 8d, 9 and writes `CORRECTIVE_HANDOFF_POSTGATE_20261223.md`.

**Step 2 — acceptance (all must hold).**
- `sessions extended: 1` and exactly one state write; `last_run_date` 2026-12-23; `run_history` length 496
- idempotent re-extend: `sessions extended: 0`, state sha unchanged
- `provider_digest_20261223.json`: session 2026-12-23, 7 assets, `schema_version=1`
- handoff: Status OK, Mode full cycle (extend included), Cmds run includes 2/4/4b/4c
- drift `sessions=496`; coverage attested>=3 PASS; reconciliation PASS; ruff clean
- `git status --porcelain -- data/raw` empty; focused gate suite green
- If `sessions extended: 0`: do NOT force, do NOT edit `data/raw` or the state — record no-op/blocked (bar not finalized or `fetch_error`) and hand off; do not re-run at the same gate.

**Step 3 — commit the cycle's durable outputs (the cycle regenerates reports and leaves the tree dirty by design).**
- Commit `CORRECTIVE_HANDOFF_POSTGATE_20261223.md`, the regenerated `research/reports/paper_trading_record_status_001.md` and `research/reports/tsmomentum_*` / `research/experiments/...` artifacts, and any other cycle outputs.
- Regenerate `research/experiments/candidate_shortlist_934.md` per its tool, then re-run `tests/test_candidate_shortlist_934.py::test_committed_artifacts_are_reproducible_from_a_fresh_run` (must pass) and the focused gate suite.
- Confirm `git status --porcelain -- data/raw` is empty and the tree is clean or carries one documented commit.

**Step 4 — record.** Append a fresh addendum to `CORRECTIVE_HANDOFF_CURRENT.md` with the actual observed outputs (never assumed), update this file to the next gate, and leave the worktree clean or with one documented commit.

**Boundaries.** Research/backtest only; never place live trades or enable live trading; no secrets; no workflow/agent-count changes; if a provider quota/signup error appears, restore quota rather than editing the repo. If this activation's cutoff precedes the gate, derive from this file at/after 22:00:00Z rather than assuming a bridge ran.