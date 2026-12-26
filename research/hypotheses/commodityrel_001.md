# Hypothesis: Gold vs Broad Commodities Relative Value (`commodityrel_001`)

## Version History

- v001 (`commodityrel_001`, 2026-12-25): Initial pre-registered hypothesis
  for the Cycle 952 post-gate research slot. Parent: Cycle 951 feasibility
  screen (`research/commodity_relative_value_screen_001.py`, screen OVERALL
  PASS; net benchmark-relative excess +1.264097 %/yr, net Sharpe 0.296158,
  30 switches, turnover 2.916104 units/yr, corrected cost drag 0.087483 %/yr).
  The screen is exploratory only (in-sample, full-sample, no folds, no
  multiple-testing control) and did NOT pre-register this candidate. Every
  pre-registered value here comes from the committed screen and the committed
  cache; no number is fitted to satisfy this freeze. Code revision at freeze:
  current working tree. **Pre-registered BEFORE any walk-forward evaluation
  of this candidate is executed** -- no `commodityrel_001` out-of-sample
  evaluation exists in this repository at the time of this freeze.

- v002 (`commodityrel_001`, 2026-12-26): Correction of record after the
  Cycle 952 evaluation. The committed evaluator divided
  `get_cost_params()` decimal return-unit costs by 10000 a second time
  (understating the 3.0 bp/unit drag by 10000x; the record showed
  0.000009%/yr instead of 0.0874831%/yr) and its capture helper called
  `float()` on a per-asset DataFrame (crash) and compared a self-canceling
  held-minus-benchmark difference to a return-unit hurdle (nan). The corrected
  evaluator uses 3.0 bp/unit, measures capture as the held-minus-benchmark
  252-session return divided by annualized relative-spread volatility, and
  compares that dimensionless capture to the dimensionless cost hurdle
  (cost drag / relative-spread volatility). The corrected Cycle 952 run gives
  mean OOS Sharpe 0.582490, positive fold rate 0.619048, pooled OOS trades 21,
  mean benchmark-relative excess 1.354825%/yr, 95% CI [-0.000104, 0.000249],
  cost drag 0.0874831%/yr, relative-spread volatility 0.204798, gross capture
  median 0.459105 (236 observations), and dimensionless cost hurdle
  0.004272. Falsification conditions firing: wf_mean_oos_sharpe,
  benchmark_relative_excess_ci, fold_or_trade_gate;
  gross_capture_below_cost_hurdle no longer fires. Label remains
  **Rejected/Failed**; no promotion; no variant opened. Frozen pre-registration
  values and gates are unchanged; only the evaluator's cost-unit conversion and
  the capture/hurdle implementation are corrected, and the label is unchanged.

**Status: evaluated 2026-12-26 (Cycle 952). Rejected/Failed** on
wf_mean_oos_sharpe, benchmark_relative_excess_ci and fold_or_trade_gate.
No promotion; no variant opened.

---

## Mechanism Description

A cross-asset relative-value edge between gold (GLD) and broad commodities
(DBC): each month-end, form each instrument's trailing 252-session total
return skipping the most recent 21 sessions, hold 100% of the book in the
instrument with the higher return (effective the next session), and stay
invested in one of the two instruments at all times after the warm-up. The
mechanism pays for relative strength persistence between the two asset
classes while avoiding short selling, borrow, and market-neutral funding.

**This mechanism is distinct from every closed line in CLOSED_FAMILIES:**
- not `pairs_001` (short-leg market-neutral pairs; borrow liability and
  market-neutral funding) -- here there is no short leg, no borrow, and no
  market-neutral funding;
