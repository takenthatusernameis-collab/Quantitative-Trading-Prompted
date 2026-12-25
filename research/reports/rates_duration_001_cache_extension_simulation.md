# Rates-duration committed-cache extension -- dry-run (Cycle 954)

**Method:** a dry-run simulation of the committed-cache extension prescribed by the Cycle 954 `rates_duration` data gate. The committed `data/raw` cache retains `TLT` and `ZB-F` only; this tool simulates adding `ZN=F`, `ZT=F` and the 5Y/10Y/30Y curve by combining the retained committed cache files with the upstream scratch frames from `/tmp/scratchpad/rates_duration_fetch`, then running the frozen gate over the intersection of the extended panel's calendars. **Nothing is written under `data/` or `config/`.** This is not a trading verdict, not a backtest, and not a pre-registration.

**Determinism:** the document carries no run time. Two consecutive generations from the same scratch fetch are byte-identical.

## 1. Committed cache snapshot (retained, unmodified)

| Symbol | File | Source | Rows | First | Last | SHA-256 |
|---|---|---|---|---|---|---|
| `TLT` | `TLT.parquet` | committed_cache | 6111 | 2002-07-30 | 2026-11-10 | `22987a3b280d135a...8e11985f3abc5ee6` |
| `ZB=F` | `ZB-F.parquet` | committed_cache | 2964 | 2015-01-02 | 2026-10-15 | `26f740c341408310...7ed27d1cdab8957b` |

## 2. Extension manifest (files to add; additive only)

| Symbol | File | Source | Rows | First | Last | SHA-256 |
|---|---|---|---|---|---|---|
| `ZN=F` | `ZN-F.parquet` | scratch_upstream | 5519 | 2005-01-03 | 2026-12-24 | `73da072c523c6a62...e1aafebe66ce13c5` |
| `ZT=F` | `ZT-F.parquet` | scratch_upstream | 5531 | 2005-01-03 | 2026-12-24 | `8a556f43a5f8d38f...2b1b72f67234e0ce` |
| `^FVX` | `^FVX.parquet` | scratch_upstream | 5525 | 2005-01-03 | 2026-12-24 | `db3cee12feba8ade...5fc8f52286bfae9a` |
| `^TNX` | `^TNX.parquet` | scratch_upstream | 5525 | 2005-01-03 | 2026-12-24 | `d2ecb492a36f0453...3701696eba7b3bfb` |
| `^TYX` | `^TYX.parquet` | scratch_upstream | 5525 | 2005-01-03 | 2026-12-24 | `db3ecd03dc814ced...2845e18fad9f31fe` |

Files that would be modified by the extension: none.

Note: `ZB-F` (30-year bond future) is retained but sits outside the 10-year gate panel; it is not part of the extension.

## 3. Extended panel gate measurement

**Extended tradable panel** `TLT+ZN=F+ZT=F`: common inception `2005-01-03` (deadline `2011-10-20`), common end `2026-11-10`, 5702 business days (required 3906), 24 business-day folds and 22 session-calendar folds (required 10).

**Curve panel** `^FVX+^TNX+^TYX`: common inception `2005-01-03`, common end `2026-12-24`, 5734 business days, 24 business-day folds; covers the tradable span: PASS.

**Futures continuity**: ZN=F/ZT=F max 1-day move 0.0360, >3% jumps 1; PASS.

**Upstream parity**: extended panel matches the upstream panel on the overlap with max|diff| 0 for all tradable symbols (committed `TLT` is byte-identical to upstream on the overlap; the new files are the upstream scratch frames).

**Caveat**: the retained committed `TLT` cache ends `2026-11-10`; upstream `TLT` continues to `2026-12-24` if refreshed, so the panel's common end is limited by the retained cache, not the upstream instrument.

## 4. Integrity checks

- [PASS] scratch_provisioned: scratch provenance report carries TLT/ZN=F/ZT=F and the curve
- [PASS] extension_additive: none of the five extension files exist in data/raw yet: ['ZN-F.parquet', 'ZT-F.parquet', '^FVX.parquet', '^TNX.parquet', '^TYX.parquet']
- [PASS] committed_cache_retained: retained cache files present: ['TLT.parquet', 'ZB-F.parquet']
- [PASS] extended_panel_complete: extended tradable panel and curve: no missing/duplicate/non-positive/non-finite values
- [PASS] extended_folds_pass: 24 business-day folds and 22 session folds (required 10)
- [PASS] extended_inception_before_deadline: common inception 2005-01-03 on/before 2011-10-20
- [PASS] extended_futures_continuous: ZN=F/ZT=F max 1-day move 0.0360
- [PASS] extended_curve_covers: curve 2005-01-03..2026-12-24 covers tradable span
- [PASS] upstream_parity: extended panel matches upstream panel on the overlap (max|diff| 0)
- [PASS] manifest_idempotent: manifest is a pure function of the scratch fetch and committed cache (re-run yields identical hashes)
- [PASS] gate_passed: extended committed-cache panel satisfies the frozen gate
- [PASS] data_unchanged: data/ byte-identical before and after
- [PASS] config_unchanged: config/ byte-identical before and after

## 5. Verdict

**EXTENSION_VERIFIED.** Adding `ZN=F`, `ZT=F` and the curve to the committed cache would make the panel satisfy the frozen gate from 2005-01-03 (24+ business-day folds, 13/13 integrity checks expected). The write step itself is deferred to the post-gate maintenance cycle; this tool does not edit `data/raw`.

## 6. Reproduction and read-only guarantee

```bash
python research/rates_duration_data_gate_fetch.py   # regenerates the scratch fetch outside the repo
python research/rates_duration_cache_extension_001.py   # dry-run, writes nothing under data/ or config/
python -m pytest -q tests/test_rates_duration_cache_extension_001.py
git status --porcelain data/ config/
```

The tool fingerprints every file under `data/` and `config/` before and after the run and fails closed if either tree changes. It never imports `yfinance`.
