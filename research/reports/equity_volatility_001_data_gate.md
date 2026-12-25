# Equity volatility data gate -- `equity_volatility` (Cycle 953)

**Method:** a data-readiness measurement of the data gate for the `equity_volatility` segment of `research/reports/market_opportunity_search_001.md`. The upstream history of the VIX index and the VIX ETN pair was fetched into a scratch directory only (`research/equity_volatility_data_gate_fetch.py` refuses to write anywhere inside the repository); this tool measures it and writes nothing under `data/` or `config/`. **No trading verdict is published here** -- the segment stays *Blocked by data/infrastructure* unless the measured panel satisfies the gate, and a failed gate is a block, not a rejection.

**Determinism:** the document carries no run time. Two consecutive generations from the same scratch fetch are byte-identical.

## 1. Instrument roles and provenance

| Symbol | Role | Source | Retrieved | Price field | Rows | First | Last |
|---|---|---|---|---|---|---|---|
| `^VIX` | CBOE VIX index (not tradable; median volume 0 in the cache) | yahoo_finance | 2026-12-25 | Close | 6789 | 2000-01-03 | 2026-12-24 |
| `VXX` | iPath Series B VIX Short-Term Futures ETN (front-term) | yahoo_finance | 2026-12-25 | Close | 2242 | 2018-01-25 | 2026-12-24 |
| `VXZ` | iPath Series B VIX Mid-Term Futures ETN (mid-term) | yahoo_finance | 2026-12-25 | Close | 2242 | 2018-01-25 | 2026-12-24 |
| `VIXY` | ProShares VIX Short-Term Futures ETF (2x leveraged, long-vol) | yahoo_finance | 2026-12-25 | Close | 4018 | 2011-01-04 | 2026-12-24 |
| `UVXY` | ProShares Ultra VIX Short-Term Futures ETF (3x, long-vol) | yahoo_finance | 2026-12-25 | Close | 3829 | 2011-10-04 | 2026-12-24 |

The request window was `2000-01-01 .. 2026-12-25`; the source is the same one the repository's own fetcher uses, with the same `auto_adjust=False` convention, so the fetched panel is comparable with the committed cache.

**The mechanism's data requirement.** The variance risk premium and the volatility term-structure carry need a *sold* volatility instrument and, for a curve/roll rule, at least two observable maturities. The only tradable two-maturity pair in the fetched set is `VXX`/`VXZ`. `VIXY`/`UVXY` are leveraged *long-vol* ETNs: they are not a curve and shorting them requires borrow, which the repository's cost model does not contain. `^VIX` is an index with zero median volume, not a tradable instrument.

## 2. Integrity counters

| Symbol | Rows | Close rows | Missing | Duplicate timestamps | Non-positive | Largest 1-day move | First close | Last close |
|---|---|---|---|---|---|---|---|---|
| `^VIX` | 6789 | 6789 | 0 | 0 | 0 | 1.1560 (2018-02-05) | 24.2100 | 14.8200 |
| `VXX` | 2242 | 2242 | 0 | 0 | 0 | 0.3922 (2024-08-05) | 1770.2400 | 18.3300 |
| `VXZ` | 2242 | 2242 | 0 | 0 | 0 | 0.2289 (2018-02-14) | 67.8000 | 47.3350 |
| `VIXY` | 4018 | 4018 | 0 | 0 | 0 | 0.4305 (2024-08-05) | 633840.0000 | 17.5100 |
| `UVXY` | 3829 | 3829 | 0 | 0 | 0 | 0.6621 (2018-02-05) | 514500001792.0000 | 16.6400 |

No missing price, no duplicate timestamp and no non-positive close in any of the five files. The largest one-day moves are the genuine 2018-02-05 Volmageddon event (^VIX +115.6 %, UVXY -66.2 %) and the 2024-08-05 volatility spike (VXX +39.2 %, VIXY +43.1 %); no move above 150 % and no split-like discontinuity is present, so the upstream panel is continuous.

## 3. Agreement with the committed cache

| Symbol | Cached range | Upstream range | Overlap sessions | Identical closes | Max abs. difference | Sessions before the cached start |
|---|---|---|---|---|---|---|
| `^VIX` | 1993-01-04 .. 2026-11-10 | - .. - | 6757 | 6757 | 0.000000000 | 0 |
| `VXX` | - .. - | - .. - | 0 | 0 | - | 0 |
| `VXZ` | - .. - | - .. - | 0 | 0 | - | 0 |
| `VIXY` | - .. - | - .. - | 0 | 0 | - | 0 |
| `UVXY` | - .. - | - .. - | 0 | 0 | - | 0 |

`^VIX` is the only instrument present in the committed cache. On every overlapping session the upstream and cached closes are identical, so the upstream index agrees with the cache rather than contradicting it. The fetch window starts 2000-01-01, so it does not extend the cache back to its 1993-01-04 inception; the cache remains the longer series for the index. The other four instruments are not cached; their absence is the segment's data gap.

## 4. The mechanism panel and the data gate

