# NEXT_AGENT_TASK.md

## Current Gate Status (recorded 2026-12-24T16:21Z, corrective invocation 157)

- Seventh-script per-script check: COMPLETE. `scripts/pre_gate_check.sh` run with GATE_EPOCH=1798149600 and canonical state sha `8071ff2145a6332c81fa9b4a8f6cac4b9a5073aaa3ab9485dca21c9965507ab0` → EXIT=0 `PRE-GATE OK`, state sha matches, `data/raw` clean, STOP — do not re-run the cycle. `GATE_REACHABLE=0` (T-20317s to gate 2026-12-24T22:00:00Z; cutoff 2026-12-24T20:14:36Z; remaining budget 13993s).
- Gate: 2026-12-24T22:00:00Z (epoch 1798149600). State: 496 sessions, last_run 2026-12-23, NAV 131189.64902767597, run_history 496. No `provider_digest_20261224.json` / `CORRECTIVE_HANDOFF_POSTGATE_20261224.md` yet (expected before the gate).
- No mutating cycle, bridge, `--force`, or `data/raw` edit permitted this session (pre-gate contract STOPs).
- Next distinct investigation: at/after 2026-12-24T22:00:00Z, follow Step 0 (bridge check → Step 1 mutating cycle if no bridge) with GATE_EPOCH=1798149600 and the canonical state sha. If `GATE_REACHABLE=1` and no bridge/cycle, launch exactly ONE detached `post_gate_orchestrator.sh --wait-until-gate`. Acceptance: extend 1 → 497 / one state write / last_run 2026-12-24 / run_history 497; idempotent re-extend 0/0 sha unchanged; digest session=2026-12-24 7 assets schema_version=1; handoff OK full cycle; drift 497; coverage attested>=3 PASS; reconciliation PASS; ruff clean; `data/raw` clean; focused suite green. Then regenerate `research/experiments/candidate_shortlist_934.md`, re-run `test_committed_artifacts_are_reproducible_from_a_fresh_run`, and update the task to the 2026-12-25T22:00:00Z gate (epoch 1798236000).

## S&P 500 Data Acquisition — COMPLETE

- `research/collect_sp500_prices.py` created: fetches daily OHLCV for 42 S&P 500 tickers (1990-01-02 .. 2024-12-30) via yfinance with bounded retry, UTC DatetimeIndex, MultiIndex (field, ticker) columns, forward-filled within each symbol.
- `data/raw/sp500/prices.parquet`: 8816 rows × 210 columns, sha256 recorded in manifest.
- `data/raw/sp500/manifest.json`: source, dates, counts, sha256 hashes, per-ticker integrity stats. All 42 tickers >=1000 rows, none all-null.
- `tests/test_collect_sp500_prices.py`: 18 offline tests pass (stubbed yfinance.download), ruff clean.

## Objective — Narrow Cross-Sectional Momentum Baseline

Run a cross-sectional momentum baseline backtest on the acquired S&P 500 panel (`data/raw/sp500/prices.parquet`) to establish whether a reproducible, net-of-cost edge exists before any alpha analysis.

## Acceptance Criteria (Momentum Baseline)

1. A script `research/csmomentum_baseline_001.py` computes 12-month lookback / 1-month hold cross-sectional momentum (top decile long, bottom decile short, equal-weighted) on the S&P 500 panel, rebalanced monthly.
2. Output saved to `research/experiments/csmomentum_baseline_001.md` with gross and net returns (fees 1 bps, spread 1 bps, slippage 0.5 bps per turnover), Sharpe, CAGR, max drawdown, turnover, trade count.
3. Tests in `tests/test_csmomentum_baseline_001.py` pass (synthetic, offline, no network).
4. `NEXT_AGENT_TASK.md` updated with the narrow go/no-go evaluation task (promotion gate: net OOS Sharpe >= 0.9 and >100 pooled OOS trades).

## Scope Boundaries
- No alpha analysis beyond the momentum baseline yet.
- No added dependencies.
- No fabricated data.
- No live trading, no credential access, no workflow/agent changes.
EOF