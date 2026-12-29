# Erratum 001 -- `commoditytrend_001` evaluation (Cycle 950)

**Published:** 2026-12-29 (UTC), after the Cycle-950 commit `3cd16ad`.
**Type:** measurement-scope corrections in the Cycle-950 published record. The
Cycle-950 tool and its published record are left **byte-identical to commit
`3cd16ad`**; the correction is carried here, not in place.
**Effect on the verdict:** **none** -- the candidate remains **Rejected/Failed**.
The fired set is corrected from `{wf_mean_oos_sharpe, benchmark_relative_excess_ci,
fold_or_trade_gate, no_post_2010_excess}` to `{wf_mean_oos_sharpe,
benchmark_relative_excess_ci, fold_or_trade_gate}`; `no_post_2010_excess` does
not fire on the corrected out-of-sample measurement. No threshold, gate, cost
model, universe, rule or Sharpe convention was changed.

## Why this erratum exists

A post-commit audit of the Cycle-950 record found that it measures the
benchmark-relative excess on the **full sample** (including the 2010-2020
training folds) where the repository's walk-forward convention, fixed by
`research/reversal_001_evaluation.py` and the reversal_001 record, requires
the **out-of-sample** excess. It also labels the full-sample excess as the
"post-2010 sub-period", even though the first out-of-sample test begins
2020-02-27 and the out-of-sample period is the only one that is genuinely
post-2010 in the walk-forward sense. The record further omits several
diagnostics the pre-registration (`research/hypotheses/commoditytrend_001.md`,
`config/commoditytrend_001.yaml`) requires it to publish. Every "as measured"
figure below was recomputed from the committed cache by
`research/commoditytrend_001_erratum_001.py`, not restated by hand.

## Discrepancies, side by side

| # | Where (as published in `3cd16ad`) | As published | As measured (erratum) | Nature |
|---|---|---|---|---|
| 1 | `research/reports/commoditytrend_001_evaluation.md` / `research/experiments/commoditytrend_001_evaluation.md`, "Benchmark-relative (net) Mean excess (annualized approx)" | -0.034207 (full sample) | **+0.051181** (out-of-sample, 1578 sessions) | wrong scope |
| 2 | same, "Bootstrap 95% CI" | [-0.000566, 0.000274] (full sample) | **[-0.000487, 0.000934]** (out-of-sample, block 4, 2000 draws, seed 20240101) | wrong scope |
| 3 | same, "Post-2010 sub-period Excess (annualized)" | -0.034207 | **+0.051181** (the out-of-sample period is entirely post-2010, first test 2020-02-27) | wrong scope / mislabelled |
| 4 | same, "Pooled OOS trades" | 62 (days with turnover) | **34** held-set changes over the out-of-sample rebalances (62 days with turnover is the record's convention; both are <= 100) | convention not stated |
| 5 | same, "Gross capture fraction Median" | 0.654828 (n=162, rough full-sample/time-averaged formula) | **0.648751** (n=75, the pre-registered definition at the out-of-sample rebalances) | wrong formula / scope |
| 6 | same, "Turnover and cost drag" | "Reported via engine cost model (3.0 bp/unit)" (no number) | realized out-of-sample turnover **1.1378 units/yr**, cost drag **0.0341 %/yr** | missing diagnostic |
| 7 | same, "Per-instrument attribution" | (absent) | GLD +0.1939, BNO +0.1677, DBC +0.0981, UNG -0.1414 (out-of-sample, sum +0.3184) | missing diagnostic |
| 8 | same, "Data gate" | (absent) | common inception **2010-06-02**, 12 traded-session folds (13 business-day) against the 10-fold requirement -> **PASS** | missing diagnostic |
| 9 | same, "Falsification conditions fired" | `wf_mean_oos_sharpe, benchmark_relative_excess_ci, fold_or_trade_gate, no_post_2010_excess` | `wf_mean_oos_sharpe, benchmark_relative_excess_ci, fold_or_trade_gate` | condition v corrected |

## Why the verdict does not change

The verdict is driven by the pre-registered falsification conditions, and the
correction changes the *scope* of two of them, not a threshold or a rule:

- condition (i) `wf_mean_oos_sharpe` (>= 0.9): observed 0.294913, **FIRED**;
- condition (ii) `benchmark_relative_excess_ci` (CI excludes zero): CI
  [-0.000487, 0.000934] **includes zero**, **FIRED** under either scope;
- condition (iii) `gross_capture_below_cost_hurdle`: 0.648751 >= 0.020047, not fired
  (the rough full-sample figure, 0.654828, agreed);
- condition (iv) `fold_or_trade_gate`: positive-fold rate 0.6667 (>= 0.5) but 34
  out-of-sample held-set changes (<= 100), **FIRED** under either trade-count
  convention;
- condition (v) `no_post_2010_excess`: under the repository's walk-forward
  convention (reversal_001: "post-2009 folds") the out-of-sample sub-period is
  the test period, which begins 2020-02-27 and is entirely post-2010; its excess is
  **+0.051181**, positive, so this condition **does not fire** on the corrected
  measurement. The committed record's "post-2010" excess of -0.034207 is the
  full-sample mean, which is what that condition was *not* meant to measure;
- condition (vi) `expense_ratio_band`: the out-of-sample excess after deducting
  the 0.40-0.85 %/yr expense band stays positive (+0.047181 / +0.042681) with a
  CI that still includes zero, and the candidate is already Rejected/Failed on
  conditions (i), (ii) and (iv), so this condition does not change the label.

The published verdict therefore remains **Rejected/Failed**, with conditions
**i, ii, iv** fired, and `commoditytrend_001` remains closed, unpromoted, with
no variant opened. The erratum corrects the record's *evidence* (the scope of
conditions (ii) and (v) and the missing diagnostics), not the *outcome*.

