# Corrective Handoff — Invocation 2 (2026-12-30T18:45Z)

**Trigger:** latest blocker was that the prior corrective invocation
(`kilo-session-5-recovery-1.log`) emitted `CORRECTIVE_VERIFICATION=PASS` only
after starting background waiters, with no verified post-gate evidence and no
durable source change.

**Finding (material, not cosmetic):** three duplicate
`bash scripts/post_gate_orchestrator.sh --wait-until-gate` waiters were alive
(PIDs 57281/111291/113915, started 17:36Z/18:35Z/18:39Z) for gate
1798668000 (2026-12-30T22:00:00Z). They all read the pre-extension state before
the first `cmd2` write, so the same-date guard (`EXTEND_BEFORE == gate date`)
would not have fired for any of them. All three could have appended a duplicate
2026-12-30 session at the gate. The prior invocation's "PASS" did not address
this concurrency hazard.

## Correction (smallest sufficient change)

Added an exclusive, non-blocking single-runner lock keyed by `GATE_EPOCH` in
`scripts/post_gate_orchestrator.sh:210-230`, acquired after the
`STATE_SHA256` base pin and before the clock wait, and held for the whole run
(the fd closes on exit, so a dead runner releases it). A second runner for the
same gate exits 4 immediately instead of racing. The lock is in the git-ignored
`.kilo-runtime/` directory and does not change any gate, threshold, cost,
universe, workflow, or state logic.

Killed the three duplicate waiters and started exactly one patched persistent
waiter (PID 121594; background tool id `bgp_2c8458fe80012Taf55VkCe3JXy`) with
`GATE_EPOCH=1798668000` and base sha
`b720e470269545653de4073727fbf64ee030e6d9262b002ca47324a5224ff7f4`.

## Verification (exact commands and observed results)

- `bash -n scripts/post_gate_orchestrator.sh` → `SYNTAX_OK`
- `/tmp/kilo-venv/bin/python -m pytest tests/test_post_gate_orchestrator.py -q -p no:cacheprovider`
  → **80 passed in 24.13s** EXIT=0
- `/tmp/kilo-venv/bin/python -m pytest tests/test_post_gate_handoff_consistency.py tests/test_pre_gate_check.py -q -p no:cacheprovider`
  → **49 passed, 1 skipped in 1.15s** EXIT=0
- Duplicate same-gate runner:
  `GATE_EPOCH=1798668000 STATE_SHA256=b720e470… bash scripts/post_gate_orchestrator.sh --wait-until-gate --max-wait-seconds 5`
  → **DUP_EXIT=4** with
  `FATAL: another post-gate orchestrator already holds .kilo-runtime/post_gate_orchestrator.1798668000.lock for gate 2026-12-30T22:00:00Z; refusing to run concurrently (duplicate-waiter guard)`
- `flock -n .kilo-runtime/post_gate_orchestrator.1798668000.lock -c true`
  → **exit 1** (waiter holds the lock); `pgrep -af '^bash scripts/post_gate_orchestrator.sh --wait-until-gate$'`
  → exactly one waiter, PID 121594
- `CUTOFF_EPOCH=$(date -d '2026-12-30T22:26:14Z' +%s) GATE_EPOCH=1798668000 STATE_SHA256=b720e470… bash scripts/pre_gate_check.sh`
  → **PRE-GATE OK** at 18:45:42Z, T-11658s, state sha matches,
  `data/raw` clean, bridge artifacts absent,
  `GATE_REACHABLE=1` (budget to 22:26:14Z)
- `git status --porcelain` → only `M scripts/post_gate_orchestrator.sh`;
  `git status --porcelain -- data/ config/` empty; `data/raw` clean;
  `provider_digest_20261230.json` and `CORRECTIVE_HANDOFF_POSTGATE_20261230.md` absent

## Unresolved blocker / pending work

Hard clock: the gate is not released until 2026-12-30T22:00:00Z (epoch
1798668000); the post-gate cycle has not executed, so no post-gate artifacts
exist yet. The single locked waiter will run the full cycle and write the
durable handoff. Session budget ends 2026-12-30T22:26:14Z, ~26 min after the
gate; the historical full cycle takes ~8 min, so it should complete inside the
window.

## Next task (unchanged in substance, now with a guarded runner)

After 22:00Z, verify the waiter completed before anything else: state sha
advanced, `last_run_date=2026-12-30`, `run_history=500`, handoff
`Status: OK` with `Mode: full cycle (extend included)` and no `STEP FAILED`,
`provider_digest_20261230.json` present, `data/ config/` clean, `data/raw`
clean. If clean: regenerate `research/experiments/candidate_shortlist_934.md`,
re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, and
retarget to 500→501 at 2026-12-31T22:00:00Z (epoch 1798754400) with the new
post-500 sha. If the waiter failed or was superseded, diagnose the handoff and
`STEP FAILED` lines before any re-run; never run the mutating extend manually.
No manual commit (controller checkpoints); the worktree diff is +19 lines in
`scripts/post_gate_orchestrator.sh` plus this handoff and the
`NEXT_AGENT_TASK.md` status block.