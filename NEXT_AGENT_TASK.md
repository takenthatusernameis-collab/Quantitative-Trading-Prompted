# Next Agent Task: 2026-12-19 post-gate cycle (extend 493 → 494)

## Current status — 2026-12-18T22:58Z (pre-gate; gate unreachable in-session)

- **Pre-gate check (this session):** `scripts/pre_gate_check.sh` GATE_EPOCH=1797717600 STATE_SHA256=0ea58e40b811d6d0c774e8f679cc6fef3de366da2f1c5cfc742908d5729d47dd → EXIT=0, PRE-GATE OK, state sha matches, data/raw clean, GATE_REACHABLE=0 (T-82898s ≈ 23.0h > remaining budget ~21076s; controller heartbeat cutoff 2026-12-19T04:49:38Z precedes gate). No mutating extend attempted; working tree clean (`git status --porcelain` empty).
- **Previous cycle (2026-12-18T22:00 gate; extend 492 → 493):** orchestrator `orchestrator_run_20261218_corrective3.log` → cycle complete WITH FAILURES at 22:11:52Z. State sha `0ea58e40...` unchanged, runs=493, last_run=2026-12-18, nav=131189.64902767597. **Failed step:** cmd4c tsmomentum report regen rc=1 for `tsmomentum_same_session_vol_correction` (22:04:16Z) and `tsmomentum_vol_estimate_consolidation` (22:08:36Z). Root cause reproduced this session: both scripts fail at `import numpy as np` → `ModuleNotFoundError: No module named 'numpy'` (no venv; system python3 lacks numpy and pytest). `CORRECTIVE_HANDOFF_POSTGATE_20261218.md` Status: FAILED — this status block is reconciled with it (no `Status: OK` claim repeated).
- **Limitation:** no pytest/venv/numpy this session — focused-pytest green criterion and the 6-module gate suite could not be re-verified; defer to next session. `provider_digest_20261218.json` validity not independently confirmed this session either.
- **Handoff:** at/after 2026-12-19T22:00:00Z first check whether a bridge already ran the cycle (state sha / provider_digest_20261219.json / CORRECTIVE_HANDOFF_POSTGATE_20261219.md `Status: OK`); investigate/fix the cmd4c numpy failure before re-running the cycle; if no bridge ran, run pre-gate then background `post_gate_orchestrator.sh` (at most one `--wait-until-gate` bridge). Before the gate, pre-gate verification only — no mutating extend.

## Acceptance criteria (next cycle, verify at gate release)
- extend_paper_trading_state: sessions extended: 1, state write count: 1, NAV unchanged, last_run_date='2026-12-19', run_history=494; idempotent re-extend → sessions extended: 0, write count: 0, sha unchanged.
- provider_digest_20261219.json present and structurally valid (session=2026-12-19, 7 assets, schema_version=1).
- CORRECTIVE_HANDOFF_POSTGATE_20261219.md → Status: OK, Mode: full cycle (extend included).
- drift: sessions=494, regime_transitions=9, high_turnover_sessions=9, threshold=0.5, DRIFT_EXIT=0.
- coverage `--extend-before 2026-11-30`: OVERALL: PASS, attested >= 3.
- reconciliation: OVERALL: PASS.
- ruff check src: clean.
- `git status --porcelain -- data/raw`: empty.
- focused pytest: green (exit 0); data/raw untouched; no threshold/gate/cost/universe/clock-gate changes; no manual commit (controller checkpoints).
- No second bridge launched; no mutating extend re-attempted; no `--force` used.

## Scope boundaries
- Research/backtesting only. No live trading, no secrets, no new dependencies/services/infrastructure.
- Do not re-open supervisor-reviewed test files unless a real gap is shown.
- Smallest sufficient change; preserve backward compatibility.
