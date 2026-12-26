# Hypothesis: Duration switch timed by the Treasury curve slope (`rates_duration_001`)

## Version History

- v001 (`rates_duration_001`, 2026-12-25): Initial pre-registered hypothesis.
  Parent: the Cycle 947 evidence-based market-opportunity search scored the
  `rates_duration` segment 18/35 and disposed it as CLOSED / REJECTED-BLOCKED
  (`research/reports/market_opportunity_search_001.md` section 6) because the
  committed cache then held no 10-year note future and no yield curve, and the
  documented bond-pricing mechanisms need a macro series (yield level, curve
  slope) the cache lacked. That data block is now resolved: the committed cache
  carries `ZN=F`, `ZT=F` and the 5Y/10Y/30Y curve with a common inception of
  2005-01-03 satisfying the frozen 10y/12m/6m data gate (24 business-day /
  22 session folds, 13/13 integrity checks PASS). This pre-registration
  revisits the segment solely because that data condition changed; the rule
  below is frozen BEFORE any walk-forward evaluation of this candidate is
  executed -- no `rates_duration_001` out-of-sample evaluation exists in this
  repository at the time of this freeze. Code revision at freeze: current
  working tree.

- v002 (`rates_duration_001`, 2026-12-26): Status correction of record after
  the Cycle 955 evaluation (`research/experiments/rates_duration_001_evaluation.md`,
  commit 14f3b2f). The frozen pre-registration was executed on the committed
  cache with the fetcher never called and nothing written under `data/` or
  `config/`; the frozen rule, gates, cost model, universe and Sharpe convention
  are unchanged. Cycle 955 results: mean fold OOS Sharpe -0.204381, positive
  fold rate 0.416667, pooled OOS trades 32, pooled OOS Sharpe -0.253787,
  mean benchmark-relative excess ~0.000070/yr with 95% CI
  [-0.000036, 0.000172] (excludes zero), gross capture 0.00229331 per unit
  against the 0.000300/unit hurdle (PASS), and DSR 0.023829 (probability
  0.509506) for the single declared trial. The expense-ratio sensitivity
  (TLT 0.15%/yr) leaves the verdict unchanged. Falsification conditions
  firing: wf_mean_oos_sharpe, benchmark_relative_excess_ci and
  fold_or_trade_gate; gross_capture_below_cost_hurdle does not fire. Label
  remains **Rejected/Failed**; no promotion; no variant opened. This entry
  records the committed evaluation verdict and does not re-run, re-tune or
  re-pre-register the candidate.

**Status: evaluated 2026-12-26 (Cycle 955). Rejected/Failed** on
wf_mean_oos_sharpe, benchmark_relative_excess_ci and fold_or_trade_gate.
No promotion; no variant opened. The declared prior is weak (the segment scored
2/5 on mechanism and 2/5 on net edge); this is a small, stable, understandable
rule, not a spectacular claim.

---

## Mechanism Description

A term-spread timed duration switch. The documented term-structure premise is
that the slope of the yield curve compensates investors for duration risk: a
steep curve (long yield above short yield) implies a positive term premium and
forward-looking non-negative excess returns for long duration, while a flat or
inverted curve implies little or no term premium and poor risk/reward for long
duration. The rule times long-duration exposure off the curve slope rather than
off price momentum.

Each month-end session `t`, form the curve slope `^TNX - ^FVX` (10-year minus
5-year Treasury constant-maturity yield) and compare it with its own trailing
252-session median (skipping the most recent 21 sessions to avoid lookback into
the formation month).

- Steep regime (slope strictly above its trailing median): 100% long duration,
  split 50% `TLT` / 50% `ZN=F` (the two long-duration legs); `ZT=F` at 0.
- Flat/inverted regime (slope at or below its trailing median): 100% short
  duration, i.e. 100% `ZT=F` (the two-year, low-duration leg); `TLT` and
  `ZN=F` at 0.

Weights formed at `t` are effective at `t+1` (1-session lag); the book is
rebalanced monthly at month-end and is never leveraged. There is no stop-loss,
no take-profit, and no cash leg within a regime (the book is fully allocated
within the chosen duration).

**This mechanism is distinct from every closed line in CLOSED_FAMILIES:**
- not `pairs_001` (short-leg market-neutral; borrow liability) -- no short leg,
  no borrow, no market-neutral funding;
- not `commoditytrend_001` / `tsmomentum_001` (absolute time-series momentum on
  price) -- the decision is the curve slope, not any instrument's own price
  trend;
- not `csmomentum_001` / `sectorrotation_001` / `sectorrotation_002`
  (cross-sectional ranking over equity ETFs) -- there is no ranked
  cross-section and the instruments are Treasuries, not equity sectors;
- not `riskparity_001` (volatility target / risk balance);
- not calendar/rebalancing effects -- month-end is the neutral execution
  convention, not the mechanism;
- not overnight session capture;
- not macro-regime overlay -- the curve slope is a single observable series, not
  a regime classifier;
- not crypto perpetual funding carry;
- not microcap momentum;
- not `futuresbasis_001` / `futuresbasis_002` (futures roll yield) -- the roll
  yield is not observable from the committed cache and is not used here.

