# NEXT_AGENT_TASK.md

## Status

- Session invocation 1 (this session, 2026-12-25T23:07Z): Step 0 executed fresh. The 2026-12-25T22:00:00Z gate (epoch 1798236000) already released; the persistent bridge (bgp_2aec83f4e001qx06deSGWvnk2e, orchestrator pid 3587) ran exactly one late catch-up Step 1 cycle which completed as a clean no-op: 2026-12-25 is a market holiday (Christmas), `sessions extended: 0`, state write count 0, state sha unchanged `4867fdba500c5f215c6f83d9b765ea5a1718b6da2d445307b0551e0b138c1601` (497 sessions, last_run 2026-12-24), no `provider_digest_20261225.json`, no `CORRECTIVE_HANDOFF_POSTGATE_20261225.md`; 192 focused tests passed; `data/raw` clean; ruff on the documented Python paths `All checks passed`; `bash -n scripts/post_gate_orchestrator.sh` EXIT=0. Per acceptance item 8 the no-op was recorded, not forced; no second bridge/cycle and no `--force`. The ruff 684-error report on the `.sh` file was a tooling false positive (Python linter applied to bash); dispositioned `verified` in `.kilo-runtime/worker-disposition.json` for review-0077.

- Deferred committed-cache extension write (post-gate, performed this session): copied exactly five verified scratch files into `data/raw/` -- `ZN-F.parquet` (73da072c…), `ZT-F.parquet` (8a556f43…), `^FVX.parquet` (db3cee12…), `^TNX.parquet` (d2ecb492…), `^TYX.parquet` (db3ecd03…). `TLT.parquet` (22987a3b…) and `ZB-F.parquet` (26f740c3…) left unmodified. Frozen gate re-run on the committed cache: common inception 2005-01-03 (deadline 2011-10-20), 5702 business days (required 3906), 24 business-day folds / 22 session folds (min 10), curve covers tradable span, futures continuity PASS (max 1-day move 0.0360, 1 jump >3%), 0 missing/duplicate/non-positive closes across all six files. Gate PASSED; `rates_duration` is data-ready on the committed cache. `data/config` fingerprints changed only by the five additive files; no hand edits to existing data.

- `commodityrel_001` and `commoditytrend_001` are Rejected/Failed and closed; `commodity futures roll carry` is in CLOSED_FAMILIES. Do not re-run or re-pre-register them.

## Objective

Pre-register a `rates_duration` candidate (hypothesis + frozen config) **before any backtest or evaluation**, now that the committed cache carries `ZN=F`, `ZT=F` and the 5Y/10Y/30Y curve (common inception 2005-01-03, 24 folds, 13/13 integrity). Follow the `commodityrel_001` pre-registration pattern: a hypothesis document and a frozen config that pin the universe, signal, benchmark, cost model, walk-forward design, promotion gates, and falsification conditions before any out-of-sample result exists. No backtest, no parameter search, no evaluation run in this task.

## Acceptance Criteria

1. `research/hypotheses/rates_duration_001.md` created with full Research Documentation Standards (mechanism, expected direction/magnitude, holding horizon, universe, features/data sources, entry/exit rules, benchmark, known confounders, falsification condition, cost model) and a version-history note stating it is pre-registered before any evaluation.
2. `config/rates_duration_001.yaml` created, frozen, with data gate measured values (common inception 2005-01-03, 5702 business days, 24 folds, 13/13 integrity), committed-cache provenance (TLT/ZB-F retained unmodified; five additive files with their manifest hashes), universe TLT+ZN=F+ZT=F with curve inputs, cost model from the committed model (1 bp commission + 2 bp slippage per unit weight change, 2% rf), and the standard 10y/12m/6m walk-forward design with 21-day purge/embargo.
3. No evaluation/backtest script executed; no `research/rates_duration_001_evaluation.py` run; no metrics generated. If an evaluation scaffold is added, it must be un-run and must not emit results.
4. `git status --porcelain data/ config/` shows only the five intended additive files (no modification to TLT/ZB-F or any config).
5. `ruff` clean on any touched Python; focused tests green; no live trading, no credentials, no workflow/config changes.

## Validation Commands

```bash
ls research/hypotheses/rates_duration_001.md config/rates_duration_001.yaml
git status --porcelain data/ config/
/tmp/kilo-venv/bin/ruff check src scripts tests research 2>&1 | tail -5
python -m pytest -q tests/test_rates_duration_cache_extension_001.py tests/test_rates_duration_data_gate_001.py
```

## Scope Boundaries

- Research/backtesting only. No live trades, no credentials, no workflow/config changes, no scheduled jobs.
- Pre-registration only: hypothesis + frozen config. No backtest, no parameter tuning, no evaluation, no promotion claim.
- Do not modify the committed cache further; do not re-fetch or re-run the data gate's upstream fetch (scratch provenance is already verified and matches).
- Do not re-run or re-pre-register `commodityrel_001` / `commoditytrend_001`.
- Next gate: 2026-12-26T22:00:00Z (epoch 1798322400); the maintenance cycle at that gate must be checked first per the Step 0 protocol before any mutation.
EOF
echo "written"