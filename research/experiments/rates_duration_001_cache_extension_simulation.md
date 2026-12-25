# rates_duration committed-cache extension -- experiment record (Cycle 954)

**Hypothesis reference:** the `rates_duration` segment of `research/reports/market_opportunity_search_001.md`. **This is a data-readiness dry-run, not a hypothesis test and not a pre-registration.**

| Field | Value |
|---|---|
| Segment | rates_duration |
| Cycle | 954 |
| Upstream panel verdict | DATA_READY (Cycle 954 data gate) |
| Extended panel gate passed | True |
| Verdict | EXTENSION_VERIFIED |
| Extended panel common inception | 2005-01-03 |
| Extended panel common end | 2026-11-10 |
| Extended panel business days | 5702 |
| Extended panel folds (business day / session) | 24 / 22 |
| Files to add (additive) | ZN-F.parquet, ZT-F.parquet, ^FVX.parquet, ^TNX.parquet, ^TYX.parquet |
| Files retained (unmodified) | TLT.parquet, ZB-F.parquet |
| data/ modified | False |
| config/ modified | False |

**Decision discipline:** this record is a data-readiness dry-run. It is not a trading verdict and does not pre-register any candidate. The committed-cache extension write is a separate step deferred to the post-gate maintenance cycle.

**Reproduction:**
```bash
python research/rates_duration_cache_extension_001.py --no-report
python -m pytest -q tests/test_rates_duration_cache_extension_001.py
git status --porcelain data/ config/
```
