# Experiment: equity_volatility data gate (Cycle 953)

**Objective:** measure whether the upstream history of the volatility instruments named by `equity_volatility` satisfies the data gate a variance-risk-premium / term-structure-carry rule would need. This is a data-readiness measurement; it publishes no trading verdict and changes no rule, universe, benchmark, cost model or gate.

## Data used

- **Source:** yahoo_finance (the repository's own source, the repository yfinance fetcher), price field `Close`, `auto_adjust=False` -- the same convention as the committed cache.
- **Retrieval date:** 2026-12-25 (UTC). Request window `2000-01-01 .. 2026-12-25`.
- **Universe:** `^VIX`, `VXX`, `VXZ`, `VIXY`, `UVXY`; the mechanism panel is `VXX` + `VXZ`.
- **Frequency:** daily. **Location:** the scratch directory `/tmp/scratchpad/volatility_fetch` only; the committed cache is not rewritten.

| Symbol | Role | Rows | First | Last |
|---|---|---|---|---|
| `^VIX` | VIX index (not tradable) | 6789 | 2000-01-03 | 2026-12-24 |
| `VXX` | VIX short-term futures ETN | 2242 | 2018-01-25 | 2026-12-24 |
| `VXZ` | VIX mid-term futures ETN | 2242 | 2018-01-25 | 2026-12-24 |
| `VIXY` | 2x VIX short-term futures ETF (long-vol) | 4018 | 2011-01-04 | 2026-12-24 |
| `UVXY` | 3x VIX short-term futures ETF (long-vol) | 3829 | 2011-10-04 | 2026-12-24 |

**Point-in-time treatment:** the panel is the instrument's own history as the source publishes it; no constituent membership is involved and no series is back-filled. The panel is only usable point-in-time once it is committed: until then it is a measurement of what the source holds.

## Configuration

- **Walk-forward design (frozen):** 10y train / 12m test / 6m step, 21-day purge, 21-day embargo, identical to the incumbent's `WF_*` constants and to `src/evaluation/walkforward.py`.
- **Gate (frozen):** at least 10 folds, i.e. 3906 business days, i.e. a common inception on or before 2011-10-20. Applied to the tradable two-maturity curve `VXX+VXZ`.
- **Cost model:** not used -- this measurement runs no backtest.
- **Parameters varied:** none. One panel, one design, one measurement.

## Results

| Quantity | Value |
|---|---|
| Curve common inception | **2018-01-25** |
| Curve common end | 2026-12-24 |
| Curve business days | 2326 |
| Curve business days required for 10 folds | 3906 |
| Curve folds (business-day calendar) | **0** |
| Curve folds (traded-session calendar) | **0** |
| Gate | **BLOCKED** |

The curve panel's common inception is 2018-01-25, after the 2011-10-20 deadline, and it supports 0 folds against the 10 required. The gate therefore fails. `VIXY`/`UVXY` (2011) reach more folds as single instruments but are leveraged long-vol ETNs, not a curve, and shorting them requires borrow absent from the cost model; `^VIX` is not tradable.

## Number of trials

**1.** This is a measurement of a data gate, not a search: no configuration was tried, no parameter was tuned and no backtest was run. The segment has no pre-registered candidate with a trial count; none is created here.

## Reproduction

```bash
python research/equity_volatility_data_gate_fetch.py
python research/equity_volatility_data_gate_001.py
python -m pytest -q tests/test_equity_volatility_data_gate_001.py
git status --porcelain data/ config/
```

## Decision

**Data readiness: the gate BLOCKS the segment.** The accessible upstream history does not supply a tradable two-maturity VIX curve with a common inception before 2011-10-20: `VXX`/`VXZ` incept at 2018-01-25 and support 0 folds against the 10 required. The segment remains **Blocked by data/infrastructure**, not rejected; no trading verdict is published and no candidate is promoted. The missing evidence is a two-maturity VIX futures curve with older history (e.g. CBOE futures settlement/continuous data), which is a data/infrastructure task, not a re-fetch of the same Yahoo symbols.
