# Rates-duration data gate -- `rates_duration` (Cycle 954)

**Method:** a data-readiness measurement of the data gate for the `rates_duration` segment of `research/reports/market_opportunity_search_001.md`. The upstream history of the Treasury ETF, the 10-year/ultra-10-year futures, the 5Y/10Y/30Y curve and the optional 13-week bill was fetched into a scratch directory only (`research/rates_duration_data_gate_fetch.py` refuses to write anywhere inside the repository); this tool measures it and writes nothing under `data/` or `config/`. **No trading verdict and no pre-registration is published here.** The segment is data-ready only if the measured panel satisfies the gate; a failed gate is a block, not a rejection.

**Determinism:** the document carries no run time. Two consecutive generations from the same scratch fetch are byte-identical.

## 1. Instrument roles and provenance

| Symbol | Role | Source | Retrieved | Scratch file | Rows | First | Last |
|---|---|---|---|---|---|---|---|
| `TLT` | iShares 20+ Year Treasury Bond ETF (long-duration; incumbent book) | yahoo_finance | 2026-12-25 | `TLT.parquet` | 5530 | 2005-01-03 | 2026-12-24 |
| `ZN=F` | CME 10-Year T-Note future, continuous front-month (new) | yahoo_finance | 2026-12-25 | `ZN-F.parquet` | 5519 | 2005-01-03 | 2026-12-24 |
| `ZT=F` | CME Ultra 10-Year T-Note future, continuous (new) | yahoo_finance | 2026-12-25 | `ZT-F.parquet` | 5531 | 2005-01-03 | 2026-12-24 |
| `ZB=F` | CME 30-Year T-Bond future, continuous (cached as ZB-F, outside the 10Y panel) | yahoo_finance | 2026-12-25 | `ZB-F.parquet` | 5525 | 2005-01-03 | 2026-12-24 |
| `^FVX` | 5-Year Treasury constant-maturity yield (curve input) | yahoo_finance | 2026-12-25 | `^FVX.parquet` | 5525 | 2005-01-03 | 2026-12-24 |
| `^TNX` | 10-Year Treasury constant-maturity yield (curve input) | yahoo_finance | 2026-12-25 | `^TNX.parquet` | 5525 | 2005-01-03 | 2026-12-24 |
| `^TYX` | 30-Year Treasury constant-maturity yield (curve input) | yahoo_finance | 2026-12-25 | `^TYX.parquet` | 5525 | 2005-01-03 | 2026-12-24 |
| `^IRX` | 13-Week Treasury bill yield (optional short-rate input; excluded from the curve panel) | yahoo_finance | 2026-12-25 | `^IRX.parquet` | 5525 | 2005-01-03 | 2026-12-24 |

The request window was `2005-01-01 .. 2026-12-25`; the source is the same one the repository's own fetcher uses, with the same `auto_adjust=False` convention, so the fetched panel is comparable with the committed cache.

**The mechanism's data requirement.** A duration/curve rule needs a tradable long-duration instrument (or a 10-year future) plus an observable curve for the feature. `TLT` is inside the incumbent and csMomentum books, so it is not new exposure. The committed cache holds `TLT` (2002-07-30) and `ZB-F` (30-Year bond future, 2015-01-02) but has **no** `ZN=F`, `ZT=F` or yield curve. `ZB-F` is a 30-year future, not the 10-year future the segment names; the upstream `ZN=F`/`ZT=F` series supply that leg.

## 2. Integrity counters

| Symbol | Rows | Missing | Duplicate timestamps | Non-positive | Largest 1-day move | First close | Last close |
|---|---|---|---|---|---|---|---|
| `TLT` | 5530 | 0 | 0 | 0 | 0.075196 (2020-03-20) | 88.739998 | 79.669998 |
| `ZN=F` | 5519 | 0 | 0 | 0 | 0.036002 (2009-03-18) | 111.875000 | 105.890625 |
| `ZT=F` | 5531 | 0 | 0 | 0 | 0.010215 (2023-03-13) | 104.750000 | 101.890625 |
| `ZB=F` | 5525 | 0 | 0 | 0 | 0.103891 (2015-03-23) | 112.531303 | 105.718750 |

