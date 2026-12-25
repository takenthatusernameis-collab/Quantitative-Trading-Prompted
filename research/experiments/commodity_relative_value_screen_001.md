# Experiment: Commodity relative-value feasibility screen (`commodity_relative_value_screen_001`)

**Cycle 951.** Measurement and documentation cycle: **no** walk-forward
evaluation, no parameter search, no candidate implementation, no pre-registration,
no promotion, no write under `data/` or `config/`, no fetcher call; nothing under
`src/`, `config/`, `research/experiments/` or `research/reports/` was changed by
the measurement itself (this record is the cycle's output).

## Hypothesis reference

This is a **screen cycle**, not a candidate cycle. It has no hypothesis of its
own and no pre-registration. Its single object is a pre-declared feasibility
screen for the mechanism family "long-only cross-asset relative value (gold
vs broad commodities)"; the screen label is `commodityrel_001`.

## Data used

- **Source**: the committed parquet cache `data/raw/` (the fetcher is never called).
- **Files**: `data/raw/GLD.parquet`, `data/raw/DBC.parquet`.
- **Frequency**: daily, session hours, UTC index.
- **Panel**: 5201 common sessions, 2006-02-06 .. 2026-10-08;
  first investable date 2006-03-01.
- **Point-in-time treatment**: full-sample in-sample screen; the signal is
  formed with a 252/21 trailing
  window and a 1-session execution lag. No
  out-of-sample or walk-forward claim is made.

## Configuration

| Item | Value | Source |
|---|---|---|
| Commission | 1.0 bp per unit of weight change | `config/settings.yaml` via `src.backtest.engine.get_cost_params` |
| Slippage | 2.0 bp per unit of weight change | `config/settings.yaml` via `src.backtest.engine.get_cost_params` |
| Round trip | 3.0 bp per unit of weight change | derived |
| Risk-free rate | 2.00% annual | `config/settings.yaml` via `src.backtest.engine.get_risk_free_rate` |
| Signal | 252-session total return, 21-session skip, pairwise GLD-minus-DBC comparison | frozen constant of this file |
| Rebalance | month_end, 1-session lag | frozen constant of this file |
| Construction | 100% in the relative winner, always invested after warm-up | frozen constant of this file |
| Benchmark | 50/50 buy-and-hold of GLD/DBC | frozen constant of this file |
| Trials | **1** (one declared baseline rule, no grid) | declared |

## Number of trials

**1.** One declared baseline rule. No parameter is searched and no candidate
is executed; the screen is one measurement, not a trial of multiple
hypotheses.

## Results

### 1. Data gate

- Common panel: 5201 sessions, 2006-02-06 .. 2026-10-08.
- Frozen-design requirement: >= 4536
  business days for 15 folds; common inception on or
  before 2011-10-20.
- **Data gate: PASS.**

### 2. Full-sample screen (in-sample, non-selective)

| Metric | Gross | Net | 50/50 benchmark | Net excess |
|---|---|---|---|---|
| Annualized return | 7.694566% | 7.600641% | 6.257198% | 1.264097% |
| Annualized volatility | 18.912116% | 18.910990% | 15.571818% | - |
| Sharpe (rf 2.00%) | 0.301107 | 0.296158 | 0.273391 | -0.068275 |
| Max drawdown | -50.247849% | -50.724053% | -51.414018% | - |
| Turnover (units/yr) | 2.916104 | 2.916104 | 0.000000 | - |
| Cost drag (%/yr) | - | 22.045747% | 0.000000 | - |
| Switches / turnover sessions | - | 30 / 30 | 0 / 0 | - |
| Sortino | 0.397021 | 0.390459 | 0.372121 | - |

- Pre-2010 net excess: -1.761408%
  (Sharpe -0.286155);
  post-2010: 1.971639%
  (Sharpe -0.002792).
- Relative-spread volatility (annualized): 21.554959%.
- Single-asset buy-and-hold: GLD 9.724229%
  (Sharpe 0.418272);
  DBC 1.705238%
  (Sharpe -0.015196).
- Rebalances: 248; switches: 30;
  turnover sessions: 30.

### 3. Interpretation

The screen shows a positive net benchmark-relative excess but a net Sharpe below 0.9. That is an **exploratory signal at best**, not a credible candidate: the promotion floor is not met and the screen has no out-of-sample evidence.

The screen does not produce fold statistics, a pooled trade count, a
bootstrap interval, a Deflated Sharpe Ratio or a capacity estimate. Those
are evaluation outputs and are deliberately absent.

## 4. Decision

**Label of this cycle: screen only; no candidate promoted, no variant opened,
no pre-registration written.** If the net excess is positive and the net
Sharpe is at or above 0.9, the next step is to pre-register
`commodityrel_001` and run the frozen walk-forward. If the net excess is
non-positive, the next step is to record the screen rejection and source a
different mechanism family outside `CLOSED_FAMILIES`. This cycle does
neither.

## 5. Reproduction / evidence for this cycle

```bash
python research/commodity_relative_value_screen_001.py
python -m pytest -q tests/test_commodity_relative_value_screen_001.py
git status --porcelain data/ config/
```

- Read-only guarantee: SHA-256 fingerprints of `data/`, `config/` and every
  tracked artifact under `src/`, `config/`, `research/experiments/` and
  `research/reports/` are identical before and after the measurement; the
  tool fails closed on any difference.
- Determinism: no timestamp, no absolute path, no ordering-dependent value;
  two consecutive runs render byte-identical documents.
- The screen is deliberately non-selective and in-sample; its result is a
  feasibility observation, not an out-of-sample finding.
