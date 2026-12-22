# Data-freshness audit — canonical `data/raw` vs paper timeline (2026-12-22)

Read-only audit plus one `--dry-run` (canonical `data/raw` never written; no state,
config, gate, cost, universe, workflow, or `data/raw` mutation). No cycle was run
(gate `1797976800` = 2026-12-22T22:00:00Z not reached at audit time).

## Question

Is the stale canonical `data/raw` (last refresh 2026-11-10) blocking, or corrupting,
the 494-session paper-trading state (through 2026-12-21) or the post-gate extend
(494 → 495)?

## Method

1. Inventory every `data/raw/**/*.parquet` by max timestamp (equity/futures via the
   DatetimeIndex; crypto via its `datetime` column).
2. Read the per-session `provider_digest_*.json` artifacts for 2026-12-04 … 2026-12-21
   (slice row counts, sha256, closes) and a live `yfinance` SPY probe.
3. Cross-check **all 494** paper sessions: `regime_YYYYMMDD.parquet::regime_exposure`
   vs `daily_pnl_YYYYMMDD.parquet::daily_return`, plus the state's
   `cumulative_returns`.
4. Read the extend wiring (`research/extend_paper_trading_state.py:main`) and its
   pinning test.
5. `research/refresh_raw_cache.py --dry-run` (scratch fetch, canonical untouched) to
   quantify the append gap exactly.

## Findings

### 1. Canonical `data/raw` is stale (last refresh 2026-11-10)

`research/reports/raw_cache_integrity_manifest.json` (generated 2026-11-11) shows the
last append took the 8-symbol equity cache from 2026-11-05 → **2026-11-10**. Since
then no canonical refresh was committed. Current max dates:

| Group | Max date in `data/raw` |
|---|---|
| Equity (SPY, QQQ, IWM, TLT, GLD, EFA, EEM, ^VIX) | 2026-11-10 |
| Sector ETFs (XL*, XLE, XLP, XLU, XLV, XLY) | 2026-10-08 |
| Commodities/futures (CL-F, GC-F, NG-F, ZB-F, BNO, GSG, UNG, USO) | 2026-10-15 (some 2026-10-21) |
| Crypto klines (BTC/ETH spot+perp) | 2026-09-30 |
| Crypto funding (`*_funding*.parquet`) | 2026-10-20 |

Dry-run of the sanctioned refresh (`research/refresh_raw_cache.py --dry-run`, canonical
untouched) quantifies the equity gap: **29 trading sessions (2026-11-11 … 2026-12-21)
missing per symbol, 232 rows across 8 symbols** (e.g. SPY 8504→8533, ^VIX 8525→8554,
all "appended" in dry-run). Crypto would need the separate Binance collector, not this
script.

### 2. The paper extend is immune to the stale canonical cache

`research/extend_paper_trading_state.py:main` fetches into a `TemporaryDirectory`
scratch with `force=True` (lines ~541–547), so it never reads `data/raw`. Pinned by
`tests/test_paper_trading_extend.py::test_main_uses_scratch_raw_dir_and_leaves_cache_untouched`,
which asserts `raw_dir != canonical data/raw`, `force is True`, and the canonical cache
is byte-identical before/after. The 2026-12-21 post-gate cycle (extend 493 → 494) also
completed successfully with `data/raw` ending 2026-11-10, confirming the cycle does not
depend on fresh canonical data.

### 3. The 494-session paper state is internally consistent and live-derived

`data/processed/paper_trading/provider_digest_20261221.json` shows the extended slice
growing 8521 (12-04) → 8532 (12-21) rows with real closes (SPY 731.48, QQQ 677.99,
TLT 79.98) and a per-session sha256; a direct `yfinance` SPY fetch returns through
2026-12-21. The paper is therefore using live data, not the stale cache.

Zero returns are **intended-flat regime periods, not missing-data artifacts**. Full
494-session cross-check:

- 70 sessions have `daily_return == 0`; **all 70 have `regime_exposure == 0.0`**;
- **0** zero-return sessions have `regime_exposure == 1.0`;
- 75 sessions have `regime_exposure == 0.0`; 70 are exactly zero and 5 are nonzero
  transition-day returns (position changed at the close).

This is consistent with the documented SPY<200d SMA regime liquidation
(`research/reports/drift_decision_20261118.md`, `zero_weight_classification_001.md`,
which covered only 2026-11-02…11-18; this audit extends the classification to all
494 sessions). No zero-return session has an active exposure, so none is a dropped
write or a stale-price artifact.

## Conclusion

- The 494-session paper state is **not corrupted** by the stale canonical `data/raw`.
- The post-gate extend (494 → 495, target 2026-12-22) will use live scratch data and
  is **not blocked** by `data/raw` freshness.
- The stale canonical cache affects **historical backtest / candidate reproducibility**
  only: `research/candidate_shortlist_934.py` reads `data/raw` and never fetches, so
  raw-backed evaluations are limited to 2026-11-10 today.

## Post-gate tasks (in this order; none executed pre-gate)

1. Run the post-gate cycle exactly once per the runbook with `data/raw` clean at
   2026-11-10, and verify its acceptance criteria (495 sessions, `last_run_date`
   2026-12-22, real Tuesday bar, idempotent re-extend 0/0, digest 2026-12-22,
   drift 495/9/9/0.5, coverage/reconciliation PASS, ruff clean, `data/raw` clean).
2. Only after the cycle verifies, backfill the canonical equity cache:
   `python research/refresh_raw_cache.py` (appends the 232 dry-run rows, 2026-11-11…12-21),
   then **commit** the parquet changes so `git status --porcelain -- data/raw` stays
   empty, then re-run coverage/reconciliation and confirm the raw-backed candidate
   inventory extends to 2026-12-21. (Backfilling before the cycle would dirty
   `data/raw` and violate the cycle's clean-`data/raw` precondition, so it is
   post-cycle and committed.)
3. If live crypto research is in scope, separately backfill crypto klines (→ 2026-12-22)
   and funding (→ latest) with `research/collect_binance_crypto_funding.py`; this is
   not on the equity paper path.

## Limits

Read-only for `data/`, `config/`, state, and workflow; no cycle run (gate unreachable);
no bridge launched; no threshold/gate/cost/universe change. This audit resolves the
prior "data freshness / determine authoritative source/backfill" open item with
evidence and turns it into a precise post-cycle backfill task.