# Report: Pre-declared feasibility screen for a new mechanism family (`commodity_relative_value_screen_001`)

**Cycle 951.** Read-only, deterministic. No walk-forward evaluation, no
parameter search, no candidate implementation, no pre-registration, no promotion, no
write under `data/` or `config/`, no fetcher call, no change to any committed record,
gate, protocol, threshold, cost model or universe.

## 1. What this cycle is and is not

This is a **pre-declared feasibility screen** for one new mechanism family:
**long-only cross-asset relative value between gold (GLD) and broad commodities
(DBC)**. It is not a walk-forward evaluation, not a pre-registration and not a
promotion. The screen publishes whatever it finds; a negative result is a
clean rejection at the screen stage, not a failure of the research process.

The candidate id `commodityrel_001` is a **screen label only**. No
`research/hypotheses/commodityrel_001.md` and no
`config/commodityrel_001.yaml` are written, because pre-registration belongs
to the next cycle and must precede any evaluation, not this screen.

## 2. The frozen rule (declared before the result)

| Field | Value |
|---|---|
| Family | long-only cross-asset relative value (gold vs broad commodities) |
| Candidate screen label | `commodityrel_001` (not pre-registered) |
| Universe | GLD (gold), DBC (broad commodity index) |
| Signal | each instrument's trailing 252-session total return, skipping the most recent 21 sessions; hold the instrument with the higher return (pairwise relative, no cross-section ranking) |
| Rebalance | month_end; signal formed at the month-end session, effective 1 session(s) later |
| Construction | 100% in the relative winner; always invested after the warm-up; no cash, no short leg, no borrow, no roll handling, no volatility target |
| Benchmark | 50/50 buy-and-hold of the same two instruments over the same performance window |
| Cost model | 3.0 bp per unit of weight change (1.0 bp commission + 2.0 bp slippage); risk-free 2.00% annual |
| Trials | 1 (one declared baseline rule, no grid) |

`commission_bps_text` is a helper rendered below; the table above is frozen
independently of it.

## 3. Data and data gate

- **Source**: the committed parquet cache `data/raw/` (the fetcher is never called).
- **Files**: `data/raw/GLD.parquet`, `data/raw/DBC.parquet`.
- **Panel**: 5201 common sessions, 2006-02-06 .. 2026-10-08
  (inner join on the UTC daily index; the GLD/DBC common inception is the
  binding constraint).
- **Warm-up**: the first investable date is 2006-03-01
  (the 252+21-session signal needs
  history before the first month-end decision).
- **Performance window**: 2006-03-01 .. 2026-10-08
  (5185 sessions).
- **Data gate (pre-declared)**: >= 4536
  business days for 15 frozen-design folds, common inception
  on or before 2011-10-20. The screen measures the raw
  panel before warm-up: 5201 sessions and
  2006-02-06. **Data gate: PASS.**
- **Point-in-time treatment**: the screen is full-sample and in-sample by
  construction; no signal uses information after the date it is formed, and
  the one-session lag is applied. This is a feasibility screen, not an
  out-of-sample claim.

## 4. Results (full sample, in-sample, non-selective)

| Metric | Gross | Net | 50/50 benchmark | Net excess |
|---|---|---|---|---|
| Annualized return | 7.694566% | 7.600641% | 6.257198% | 1.264097% |
| Annualized volatility | 18.912116% | 18.910990% | 15.571818% | -0.068275 (Sharpe) |
| Sharpe (rf 2.00%) | 0.301107 | 0.296158 | 0.273391 | -0.068275 |
| Max drawdown | -50.247849% | -50.724053% | -51.414018% | - |
| Turnover (units/yr) | 2.916104 | 2.916104 | 0.000000 | - |
| Cost drag (%/yr) | - | 22.045747% | 0.000000 | - |
| Trade days / switches | - | 30 / 30 | 0 / 0 | - |
| Sortino | 0.397021 | 0.390459 | 0.372121 | - |

Additional measured quantities:

- Net excess, pre-2010: -1.761408% (Sharpe
  -0.286155); post-2010:
  1.971639% (Sharpe
  -0.002792).
- Relative-spread volatility (GLD minus DBC daily returns, annualized):
  21.554959%. This is the scale against which
  any future pre-registered capture hurdle must be stated; the screen does
  **not** invent a capture fraction.
- Single-asset buy-and-hold over the same window:
  GLD 9.724229% (Sharpe
  0.418272); DBC
  1.705238% (Sharpe
  -0.015196).
- Rebalances in the performance window: 248; switches:
  30; turnover sessions: 30.

## 5. Interpretation

The screen shows a positive net benchmark-relative excess but a net Sharpe below 0.9. That is an **exploratory signal at best**, not a credible candidate: the promotion floor is not met and the screen has no out-of-sample evidence.

What the screen does **not** show: it does not show an out-of-sample edge, a
positive-fold rate, a pooled trade count, a Deflated Sharpe Ratio, a
bootstrap confidence interval, a parameter-plateau result or a capacity
estimate. Those require the frozen walk-forward design and the repository's
evaluation protocol, which this screen deliberately does not run. The
screen also cannot measure the embedded expense ratios or the DBC roll yield,
and the two instruments are inside the rejected `csmomentum_001` book.

## 6. Decision

**Label of this cycle: screen only; no candidate promoted, no variant opened,
no pre-registration written.** The next cycle's action follows from the
measured result above and the pre-registered process: if the net excess is
positive and the net Sharpe is at or above 0.9, the next step is to
pre-register a `commodityrel_001` hypothesis and frozen configuration and run
the frozen 10y/12m/6m walk-forward with purge/embargo and the repository's
cost model; if the net excess is non-positive, the next step is to record the
screen rejection and source a different mechanism family outside
`CLOSED_FAMILIES`. This cycle does neither.

## 7. Verification and reproduction

```bash
python research/commodity_relative_value_screen_001.py
python -m pytest -q tests/test_commodity_relative_value_screen_001.py
git status --porcelain data/ config/
```

- **Read-only guarantee**: SHA-256 fingerprints of every file under `data/`,
  `config/` and every tracked artifact under `src/`, `config/`,
  `research/experiments/` and `research/reports/` are taken before and after
  the measurement; the screen fails closed if any differs.
- **Determinism**: the output contains no timestamp, no absolute path and no
  dict-ordering-dependent value; two consecutive runs with the same inputs
  render byte-identical documents.
- **Trials**: 1 (one declared baseline rule, no grid).
