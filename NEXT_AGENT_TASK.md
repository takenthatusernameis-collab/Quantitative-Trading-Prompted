## Post-gate runbook — gate 2026-12-24T22:00:00Z (epoch 1798149600)

**Next gate after this runbook:** 2026-12-25T22:00:00Z (epoch 1798236000).

**Entry (as of 2026-12-23T23:55Z, post-cycle).** Gate 2026-12-23T22:00:00Z (epoch 1798063200) released; full post-gate cycle completed (cycle commit `98aa168`, addendum `e3cef8b`, attestation backfill `9f409c3`, test-only `14cc8b9`, handoff `4182d5e`). HEAD `4182d5e` == `origin/main` `13482c3` + 2 local commits (`14cc8b9` test-only, `4182d5e` handoff); worktree clean before this edit. State sha `8071ff2145a6332c81fa9b4a8f6cac4b9a5073aaa3ab9485dca21c9965507ab0` (496 sessions, last_run 2026-12-23, NAV 131189.64902767597); `/tmp/kilo-venv` present; no bridge/orchestrator process; `provider_digest_20261223.json` exists at `data/processed/paper_trading/provider_digest_20261223.json` (session 2026-12-23, 7 assets, `schema_version=1`); `CORRECTIVE_HANDOFF_POSTGATE_20261223.md` Status OK, Mode full cycle (extend included). Latest per-session artifact `risk_state_20261223.parquet` appended.

**Pre-flight status at final HEAD (fresh 2026-12-23T23:51Z, all EXIT=0):** focused gate + riskparity suite (`test_post_gate_orchestrator`, `test_candidate_shortlist_934`, `test_go_no_go_evaluation`, `test_handoff_hygiene`, `test_riskparity_001_eval`) **153 passed in 29.51s**; `ruff check src scripts tests` clean; drift `496/9/9/0.5`; coverage `attested=30 covered=466 unverified=30` **OVERALL PASS**; reconciliation `attested=0 unattested=0` window `2025-01-02..2026-12-23` **OVERALL PASS**; `pre_gate_check` for gate `1798149600` → PRE-GATE OK, state sha matches, `data/raw` clean, STOP, `GATE_REACHABLE=0` (cutoff 2026-12-24T02:27:18Z, T-79711s). The 12-23 cycle is complete and verified; the post-gate orchestration logic and the real extend contract are positively covered.
**This session (2026-12-24T00:35Z, session 9 invocation 1):** `GATE_EPOCH=1798149600 STATE_SHA256=8071ff2145a6332c81fa9b4a8f6cac4b9a5073aaa3ab9485dca21c9965507ab0 bash scripts/pre_gate_check.sh` → PRE-GATE OK, `GATE_REACHABLE=0` (T-77008s to gate 2026-12-24T22:00:00Z > remaining budget 6646s, controller heartbeat cutoff 2026-12-24T02:27:18Z). No orchestrator/bridge/process running (`ps aux` clean); no `provider_digest_20261224.json`, no `CORRECTIVE_HANDOFF_POSTGATE_20261224.md`; `git status --short` clean; `data/raw` clean. **STOP per runbook: no mutating cycle, no bridge, no `--force`, no `data/raw` edit.** No-op/blocked; disposition recorded in `.kilo-runtime/worker-disposition.json` (disposition: blocked; the prior supervisor recommendation `...review-0019` is superseded — its orchestrator-running premise is stale). Next session at/after 2026-12-24T22:00:00Z: re-run pre-gate (same GATE_EPOCH, current state sha); if `GATE_REACHABLE=0` STOP again; if `GATE_REACHABLE=1` and no bridge/cycle exists, launch exactly one detached `post_gate_orchestrator.sh --wait-until-gate` (background_process, not a foreground call the 120s timeout would kill).

**Scheduling / bridge rule (authoritative).** Run `GATE_EPOCH=1798149600 STATE_SHA256=<current state sha> bash scripts/pre_gate_check.sh` first; its exit code and `GATE_REACHABLE` line decide:
- `GATE_REACHABLE=0` (session cutoff before the gate): STOP. No mutating cycle, no bridge, no `--force`, no `data/raw` edit. Record no-op/blocked and hand off. (This session: cutoff 2026-12-24T02:27:18Z precedes the 2026-12-24T22:00:00Z gate.)
- `GATE_REACHABLE=1` (the gate falls inside this session) and Step 0 finds no bridge/cycle: launch exactly ONE `GATE_EPOCH=1798149600 STATE_SHA256=<current state sha> bash scripts/post_gate_orchestrator.sh --wait-until-gate` as a detached background process (background_process tool — not a foreground shell call, which can be killed by the 120s tool timeout before the gate). Then verify Step 2 when it completes. Do not launch a second cycle or bridge after a successful one.
- Step 0 finds a bridge/cycle already ran the gate: verify Step 2 and STOP (no second run).
- This session starts after the gate and no digest/handoff exists: run Step 1 exactly once (no `--read-only`, no `--force`).

