# Evaluation: commodityrel_001 (Cycle 952)

Frozen, config-faithful walk-forward evaluation of the pre-registered gold-vs-broad-commodities relative-value rule (`config/commodityrel_001.yaml`, ``research/hypotheses/commodityrel_001.md``). Read-only under ``data/`` and ``config/``; no fetcher call; writes only this report and its experiment twin.

## 1. Frozen rule (declared before the result)
| Field | Value |
|---|---|
| Candidate | `commodityrel_001` (pre-registered) |
| Family | long-only cross-asset relative value (gold vs broad commodities) |
| Universe | GLD (gold), DBC (broad commodity index) |
| Signal | trailing 252-session total return skipping 21 sessions; hold the higher-signal asset |
| Rebalance | month-end; signal formed at month-end t, effective 1 session(s) later |
| Construction | 100% in the relative winner; always invested after warm-up; no cash leg |
| Benchmark | 50/50 buy-and-hold of GLD and DBC over the same window |
| Cost model | 3.0 bp/unit (1.0 bp commission + 2.0 bp slippage); rf 2.00% annual |
| Trials | 1 (one declared baseline rule, no grid) |

## 2. Data and data gate
- Source: committed parquet cache `data/raw/GLD.parquet`, `data/raw/DBC.parquet`.
- Panel: 5201 common sessions, 2006-02-06 .. 2026-10-08.
- Data gate (>= 4536 business days for 15 folds, common inception <= 2011-10-20): PASS.
- Data gate PASS status recorded at pre-registration freeze; measured common inception 2006-02-06.

## 3. Walk-forward result (10y train / 12m test / 6m step, 21-day purge + embargo)
- Folds: 21 | mean OOS Sharpe: 0.587123 | median: 0.741199
- Positive fold rate: 0.619048 (min 0.5) | pooled OOS trades: 21 (min > 100)
| Fold | Train | Test | OOS Sharpe | Trades | Excess %/yr |
|---|---|---|---|---|---|
| 2006-02-06 -> 2015-10-02 | 2015-11-03 -> 2016-10-19 | 0.741199 | 0 | 5.756994% |
| 2006-08-01 -> 2016-03-28 | 2016-04-27 -> 2017-04-13 | -0.803634 | 1 | -15.133543% |
| 2007-01-24 -> 2016-09-20 | 2016-10-20 -> 2017-10-06 | -1.474312 | 4 | -15.430492% |
| 2007-07-19 -> 2017-03-15 | 2017-04-14 -> 2018-04-02 | -0.069051 | 6 | -5.566513% |
| 2008-01-11 -> 2017-09-07 | 2017-10-09 -> 2018-09-25 | 0.742105 | 3 | 6.030557% |
| 2008-07-07 -> 2018-03-02 | 2018-04-03 -> 2019-03-20 | -0.974165 | 1 | -9.636259% |
| 2008-12-30 -> 2018-08-27 | 2018-09-26 -> 2019-09-12 | -0.413280 | 1 | -8.312660% |
| 2009-06-24 -> 2019-02-19 | 2019-03-21 -> 2020-03-06 | 1.848113 | 0 | 24.026356% |
| 2009-12-17 -> 2019-08-14 | 2019-09-13 -> 2020-08-31 | 1.537925 | 0 | 20.756012% |
| 2010-06-11 -> 2020-02-06 | 2020-03-09 -> 2021-02-23 | 0.360832 | 0 | -12.896618% |
| 2010-12-06 -> 2020-07-31 | 2020-09-01 -> 2021-08-18 | -0.239212 | 1 | -13.935968% |
| 2011-05-31 -> 2021-01-25 | 2021-02-24 -> 2022-02-10 | 1.471894 | 1 | 12.504312% |
| 2011-11-23 -> 2021-07-20 | 2021-08-19 -> 2022-08-05 | 1.277045 | 0 | 18.219485% |
| 2012-05-17 -> 2022-01-12 | 2022-02-11 -> 2023-01-30 | 0.275475 | 0 | 1.995758% |
| 2012-11-09 -> 2022-07-07 | 2022-08-08 -> 2023-07-25 | -0.379465 | 1 | -9.883887% |
| 2013-05-06 -> 2022-12-30 | 2023-01-31 -> 2024-01-17 | -0.345281 | 1 | 0.925269% |
| 2013-10-29 -> 2023-06-26 | 2023-07-26 -> 2024-07-11 | 1.424514 | 0 | 13.180633% |
| 2014-04-23 -> 2023-12-19 | 2024-01-18 -> 2025-01-03 | 1.735390 | 0 | 15.586958% |
| 2014-10-16 -> 2024-06-12 | 2024-07-12 -> 2025-06-30 | 1.793782 | 0 | 21.179789% |
| 2015-04-10 -> 2024-12-05 | 2025-01-06 -> 2025-12-23 | 2.826129 | 0 | 28.063543% |
| 2015-10-05 -> 2025-05-30 | 2025-07-01 -> 2026-06-17 | 0.993570 | 1 | 0.755895% |

## 4. Benchmark-relative net excess (full sample)
- Net annual: 7.658789% | benchmark net annual: 6.106203%
- Mean excess annual: 1.444639%
- Moving-block bootstrap 95% CI (block 4, 2000 draws, seed 20240101): [-0.000102, 0.000252]
- CI excludes zero: False | net Sharpe: 0.379734 | benchmark Sharpe: 0.329858
- Excess pre-2010: -1.163129% | post-2010: 2.062974%

## 5. Cost drag vs gross capture
- Total turnover: 60.000000 | total cost: 0.000002
- Cost drag annual: 0.000009% | gross capture median: nan (0 observations)
- Gross capture annual: 1.352636%

## 6. Falsification conditions
- [FIRED] wf_mean_oos_sharpe: value=0.5871225186521669 threshold=0.9 -> fired=True
- [FIRED] benchmark_relative_excess_ci: value=[-0.00010180747957930953, 0.00025181032303743853] threshold=excludes_zero -> fired=True
- [FIRED] fold_or_trade_gate: value={'pos_rate': 0.6190476190476191, 'trades': 21} threshold={'pos_rate_min': 0.5, 'trades_min': 100} -> fired=True
- [FIRED] gross_capture_below_cost_hurdle: value=nan threshold=8.748312439729992e-08 -> fired=True
- [ok] expense_ratio_band: value=[0.004, 0.0085] threshold=reported -> fired=False

## 7. Verdict
- Fired conditions: ['wf_mean_oos_sharpe', 'benchmark_relative_excess_ci', 'fold_or_trade_gate', 'gross_capture_below_cost_hurdle']
- Label: **Rejected/Failed**
- Expense-ratio band (0.40-0.85 %/yr) reported beside the primary net figure; not deducted from the primary verdict.

## 8. Decision
No promotion below the frozen gates. A pass that survives only the primary cost model is reported as conditional on the expense-ratio band. If any gate fails, record a clean rejection and do not open a variant from this result.