The gate is the repository's commodity data-gate standard frozen in `config/commoditytrend_001.yaml`: the frozen **10y train / 12m test / 6m step** design with a 21-day purge must support at least **10 folds**, which needs `2520 + 252 + (folds-1)*126` = **3906 business days**, i.e. a common inception on or before **2011-10-20**.

### 4.1 The tradable two-maturity curve (`VXX` + `VXZ`)

| Quantity | Value |
|---|---|
| Common inception | **2018-01-25** |
| Common end | 2026-12-24 |
| Business days available | 2326 |
| Business days required for 10 folds | 3906 |
| Common-inception deadline | 2011-10-20 |
| Folds on the business-day calendar | **0** |
| Folds on the traded-session calendar | **0** |
| Folds required | 10 |
| **Gate verdict** | **BLOCKED** (the segment's data block is not lifted as far as data readiness is concerned) |

### 4.2 The folds the frozen design produces on the curve panel

| Fold | Train (business-day calendar) | Test | Train (session calendar) | Test |
|---|---|---|---|---|
| - | - | - | - | - |

The curve panel supports **0 folds** on the business-day calendar and **0** on the traded-session calendar, against the **10** the gate requires. The panel is shorter than the 10y train window alone, so it cannot form even one fold of the frozen design.

### 4.3 Context: each tradable instrument on its own

| Symbol | Common inception | Business days | Folds (business-day) | Folds (session) |
|---|---|---|---|---|
| `VXX` | 2018-01-25 | 2326 | 0 | 0 |
| `VXZ` | 2018-01-25 | 2326 | 0 | 0 |
| `VIXY` | 2011-01-04 | 4168 | 12 | 10 |
| `UVXY` | 2011-10-04 | 3973 | 10 | 9 |
| `^VIX` | 2000-01-03 | 7039 | 34 | 32 |

The longest-history tradable single instrument (`VIXY`) reaches **12 folds** on its own, but it is a leveraged long-vol ETN, not the two-maturity curve the mechanism requires, and it is not the `VXX`/`VXZ` pair. `^VIX` is an index and is not tradable. Single-instrument history does not convert into a curve measurement.

## 5. What this does and does not change

- **No trading verdict is published.** The gate is a *block*, not a verdict: the segment's falsification conditions (walk-forward Sharpe, benchmark-relative excess CI, cost hurdle, fold/trade gate, post-2010 sub-period) are untouched and unmeasured here.
- **The committed cache is untouched.** `data/` and `config/` are byte-identical before and after the run; the fetched panel exists only in the scratch directory. Committing it is a separate, explicit step.
- **The prior evidence is unchanged.** The `equity_volatility` segment remains BLOCKED: the committed cache holds the `^VIX` index (median volume 0) and no tradable volatility instrument. The upstream fetch confirms that the accessible ETN history does not supply the two-maturity curve either: `VXX`/`VXZ` incept at 2018-01-25 and support 0 folds against the 10 required.
- **The next step is not a re-fetch of the same symbols.** If the segment is ever revived, the missing evidence is a *two-maturity VIX futures curve* with history before 2011-10-20 (for example CBOE VIX futures settlement/continuous data), or a different segment with data that is actually available. The same five Yahoo symbols have now been measured and must not be re-fetched as a new candidate.

## 6. Internal checks

| Check | Result | Detail |
|---|---|---|
| `panel_complete` | PASS | 5/5 instruments measured |
| `no_missing_prices` | PASS | total missing prices: 0 |
| `no_duplicate_timestamps` | PASS | total duplicate timestamps: 0 |
| `no_non_positive_prices` | PASS | total non-positive closes: 0 |
| `price_series_continuous` | PASS | largest one-day move per instrument: ^VIX 1.1560 (2018-02-05), VXX 0.3922 (2024-08-05), VXZ 0.2289 (2018-02-14), VIXY 0.4305 (2024-08-05), UVXY 0.6621 (2018-02-05); the 2018-02-05 Volmageddon moves (^VIX +115.6 %, UVXY -66.2 %) are genuine market events, not data discontinuities |
| `vix_index_cache_identical_on_overlap` | PASS | ^VIX 6757/6757 identical on overlap (cache 1993-01-04 .. 2026-11-10) |
| `curve_panel_complete` | PASS | 2/2 curve instruments measured |
| `gate_folds_business_day_calendar` | FAIL | 0 folds on the business-day calendar (required 10) |
| `gate_folds_session_calendar` | FAIL | 0 folds on the traded-session calendar (required 10) |
| `gate_common_inception` | FAIL | common inception 2018-01-25 (deadline 2011-10-20) |
| `gate_business_days` | FAIL | 2326 business days available, 3906 required for 10 folds |
| `data_unchanged` | PASS | every file under data/ is byte-identical after the run |
| `config_unchanged` | PASS | every file under config/ is byte-identical after the run |

## 7. Reproduction

```bash
python research/equity_volatility_data_gate_fetch.py
python research/equity_volatility_data_gate_001.py
python -m pytest -q tests/test_equity_volatility_data_gate_001.py
git status --porcelain data/ config/
```