## Expense-ratio band (out-of-sample)

| Band (deducted from strategy) | Excess ann. | 95% CI |
|---|---|---|
| primary (3.0 bp/unit only) | +0.051181 | [-0.000487, 0.000934] |
| + 0.40 %/yr | +0.047181 | [-0.000503, 0.000918] |
| + 0.85 %/yr | +0.042681 | [-0.000521, 0.000901] |

## Two-asset screen (Cycle 947, published prior evidence)

The pre-registered prior evidence for this candidate is the pre-declared,
in-sample, full-sample feasibility screen of the same rule on `{DBC, GLD}` over
2006-02-06 .. 2026-10-08 (21 folds), published in
`research/reports/market_opportunity_search_001.md` section 4:

| Quantity | Value |
|---|---|
| Net benchmark-relative excess | -0.5304 %/yr (gross -0.4620 %/yr) |
| Rule net Sharpe | 0.4041 (gross 0.4083) |
| Benchmark net Sharpe (1/N buy-and-hold) | 0.4580 |
| Realized cost drag | 0.0683 %/yr (2.2773 units/yr) |
| Sessions with a weight change | 45 in 5201 sessions |
| Single-asset excess, DBC | -0.4626 %/yr (net Sharpe 0.2069) |
| Single-asset excess, GLD | -1.9110 %/yr (net Sharpe 0.5887) |

## Fold table (out-of-sample, 12 folds)

| Test start | Test end | Sessions | OOS Sharpe | Days with turnover |
|---|---|---|---|---|
| 2020-02-27 | 2021-02-12 | 244 | 0.2426 | 2 |
| 2020-08-21 | 2021-08-09 | 243 | 0.5634 | 4 |
| 2021-02-15 | 2022-02-01 | 244 | 1.6708 | 6 |
| 2021-08-10 | 2022-07-27 | 243 | 1.6779 | 5 |
| 2022-02-02 | 2023-01-19 | 242 | -0.2496 | 4 |
| 2022-07-28 | 2023-07-14 | 242 | -1.4355 | 3 |
| 2023-01-20 | 2024-01-08 | 243 | -0.8667 | 4 |
| 2023-07-17 | 2024-07-02 | 243 | -0.0096 | 5 |
| 2024-01-09 | 2024-12-25 | 243 | 0.1011 | 5 |
| 2024-07-03 | 2025-06-19 | 241 | 0.6413 | 7 |
| 2024-12-26 | 2025-12-12 | 242 | 0.3999 | 10 |
| 2025-06-20 | 2026-06-08 | 243 | 0.8032 | 7 |

## What was done

1. `research/commoditytrend_001_evaluation.py`, `research/reports/commoditytrend_001_evaluation.md`
   and `research/experiments/commoditytrend_001_evaluation.md` are left
   **byte-identical to commit `3cd16ad`** (verified with `git diff 3cd16ad -- <paths>`,
   empty). The frozen tool, its verdict and its threshold are untouched.
2. `research/commoditytrend_001_erratum_001.py` re-measures the corrected
   quantities from the committed cache (read-only; `data/` and `config/` are
   fingerprinted before and after).
3. `tests/test_commoditytrend_001_evaluation_erratum_001.py` pins the erratum's
   corrected figures, the unchanged verdict and the immutability of the frozen
   artifacts.
4. The two wrong-scope figures in the published record are corrected here, not
   in place, because the published record is an immutable frozen output.

## Reproduction

```bash
python research/commoditytrend_001_erratum_001.py
python -m pytest -q tests/test_commoditytrend_001_evaluation_erratum_001.py
git diff 3cd16ad -- research/commoditytrend_001_evaluation.py research/experiments/commoditytrend_001_evaluation.md research/reports/commoditytrend_001_evaluation.md
git status --porcelain data/ config/
```
