# Experiment: `rates_duration_001` evaluation (rates_duration_001_evaluation)

**Cycle 955.** Execution of the **frozen** pre-registration (`research/hypotheses/rates_duration_001.md` + `config/rates_duration_001.yaml`, freeze commit **6312303**). The frozen values are re-asserted by the tool before the run; a post-freeze edit of the config fails closed. No threshold, gate, cost model, universe, Sharpe convention or parameter was changed after a result was known; nothing under `data/` or `config/` was written; the fetcher was never called; no other candidate was executed, re-tuned or re-ranked.

## Hypothesis reference

`research/hypotheses/rates_duration_001.md` (frozen at `6312303`); data gate from Cycle 954 (`research/experiments/rates_duration_001_data_gate.md`).

## Data used

- **Source:** the committed parquet cache `data/raw/` (the fetcher is never called).
- **Tradable panel:** TLT, ZN=F (`ZN-F.parquet`), ZT=F (`ZT-F.parquet`).
- **Curve inputs:** ^FVX, ^TNX, ^TYX (`^FVX.parquet`, `^TNX.parquet`, `^TYX.parquet`).
- **Common window:** 2005-01-03 .. 2026-11-10, 5482 sessions (5702 business-day calendar days).
- **Data gate:** inception <= 2011-10-20; 24 walk-forward folds (minimum 10); PASS (0 missing, 0 duplicate, 0 non-positive closes); PASS (no missing, duplicate, non-finite or out-of-range values).
- **Point-in-time treatment:** the slope at month-end `t` uses only prices through `t`; the trailing median skips the most recent 21 sessions; the target is effective at `t+1`; no future information is used.
- **Cost model:** 1.0 bp commission + 2.0 bp slippage = 3.0 bp per unit of weight change; risk-free 2.00% annual; no borrow (long-only-or-cash), no leverage. Futures roll cost, spreads, impact, latency and the TLT expense ratio are excluded from the primary model and disclosed as blocked/sensitivity items, not assumed away.

## Configuration (frozen)

| Item | Value |
|---|---|
| Signal | 10Y minus 5Y CMT yield slope vs trailing 252-session median, skip 21 |
| Steep regime | 50% TLT + 50% ZN=F |
| Flat/inverted regime | 100% ZT=F |
| Rebalance | month-end, effective next session |
| Universe / benchmark | TLT, ZN=F, ZT=F / 1/3 buy-and-hold of the same three |
| Walk-forward | 10y train / 12m test / 6m step, 21-day purge, 21-day embargo |
| Trials | 1 (one baseline rule, no grid) |
| Cost hurdle | 3.0 bp per unit of weight change |
| TLT expense band | 0.1500%/yr (sensitivity) |

## Results

### Walk-forward folds

