# rates_duration data gate -- experiment record (Cycle 954)

**Hypothesis reference:** the `rates_duration` segment of `research/reports/market_opportunity_search_001.md` (long-duration Treasury ETF and 10-year Treasury futures). **This is a data-readiness measurement, not a hypothesis test.**

| Field | Value |
|---|---|
| Segment | `rates_duration` |
| Cycle | 954 |
| Data | Yahoo Finance daily, 2005-01-01 onward, scratch fetch `/tmp/scratchpad/rates_duration_fetch` |
| Price convention | `auto_adjust=False` (split-adjusted, not dividend-adjusted) |
| Universe | TLT, ZN=F, ZT=F, ZB=F, ^FVX, ^TNX, ^TYX, ^IRX |
| Gate design | 10y train / 12m test / 6m step, 21-day purge/embargo, >= 10 folds, common inception <= 2011-10-20 |
| Train/validation/test | not applicable (no backtest) |
| Tradable panel | 2005-01-03 .. 2026-12-24, 5734 business days, 24 business-day folds / 22 session folds |
| Curve panel | 2005-01-03 .. 2026-12-24, 5734 business days, 24 folds |
| Legacy cache panel | 2015-01-02 .. 2026-10-15, 3075 business days, 3 folds (fetch window) |
| Verdict | DATA_READY (upstream) |
| Trials | 1 (the gate measurement) |
| Number of trials / search budget | 1; no parameter search |

**Results (all integrity checks):**

- [PASS] `panel_complete`: 4 price/4 expected, 4 yield/4 expected
- [PASS] `provenance_matches_frames`: every scratch frame's first/last date matches its provenance record
- [PASS] `no_missing_prices`: total missing closes: 0
- [PASS] `no_duplicate_timestamps`: total duplicate timestamps: 0
- [PASS] `no_non_positive_prices`: total non-positive closes: 0
- [PASS] `price_series_continuous`: largest one-day move per price instrument: TLT 0.0752 (2020-03-20); ZN=F 0.0360 (2009-03-18); ZT=F 0.0102 (2023-03-13); ZB=F 0.1039 (2015-03-23); 2008/2009 and 2020 crisis moves are genuine, not discontinuities
- [PASS] `futures_continuous`: ZN=F / ZT=F max 1-day move and >3% jumps: ZN=F 0.0360 (2009-03-18), 1 jump(s) first 2009-03-18; ZT=F 0.0102 (2023-03-13), 0 jump(s) first -; the single ZN=F 2009-03-18 move is the crisis, not a roll
- [PASS] `curve_integrity`: 5Y/10Y/30Y yields: no missing/duplicate/non-finite/out-of-range values
- [PASS] `short_rate_documented`: ^IRX (optional 13-week input, excluded from the curve panel): min -0.1050, max 5.3480, 502 one-day move(s) >25% (first 2008-03-19); the 2008-09-19 0.07 -> 0.92 print is documented and excluded
- [PASS] `cache_overlap_identical`: committed-cache overlap: TLT 5499/5499 identical, max|diff| 0; ZB=F 2964/2964 identical, max|diff| 0
- [PASS] `cache_extension_measured`: upstream-before-cache extension: ZB=F 2005-01-03..2014-12-31 (2512 sessions); TLT's cache starts 2002-07-30, upstream TLT 2005-01-03
- [PASS] `legacy_cache_fetch_window`: committed TLT+ZB-F panel starts 2015-01-02 with 3 business-day folds (< 10): the 2015 fetch window, not upstream history
- [PASS] `data_unchanged`: data/ byte-identical before and after
- [PASS] `config_unchanged`: config/ byte-identical before and after

**Decision discipline:** this record is a data-readiness measurement. It is not a trading verdict and does not promote any candidate. A failed gate is a block, not a rejection; no candidate is pre-registered. The next bounded step is an explicit committed-cache extension, then a re-run of this gate, then pre-registration.

**Reproduction:**

```bash
python research/rates_duration_data_gate_fetch.py
python research/rates_duration_data_gate_001.py
python -m pytest -q tests/test_rates_duration_data_gate_001.py
```