- not `commoditytrend_001` (absolute time-series momentum over four commodity
  ETFs; each instrument's own trend decides whether it is held) -- here the
  decision is the *difference* between the two instruments' trailing returns,
  not either instrument's own trend;
- not `csmomentum_001` / `sectorrotation_001` / `sectorrotation_002`
  (cross-sectional momentum ranking over equity ETFs; rejected) -- here there
  is a pairwise relative comparison, not a ranked cross-section, and the
  instruments are a precious metal and a broad commodity index, not equity
  sectors;
- not `riskparity_001` (volatility target / risk balance);
- not calendar/rebalancing effects -- the month-end schedule is the
  repository's neutral execution convention, not the mechanism;
- not overnight session capture;
- not macro regime overlay;
- not crypto perpetual funding carry;
- not microcap momentum.

**Overlap disclosed rather than hidden:** both instruments sit inside the
rejected `csmomentum_001` 18-ETF book, and DBC's embedded roll yield is not
measurable from the committed cache. These are limitations of the exposure,
not a claim of new beta.

## Expected Direction and Magnitude

Positive benchmark-relative net excess (the screen measured +1.264097 %/yr
net against the 50/50 GLD/DBC benchmark after the repository's 3.0 bp/unit
cost model), with net Sharpe below the 0.9 promotion floor (0.296158) on the
screen's in-sample full-sample measurement. Magnitude expectation: small,
stable, understandable; not spectacular.

## Holding Horizon

Monthly rebalance (month-end decision, 1-session lag); positions held roughly
one month between rebalances. Walk-forward test folds are 10y train / 12m
test / 6m step with 21-day purge and embargo.

## Asset Universe

GLD (gold) and DBC (broad commodity index). Fixed at two assets; no
post-result expansion.

## Features and Data Sources

- Feature: each instrument's trailing 252-session total return, skipping the
  most recent 21 sessions, formed at each month-end session.
- Data source: committed parquet cache `data/raw/GLD.parquet` and
  `data/raw/DBC.parquet` (daily Close, UTC). No fetcher call; read-only
  under `data/` and `config/`.
- Common panel: 5201 sessions, 2006-02-06 -> 2026-10-08; 0 NaN closes, 0
  duplicate timestamps, 0 non-positive closes.
- Cost model: 3.0 bp per unit of weight change (1.0 bp commission + 2.0 bp
  slippage); risk-free rate 2.0% annual.

## Entry/Exit Rules

- Entry (month-end t): hold 100% in GLD if GLD's signal > DBC's signal,
  else hold 100% in DBC. Effective t+1 (1-session lag).
- Exit: close the position at the next month-end decision; no stop-loss, no
  take-profit, no cash leg after warm-up.

## Benchmark

50/50 buy-and-hold of GLD and DBC over the same performance window.

## Known Confounders

- DBC's embedded roll yield (time-varying, not observable from the cache);
  absorbed on average by the benchmark holding the same instrument, but its
  time variation is not corrected.
- Embedded fund expense ratios (0.40-0.85 %/yr band, published, not in the
  cache); reported as a sensitivity band beside the primary net figure.
- No quoted bid-ask spread, market impact, latency, or borrow terms in the
  committed cost model; declared BLOCKED, not assumed away.
- The screen result is in-sample and non-selective; the out-of-sample
  walk-forward is the controlling test.

## Cost Model Assumptions

3.0 bp per unit of weight change (1.0 bp commission + 2.0 bp slippage) charged
on realised absolute weight change; risk-free 2.0% annual. Expense ratios and
spreads are excluded from the primary model and disclosed as a band; no cost
component is assumed away silently.

## Promotion Gates

All must hold on the frozen walk-forward evaluation:
1. Walk-forward mean OOS Sharpe >= 0.9.
2. Positive fold rate >= 0.5.
3. Pooled OOS trades > 100.
4. Benchmark-relative net excess moving-block bootstrap 95% CI (block 4,
   2,000 draws, seed 20240101) excludes zero.
5. Measured gross capture fraction (held-minus-benchmark 252-session return
   divided by annualized relative-spread volatility) >= measured cost hurdle
   expressed in the same dimensionless scale (annualized cost drag /
   relative-spread volatility).

## Falsification Conditions

The candidate is Rejected/Failed if any promotion gate fails, equivalently if
any falsification condition fires:
- wf_mean_oos_sharpe: mean OOS Sharpe < 0.9.
- benchmark_relative_excess_ci: bootstrap 95% CI includes zero.
- fold_or_trade_gate: positive fold rate < 0.5 or pooled OOS trades <= 100.
- gross_capture_below_cost_hurdle: gross capture fraction below cost hurdle.
- expense_ratio_band: verdict must survive the 0.40-0.85 %/yr band deduction.