| Fold | Test start | Test end | Sessions | Sharpe (canonical) | Benchmark Sharpe | Excess Sharpe | Trades | Ann. return | Max DD |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 2014-09-30 | 2015-09-16 | 243 | 0.715676 | 0.186365 | 0.529310 | 2 | 0.0231 | -0.0262 |
| 2 | 2015-03-25 | 2016-03-10 | 243 | 0.412016 | -0.129700 | 0.541716 | 4 | 0.0157 | -0.0262 |
| 3 | 2015-09-17 | 2016-09-02 | 244 | -0.214251 | 1.164733 | -1.378984 | 2 | -0.0056 | -0.0206 |
| 4 | 2016-03-11 | 2017-02-27 | 240 | 0.024052 | -0.521158 | 0.545210 | 1 | 0.0002 | -0.0293 |
| 5 | 2016-09-06 | 2017-08-22 | 240 | -0.067037 | -0.921190 | 0.854153 | 2 | -0.0033 | -0.0266 |
| 6 | 2017-02-28 | 2018-02-14 | 244 | -2.088506 | -0.649125 | -1.439382 | 1 | -0.0175 | -0.0187 |
| 7 | 2017-08-23 | 2018-08-09 | 243 | -2.933652 | -1.002801 | -1.930850 | 0 | -0.0237 | -0.0253 |
| 8 | 2018-02-15 | 2019-02-01 | 242 | 0.868477 | 0.331683 | 0.536794 | 1 | 0.0245 | -0.0242 |
| 9 | 2018-08-10 | 2019-07-29 | 242 | 1.888345 | 1.389895 | 0.498450 | 1 | 0.1037 | -0.0268 |
| 10 | 2019-02-04 | 2020-01-21 | 243 | 2.621478 | 1.359750 | 1.261728 | 2 | 0.1700 | -0.0239 |
| 11 | 2019-07-30 | 2020-07-15 | 243 | 1.792088 | 1.358604 | 0.433484 | 2 | 0.2495 | -0.0972 |
| 12 | 2020-01-22 | 2021-01-07 | 244 | 0.638753 | 0.717549 | -0.078796 | 0 | 0.0791 | -0.0972 |
| 13 | 2020-07-16 | 2021-07-02 | 244 | -1.220442 | -1.223382 | 0.002940 | 0 | -0.0904 | -0.1409 |
| 14 | 2021-01-08 | 2021-12-27 | 244 | -0.386148 | -0.397717 | 0.011569 | 1 | -0.0255 | -0.0839 |
| 15 | 2021-07-06 | 2022-06-21 | 243 | -0.925581 | -1.940739 | 1.015158 | 1 | -0.0308 | -0.0615 |
| 16 | 2021-12-28 | 2022-12-14 | 244 | -2.614949 | -1.752417 | -0.862532 | 0 | -0.0621 | -0.0708 |
| 17 | 2022-06-22 | 2023-06-08 | 243 | -0.999450 | -0.386220 | -0.613230 | 1 | -0.0479 | -0.0609 |
| 18 | 2022-12-15 | 2023-12-01 | 242 | -0.535879 | -0.669580 | 0.133701 | 3 | -0.0503 | -0.1311 |
| 19 | 2023-06-09 | 2024-05-24 | 242 | -0.554270 | -0.603110 | 0.048840 | 3 | -0.0602 | -0.1050 |
| 20 | 2023-12-04 | 2024-11-19 | 243 | -0.401000 | -0.054759 | -0.346241 | 2 | -0.0404 | -0.0952 |
| 21 | 2024-05-28 | 2025-05-14 | 242 | -0.312992 | -0.150770 | -0.162221 | 1 | -0.0325 | -0.1135 |
| 22 | 2024-11-20 | 2025-11-06 | 241 | 0.154526 | 0.229387 | -0.074861 | 0 | 0.0097 | -0.0664 |
| 23 | 2025-05-15 | 2026-05-01 | 242 | 0.229652 | 0.148172 | 0.081480 | 1 | 0.0134 | -0.0508 |
| 24 | 2025-11-07 | 2026-10-26 | 242 | -0.996056 | -1.237177 | 0.241120 | 1 | -0.0425 | -0.0536 |

### Gate table

| Gate | Requirement | Observed | Outcome |
|---|---|---|---|
| wf_mean_oos_sharpe | >= 0.9 | -0.204381 | FIRED |
| positive fold rate | >= 0.5 | 0.416667 | FIRED |
| pooled OOS trades | > 100 | 32 | FIRED |
| benchmark_relative_excess_ci | 95% CI excludes zero | [-0.000036, 0.000172] (mean 0.000070) | FIRED |
| gross_capture_below_cost_hurdle | >= 0.000300 per unit | 0.00229331 | PASS |

### Pooled out-of-sample path

| Quantity | Value |
|---|---|
| OOS sessions | 3033 |
| Mean fold Sharpe (canonical) | -0.204381 |
| Positive fold rate | 0.416667 |
| Pooled OOS trades (fold sum) | 32 |
| Pooled OOS Sharpe (backtest scale) | -0.253787 |
| Pooled OOS annualized return | 0.003085 |
| Pooled OOS max drawdown | -0.252706 |
| Pooled OOS annualized turnover | 2.6588 |
| DSR (1 declared trial) | 0.023829 (probability 0.509506) |

### Expense-ratio sensitivity

| Quantity | Primary | After TLT 0.15%/yr |
|---|---|---|
| Mean fold Sharpe | -0.204381 | -0.209345 |
| Positive fold rate | 0.416667 | 0.416667 |
| Excess CI | [-0.000036, 0.000172] | [-0.000035, 0.000172] |
| Gross capture per unit | 0.00229331 | 0.00216902 |
| Verdict | Rejected/Failed | Rejected/Failed |

## Trial count

1 evaluation of one frozen baseline rule (no parameter search, no candidate generation, no re-ranking), plus one deterministic expense-ratio sensitivity required by the frozen falsification condition. No per-fold re-optimisation.

## Decision

**Verdict: Rejected/Failed.** Fired conditions: wf_mean_oos_sharpe, benchmark_relative_excess_ci, fold_or_trade_gate.

The candidate is not promoted, not simulated and not paper-traded by this evaluation. The incumbent `tsmomentum_spytrend_001` keeps its published verdict and NO-GO promotion status; every closed line keeps its committed status.

## Reproduction

```bash
python research/rates_duration_001_evaluation.py
python -m pytest -q tests/test_rates_duration_001_evaluation.py
git status --porcelain data/ config/
```