**If the next session starts before 2026-12-24T22:00:00Z:** re-run the pre-gate check (same GATE_EPOCH and current state sha). If `GATE_REACHABLE=0`, STOP — no mutating cycle, no bridge, no `--force`, no `data/raw` edit. If `GATE_REACHABLE=1` and no bridge/cycle exists, apply the detached `--wait-until-gate` rule above; do not run a foreground wait that the 120s tool timeout will kill.

**Step 0 — check whether a bridge already ran the cycle (before any mutating command).** Confirm bridge/orchestrator liveness first (`ps aux | grep -E 'post_gate|bridge|orchestrator'` must return nothing), per the outstanding supervisor recommendation. Then look for: state sha → 497 / `last_run_date` 2026-12-24 / `provider_digest_20261224.json` (session 2026-12-24, 7 assets, schema_version=1) / `CORRECTIVE_HANDOFF_POSTGATE_20261224.md` with `Status: OK` and `Mode: full cycle (extend included)`. If yes, verify the Step 2 acceptance and STOP (no second mutating run, no `--force`). If no, apply the Scheduling / bridge rule above: `GATE_REACHABLE=0` → STOP; `GATE_REACHABLE=1` and no bridge/cycle → launch exactly one detached `--wait-until-gate` bridge; session starts after the gate with no digest/handoff → Step 1 exactly once.

**Step 1 — run exactly one full mutating cycle.**
```
GATE_EPOCH=1798149600 STATE_SHA256=<current state sha> bash scripts/post_gate_orchestrator.sh
```
No `--read-only`, no `--force`, no second bridge. It runs cmds 1, 2 (extend), 3, 4 (idempotent re-extend), 4b, 4c, 5, 6, 7, 8, 8b, 8c, 8d, 9 and writes `CORRECTIVE_HANDOFF_POSTGATE_20261224.md`.

**Step 2 — acceptance (all must hold).**
- `sessions extended: 1` and exactly one state write; `last_run_date` 2026-12-24; `run_history` length 497
- idempotent re-extend: `sessions extended: 0`, state sha unchanged
- `provider_digest_20261224.json`: session 2026-12-24, 7 assets, `schema_version=1`
- handoff: Status OK, Mode full cycle (extend included), Cmds run includes 2/4/4b/4c
- drift `sessions=497`; coverage attested>=3 PASS; reconciliation PASS; ruff clean
- `git status --porcelain -- data/raw` empty; focused gate suite green
- If `sessions extended: 0`: do NOT force, do NOT edit `data/raw` or the state — record no-op/blocked (bar not finalized or `fetch_error`) and hand off; do not re-run at the same gate.

**Step 3 — commit the cycle's durable outputs (the cycle regenerates reports and leaves the tree dirty by design).**
- Commit `CORRECTIVE_HANDOFF_POSTGATE_20261224.md`, the regenerated `research/reports/paper_trading_record_status_001.md` and `research/reports/tsmomentum_*` / `research/experiments/...` artifacts, and any other cycle outputs.
- Regenerate `research/experiments/candidate_shortlist_934.md` per its tool, then re-run `tests/test_candidate_shortlist_934.py::test_committed_artifacts_are_reproducible_from_a_fresh_run` (must pass) and the focused gate suite.
- Confirm `git status --porcelain -- data/raw` is empty and the tree is clean or carries one documented commit.

**Step 4 — record.** Append a fresh addendum to `CORRECTIVE_HANDOFF_CURRENT.md` with the actual observed outputs (never assumed), update this file to the next gate, and leave the worktree clean or with one documented commit.

**Boundaries.** Research/backtest only; never place live trades or enable live trading; no secrets; no workflow/agent-count changes; if a provider quota/signup error appears, restore quota rather than editing the repo. If this activation's cutoff precedes the gate, derive from this file at/after 2026-12-24T22:00:00Z rather than assuming a bridge ran.