**Overlap disclosed rather than hidden:** `TLT` sits inside the incumbent and
`csmomentum_001` books, so the long-duration leg is not new exposure; the new
element is timing that exposure off the curve slope plus the `ZN=F`/`ZT=F`
duration legs, which were not previously evaluated as a duration switch.

## Expected Direction and Magnitude

Modest positive benchmark-relative net excess concentrated in steep-curve
regimes, offset by cash/short-duration defensive periods in flat regimes.
Declared prior: weak -- the market-opportunity search scored this segment 2/5
on mechanism and 2/5 on net edge, so the expected net Sharpe is below the 0.9
promotion floor and the result should be treated as exploratory. Magnitude
expectation: small, stable, understandable; not spectacular.

## Holding Horizon

Monthly rebalance (month-end decision, 1-session lag); positions held roughly
one month between rebalances. Walk-forward test folds are 10y train / 12m test
/ 6m step with 21-day purge and embargo.

## Asset Universe

Tradeables: `TLT` (iShares 20+ Year Treasury Bond ETF, long duration),
`ZN=F` (CME 10-Year T-Note future, continuous front-month), `ZT=F` (CME
2-Year T-Note future, continuous). Curve inputs (not traded): `^FVX` (5-year
yield), `^TNX` (10-year yield), `^TYX` (30-year yield). The universe is fixed
at three tradeables plus three curve inputs; no post-result expansion. Cache
files: `TLT.parquet`, `ZN-F.parquet` (`ZN=F`), `ZT-F.parquet` (`ZT=F`),
`^FVX.parquet`, `^TNX.parquet`, `^TYX.parquet` (Yahoo `=` stored as `-` in
cache filenames).

## Features and Data Sources

- Feature: curve slope `^TNX - ^FVX` at each month-end session `t`, compared
  with its trailing 252-session median skipping the most recent 21 sessions.
- Data source: committed parquet cache `data/raw/` (daily Close, UTC).
  Read-only under `data/` and `config/`; no fetcher call in this pre-registration.
- Common panel: common inception 2005-01-03, common end 2026-11-10 (limited by
  the retained committed `TLT` cache), 5702 business days (required 3906), 24
  business-day folds / 22 session folds (required 10), 0 missing closes, 0
  duplicate timestamps, 0 non-positive closes across the tradable prices.
- Curve integrity: 5Y/10Y/30Y yields cover the tradable span; no missing,
  duplicate, non-finite or out-of-range values.

## Entry/Exit Rules

- Entry (month-end t): in the steep regime hold 50% `TLT` + 50% `ZN=F`;
  in the flat/inverted regime hold 100% `ZT=F`. Effective t+1 (1-session lag).
- Exit: close/adjust the position at the next month-end decision; no stop-loss,
  no take-profit, no cash leg within a regime.

## Benchmark

1/3 buy-and-hold of `TLT`, `ZN=F` and `ZT=F` over the same performance window.

## Known Confounders

- `TLT`'s embedded fund expense ratio (published ~0.15 %/yr band, not in the
  cache); reported as a sensitivity band beside the primary net figure.
- Futures roll yield / roll costs for `ZN=F` and `ZT=F` are not observable from
  the committed cache (roll prices unobservable); declared BLOCKED, disclosed as
  a confound, not assumed away.
- No quoted bid-ask spread, market impact, latency, borrow or margin terms in
  the committed cost model; all BLOCKED.
- The curve-slope -> forward bond-return relation is documented but weak and
  regime-dependent; the declared prior is weak.
- `TLT` is shared exposure with the incumbent and `csmomentum_001` books, not
  new beta.
- The screen/search result that motivated this segment is in-sample and
  non-selective; the out-of-sample walk-forward is the controlling test.

## Cost Model Assumptions

3.0 bp per unit of weight change (1.0 bp commission + 2.0 bp slippage), the
repository's committed model from `src/backtest/engine.py` and
`config/settings.yaml`; risk-free rate 2.0% annual. The duration switch trades
infrequently (regime changes are rare), so realised turnover and cost drag are
expected to be small. Expense ratios, spreads, impact, borrow, latency, margin
and futures roll are excluded from the primary model and disclosed as blocked
bands; no cost component is assumed away silently.

## Promotion Gates

All must hold on the frozen walk-forward evaluation:
1. Walk-forward mean OOS Sharpe >= 0.9.
2. Positive fold rate >= 0.5.
3. Pooled OOS trades > 100.
4. Benchmark-relative net excess moving-block bootstrap 95% CI (block 4,
   2,000 draws, seed 20240101) excludes zero.
5. Measured gross capture >= measured cost hurdle (3.0 bp/unit).

## Falsification Conditions

The candidate is Rejected/Failed if any promotion gate fails, equivalently if
any falsification condition fires:
- wf_mean_oos_sharpe: mean OOS Sharpe < 0.9.
- benchmark_relative_excess_ci: bootstrap 95% CI includes zero.
- fold_or_trade_gate: positive fold rate < 0.5 or pooled OOS trades <= 100.
- gross_capture_below_cost_hurdle: measured gross capture below cost hurdle.
- expense_ratio_band: verdict must survive the declared TLT expense-ratio band.
