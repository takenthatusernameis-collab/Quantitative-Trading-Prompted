# NEXT_AGENT_TASK.md

## Status

- Session invocation 1 (2026-12-25T23:20Z): Step 0 pre-gate run for 2026-12-26T22:00:00Z gate (epoch 1798322400). `pre_gate_check.sh` EXIT=0, state sha matches baseline `4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601`, `data/raw` clean. Gate NOT reachable in-session (T-81543s, budget ~9052s); no mutating extend, no bridge started. `rates_duration_001` remains pre-registered only; no backtest/evaluation run.
- Session invocation 2 (2026-12-26T00:02Z): Step 0 pre-gate run repeated. `pre_gate_check.sh` EXIT=0, state sha matches baseline, `data/raw`/`config/` clean. `GATE_REACHABLE=0` (T-79078s >> budget 6587s); no bridge, no mutating extend. Gate 2026-12-26T22:00:00Z still ~21h58m away.

## Objective

Run the Step 0 pre-gate protocol for the 2026-12-26T22:00:00Z gate (epoch 1798322400): verify `pre_gate_check.sh` EXIT=0 and whether the gate is reachable in-session; if reachable and no bridge already ran the cycle (state sha / `provider_digest_20261226.json` / `CORRECTIVE_HANDOFF_POSTGATE_20261226.md` `Status: OK`), run at most one background `post_gate_orchestrator.sh --wait-until-gate` bridge; otherwise verify and stop (no mutating extend).

## Acceptance Criteria

1. `pre_gate_check.sh` EXIT=0; `GATE_REACHABLE` determined honestly (do not force a mutating extend if the gate is unreachable in-session).
2. No mutating extend attempted unless the gate is reached and no bridge already ran the cycle (state sha / `provider_digest_20261226.json` / `CORRECTIVE_HANDOFF_POSTGATE_20261226.md` `Status: OK`).
3. At most one `post_gate_orchestrator.sh` bridge (background, `--wait-until-gate`); no second full orchestrator rerun.
4. `git status --porcelain data/ config/` clean of unintended changes; no modification to the committed cache or existing config.
5. ruff clean on any touched Python; focused tests green; no live trading, no credentials, no workflow/config changes.

## Validation Commands

```bash
GATE_EPOCH=1798322400 STATE_SHA256=4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601 bash scripts/pre_gate_check.sh; echo "EXIT=$?"
git status --porcelain data/ config/
```

## Scope Boundaries

- Research/backtesting only. No live trades, no credentials, no workflow/config changes, no scheduled jobs.
- Gate-cycle task only: pre-gate verification and at most one post-gate bridge; no backtest, no parameter tuning, no evaluation, no promotion claim.
- Do not modify the committed cache further; do not re-run the data gate's upstream fetch.
- Do not re-run or re-pre-register `commodityrel_001` / `commoditytrend_001` / `rates_duration_001`.
- No manual commit (controller checkpoints).
