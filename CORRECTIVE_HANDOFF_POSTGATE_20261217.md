# Post-Gate Handoff — cycle for gate 2026-12-17T22:00:00Z (orchestrator scripts/post_gate_orchestrator.sh)

- **Generated:** 2026-12-17T22:26:58Z UTC
- **Status:** FAILED — one or more verification steps failed (see STEP FAILED lines above)
- **Mode:** full cycle (extend included)
- **Gate state:** released (gate epoch reached)
- **State:** 41610594a2c1875007cbd43a5517e41a4dd2280aec6640806baae1829a03368f last_run=2026-12-17 nav=131189.64902767597 runs=492
- **Gate epoch:** 1797544800 (2026-12-17T22:00:00Z)
- **Orchestrator:** scripts/post_gate_orchestrator.sh (idempotent, restart-safe)
- **Cmds run:** 1 date, 2 extend, 3 drift, 4 idempotent re-extend, 4b record-status regen, 4c tsmomentum report regen, 5 6-module pytest, 6 git status, 7 data-cost inventory + tests, 8 ruff, 8b drift invariant, 8c coverage audit, 8d artifact reconciliation, 9 state fingerprint
- **Cmds skipped:** none
- **Waiter gap closed:** cmd7 now runs inside the cycle and the handoff is written into the repository (not /tmp).