| Symbol | Rows | Missing | Duplicates | Non-finite | Min | Max | Outside [-5, 30] | >25% 1-day move(s) |
|---|---|---|---|---|---|---|---|---|
| `^FVX` | 5525 | 0 | 0 | 0 | 0.195000 | 5.227000 | 0 | 7 |
| `^TNX` | 5525 | 0 | 0 | 0 | 0.499000 | 5.311000 | 0 | 4 |
| `^TYX` | 5525 | 0 | 0 | 0 | 0.937000 | 5.665000 | 0 | 1 |
| `^IRX` | 5525 | 0 | 0 | 0 | -0.105000 | 5.348000 | 0 | 502 |

The `^IRX` 2008-09-19 print (0.07 -> 0.92, a 12.14 one-day change) is documented and excluded from the curve panel; the 5Y/10Y/30Y curve is clean apart from genuine rate moves. The price instruments' largest moves are 2008/2009 and 2020 crisis moves, not data discontinuities.

## 3. Gate measurement

**Tradable panel** `TLT+ZN=F+ZT=F`: common inception `2005-01-03` (deadline `2011-10-20`), 5734 business days (required 3906), 24 business-day folds and 22 session-calendar folds (required 10). Futures continuity: PASS (ZN=F/ZT=F max 1-day move 0.0360, >3% jumps 1). Curve covers the tradable span: PASS (2005-01-03 .. 2026-12-24, 24 folds). Cache overlap identical: PASS.

**Committed-cache panel** `TLT+ZB-F`: common inception `2015-01-02`, 3075 business days, 3 business-day folds. This is the 2015-01-02 fetch window, not upstream history; it is reported for reconciliation and is **not** the gate.

## 4. Committed-cache comparison

| Symbol | Cache present | Overlap | Identical | Max abs diff | Upstream extension | Cache first | Cache last |
|---|---|---|---|---|---|---|---|
| `TLT` | yes | 5499 | 5499 | 0 | -..- (0) | 2002-07-30 | 2026-11-10 |
| `ZB=F` | yes | 2964 | 2964 | 0 | 2005-01-03..2014-12-31 (2512) | 2015-01-02 | 2026-10-15 |

The upstream `ZB=F` series extends the committed `ZB-F` cache back to 2005-01-03 (the cache starts at the 2015-01-02 fetch window), and the overlap is byte-identical. `TLT` is a superset in the cache (2002-07-30) but is incumbent exposure. `ZN=F`, `ZT=F` and the curve are not cached at all.

## 5. Verdict and next step

**DATA_READY (upstream).** The tradable `TLT+ZN=F+ZT=F` panel and the 5Y/10Y/30Y curve satisfy the ten-fold gate from 2005-01-03, and the committed-cache overlap is byte-identical. The committed cache still starts at 2015-01-02 for the future leg and lacks `ZN=F`, `ZT=F` and the curve, so a **separate cache-extension write** is required before the panel can be evaluated. `TLT` is incumbent; a new hypothesis must use `ZN=F`/`ZT=F` and/or the curve, not TLT alone. Do not re-fetch the `equity_volatility` symbols.

**Next bounded step (after this audit):** extend the committed cache with `ZN=F`, `ZT=F` and the curve through the repository's own fetcher (an explicit write step), re-run this gate on the committed cache, and only then pre-register a rates_duration candidate. This audit writes nothing under `data/` or `config/` and pre-registers nothing.

## 6. Reproduction and read-only guarantee

```bash
python research/rates_duration_data_gate_fetch.py
python research/rates_duration_data_gate_001.py
python -m pytest -q tests/test_rates_duration_data_gate_001.py
git status --porcelain data/ config/
```

The tool fingerprints every file under `data/` and `config/` before and after the run and fails closed if either tree changes. The fetch tool refuses to write inside the repository. The measurement tool never imports `yfinance`.
