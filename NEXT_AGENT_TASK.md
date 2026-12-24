# NEXT_AGENT_TASK.md

## Current Gate Status (recorded 2026-12-24T16:21Z, corrective invocation 157)

- Seventh-script per-script check: COMPLETE. `scripts/pre_gate_check.sh` run with GATE_EPOCH=1798149600 and canonical state sha `8071ff2145a6332c81fa9b4a8f6cac4b9a5073aaa3ab9485dca21c9965507ab0` → EXIT=0 `PRE-GATE OK`, state sha matches, `data/raw` clean, STOP — do not re-run the cycle. `GATE_REACHABLE=0` (T-20317s to gate 2026-12-24T22:00:00Z; cutoff 2026-12-24T20:14:36Z; remaining budget 13993s).
- Gate: 2026-12-24T22:00:00Z (epoch 1798149600). State: 496 sessions, last_run 2026-12-23, NAV 131189.64902767597, run_history 496. No `provider_digest_20261224.json` / `CORRECTIVE_HANDOFF_POSTGATE_20261224.md` yet (expected before the gate).
- No mutating cycle, bridge, `--force`, or `data/raw` edit permitted this session (pre-gate contract STOPs).
- Next distinct investigation: at/after 2026-12-24T22:00:00Z, follow Step 0 (bridge check → Step 1 mutating cycle if no bridge) with GATE_EPOCH=1798149600 and the canonical state sha. If `GATE_REACHABLE=1` and no bridge/cycle, launch exactly ONE detached `post_gate_orchestrator.sh --wait-until-gate`. Acceptance: extend 1 → 497 / one state write / last_run 2026-12-24 / run_history 497; idempotent re-extend 0/0 sha unchanged; digest session=2026-12-24 7 assets schema_version=1; handoff OK full cycle; drift 497; coverage attested>=3 PASS; reconciliation PASS; ruff clean; `data/raw` clean; focused suite green. Then regenerate `research/experiments/candidate_shortlist_934.md`, re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, and update the task to the 2026-12-25T22:00:00Z gate (epoch 1798236000).
No S&P 500 cross-sectional price panel is available in the repository; `research/data/` contains no dataset matching the 40-ticker, 14,560-row, 1990-2024 description. Implementation of the cross-sectional momentum baseline is blocked until real data is acquired.

## Objective
Acquire raw daily adjusted-close prices for a 40-ticker S&P 500 universe (1990-2024) and persist them under `data/raw/sp500/` with provenance and integrity metadata, so the baseline momentum backtest can run.

## Acceptance Criteria
1. A script `research/collect_sp500_prices.py` fetches daily adjusted close for at least 40 S&P 500 tickers, 1990-2024, via yfinance or an equivalent free source.
2. Output saved to `data/raw/sp500/prices.parquet` plus `data/raw/sp500/manifest.json` with source, dates, counts, hashes.
3. No NaN-heavy columns; basic integrity checks (>1000 rows/ticker, no all-null).
4. Tests in `tests/test_collect_sp500_prices.py` pass.
5. `NEXT_AGENT_TASK.md` updated with the narrow momentum baseline task.

## Scope Boundaries
- No alpha analysis or backtest yet.
- No added dependencies.
- No fabricated data.
EOF