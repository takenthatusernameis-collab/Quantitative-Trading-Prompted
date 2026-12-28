# NEXT_AGENT_TASK.md

## 2026-12-28T08:25Z session — GATE CYCLE 497→498 EXECUTION (AT/ AFTER 22:00Z)

### Context
- Gate epoch `1798495200` (2026-12-28T22:00:00Z). Pre-gate readiness verified green in prior session: 148 focused tests passed, ruff clean, state sha baseline `4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601`, data/config clean, no gate artifacts.
- If current time < 22:00Z, DO NOT run pre_gate_check.sh; record blocker and hand off.

### Objective
Execute the gate cycle 497→498 once the clock allows: run pre_gate_check.sh, then at most one background post_gate_orchestrator.sh cycle. Preserve baseline state sha.

### Acceptance criteria
1. If now < 2026-12-28T22:00:00Z: document blocker, leave NEXT_AGENT_TASK.md pointing to next gate window, exit without running gate.
2. If now >= 2026-12-28T22:00:00Z: check for existing 12-28 gate bridge artifacts; if absent, run `GATE_EPOCH=1798495200 STATE_SHA256=4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601 bash scripts/pre_gate_check.sh` then at most one background `bash scripts/post_gate_orchestrator.sh`.
3. State sha remains `4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601` post-cycle (or documented change with justification).
4. No uncommitted data/config changes.

### Validation commands
```
date -u
ls provider_digest_20261228.json CORRECTIVE_HANDOFF_POSTGATE_20261228.md 2>&1
sha256sum data/processed/paper_trading_state.yaml
git status --porcelain -- data/ config/
```

### Scope boundaries
- No synthetic test padding. No source changes unless gate reveals defect. No manual commit (controller checkpoints). One background orchestrator cycle maximum.
- Anti-repetition: do not re-run pre_gate_check before the gate window.
