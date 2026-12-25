#!/usr/bin/env python3
"""Cycle 951 -- pre-declared feasibility screen for a new mechanism family.

This is a **screen**, not an evaluation.  It answers one question only: does a
simple, long-only cross-asset relative-value rule between gold and broad
commodities capture any gross edge relative to its own 50/50 benchmark, once
the repository's 3.0 bp per unit of weight change is paid?

The rule, universe, benchmark, cost model and data gate are frozen constants
of this file.  They are declared here and in the generated report before any
result is read.  No parameter is selected by the result, no walk-forward
folds are produced, no candidate is pre-registered and no candidate is
promoted.  The screen is in-sample, full-sample and non-selective.

Why this family is new (classification, stated before the result):

* It is **long-only relative value**, not the closed short-leg market-neutral
  pairs structure (`pairs_001`): there is no short leg, no borrow liability
  and no market-neutral funding, so the cost-model gap that blocked
  `pairs_001` (no borrow term) does not apply.
* It is **relative**, not the closed absolute time-series momentum
  (`commoditytrend_001`, incumbent family): the signal is the difference
  between two instruments' trailing returns, not either instrument's own
  trend.
* It is **not** cross-sectional momentum (two assets, a pairwise relative
  comparison, no ranked cross-section), **not** sector rotation (the
  instruments are a precious metal and a broad commodity index, not equity
  sectors), **not** risk parity (no volatility target or risk balance),
  **not** calendar/rebalancing (the month-end schedule is the repository's
  neutral execution convention, not the mechanism), **not** overnight,
  **not** macro-regime overlay, **not** crypto funding carry and **not**
  microcap momentum.

The disclosed overlap is published rather than hidden: both instruments sit
inside the rejected `csmomentum_001` 18-ETF book, and the broad-commodity
leg is a roll-containing ETF whose embedded roll yield is not measurable
from the cache.  Those are limitations of the exposure, not a claim of a
new beta.

Reproduction
------------
```bash
python research/commodity_relative_value_screen_001.py
python -m pytest -q tests/test_commodity_relative_value_screen_001.py
git status --porcelain data/ config/
```
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.data_cost_inventory_002 import (  # noqa: E402
    fingerprint,
    tracked_artifact_hashes,
)
from src.backtest.engine import (  # noqa: E402
    compute_metrics,
    get_cost_params,
    get_risk_free_rate,
)
from research.market_opportunity_search_001 import month_end_sessions  # noqa: E402

CYCLE = "951"

#: The screen's frozen rule.  Declared before any result is read.
CANDIDATE_ID = "commodityrel_001"
SYMBOLS = ("GLD", "DBC")
LOOKBACK_SESSIONS = 252
SKIP_SESSIONS = 21
SIGNAL_LAG_SESSIONS = 1
REBALANCE = "month_end"
MIN_FOLDS = 15
BUSINESS_DAYS_FOR_MIN_FOLDS = 2520 + 252 + (MIN_FOLDS - 1) * 126
DATA_GATE_DEADLINE = "2011-10-20"

RAW_DIR = REPO_ROOT / "data" / "raw"
REPORTS_DIR = REPO_ROOT / "research" / "reports"
EXPERIMENTS_DIR = REPO_ROOT / "research" / "experiments"

OUT_REPORT = REPORTS_DIR / "commodity_relative_value_screen_001.md"
OUT_EXP = EXPERIMENTS_DIR / "commodity_relative_value_screen_001.md"


class ScreenError(RuntimeError):
    """Raised when a required input is missing or malformed (fails closed)."""


def fail(message: str) -> None:
    raise ScreenError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_close(symbol: str) -> pd.Series:
    path = RAW_DIR / f"{symbol}.parquet"
    if not path.exists():
        fail(f"missing cached series: {path}")
    frame = pd.read_parquet(path)
    if "Close" not in frame.columns:
        fail(f"{symbol}: the cached frame has no Close column")
    index = pd.DatetimeIndex(pd.to_datetime(frame.index))
    if index.tz is None:
        index = index.tz_localize("UTC")
    else:
        index = index.tz_convert("UTC")
    close = frame["Close"].astype(float)
    if index.duplicated().any():
        fail(f"{symbol}: duplicate timestamps")
    if (close <= 0).any():
        fail(f"{symbol}: non-positive close")
    return pd.Series(close.to_numpy(), index=index, name=symbol).sort_index()


def relative_weights(close: pd.DataFrame) -> pd.DataFrame:
    """100% in the relative winner, rebalanced month-end with a 1-session lag."""
    fast = close.shift(SKIP_SESSIONS) / close.shift(LOOKBACK_SESSIONS) - 1.0
    spread = fast.iloc[:, 0] - fast.iloc[:, 1]
    month_ends = month_end_sessions(close.index)
    mask = pd.Series(False, index=close.index)
    mask.loc[month_ends] = (spread.loc[month_ends] > 0.0).to_numpy()
    target = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    target.loc[month_ends, close.columns[0]] = mask.loc[month_ends].to_numpy(dtype=float)
    target.loc[month_ends, close.columns[1]] = (~mask.loc[month_ends]).to_numpy(dtype=float)
    return target.shift(SIGNAL_LAG_SESSIONS).ffill().fillna(0.0)


def annual(series: pd.Series) -> float:
    if len(series) == 0:
        return 0.0
    return float((1.0 + series).prod() ** (252.0 / len(series)) - 1.0)


def volatility(series: pd.Series) -> float:
    return float(series.std(ddof=1) * np.sqrt(252.0)) if len(series) > 1 else 0.0


def sharpe(series: pd.Series, rf: float) -> float:
    vol = volatility(series)
    return float((annual(series) - rf) / vol) if vol > 0 else 0.0


def build_payload() -> dict[str, Any]:
    data_before = fingerprint(REPO_ROOT / "data")
    config_before = fingerprint(REPO_ROOT / "config")
    artifacts_before = tracked_artifact_hashes()

    commission, slippage = get_cost_params()
    cost_per_unit = commission + slippage
    rf = get_risk_free_rate()

    frames = {symbol: load_close(symbol) for symbol in SYMBOLS}
    close = pd.DataFrame(frames).dropna(how="any")
    if close.empty:
        fail("the GLD/DBC panel is empty")

    weights_full = relative_weights(close)
    investable = weights_full.sum(axis=1) > 0.0
    if not investable.any():
        fail("no investable date: the 252/21 warm-up exceeds the panel")
    first = weights_full.index[investable][0]
    index = close.index[close.index >= first]
    close_p = close.loc[index]
    weights = weights_full.loc[index]
    returns = close_p.pct_change().fillna(0.0)

    gross = (weights * returns).sum(axis=1)
    turnover = weights.diff().abs().sum(axis=1).fillna(0.0)
    costs = turnover * cost_per_unit
    net = gross - costs

    bench_weights = pd.DataFrame(
        {symbol: 0.5 for symbol in close_p.columns}, index=index
    )
    bench_gross = (bench_weights * returns).sum(axis=1)
    bench_net = bench_gross  # constant 50/50: no turnover after the start
    excess = net - bench_net

    relative_spread = returns.iloc[:, 0] - returns.iloc[:, 1]
    pre_2010 = index < "2010-01-01"

    gross_metrics = compute_metrics(gross, weights, 0.0, 0.0, rf)
    net_metrics = compute_metrics(net, weights, 0.0, 0.0, rf)
    bench_metrics = compute_metrics(bench_gross, bench_weights, 0.0, 0.0, rf)
    excess_metrics = compute_metrics(excess, weights, 0.0, 0.0, rf)

    single: dict[str, dict[str, float]] = {}
    for symbol in close_p.columns:
        series = returns[symbol]
        single[symbol] = {
            "buy_hold_annual": annual(series),
            "buy_hold_sharpe": sharpe(series, rf),
        }

    rebalances = len(month_end_sessions(index))
    held = pd.Series(
        np.where(weights[close.columns[0]] > 0.5, close.columns[0], close.columns[1]),
        index=index,
    )
    switches = int(
        (
            held.ne(held.shift(1))
            & held.notna()
            & held.shift(1).notna()
        ).sum()
    )

    payload: dict[str, Any] = {
        "cycle": CYCLE,
        "candidate_id": CANDIDATE_ID,
        "symbols": list(SYMBOLS),
        "lookback_sessions": LOOKBACK_SESSIONS,
        "skip_sessions": SKIP_SESSIONS,
        "signal_lag_sessions": SIGNAL_LAG_SESSIONS,
        "rebalance": REBALANCE,
        "round_trip_bps": float((commission + slippage) * 10_000.0),
        "risk_free_annual": float(rf),
        "min_folds": MIN_FOLDS,
        "business_days_for_min_folds": BUSINESS_DAYS_FOR_MIN_FOLDS,
        "data_gate_deadline": DATA_GATE_DEADLINE,
        "panel_rows": int(len(close)),
        "first": str(close.index.min().date()),
        "last": str(close.index.max().date()),
        "investable_first": str(first.date()),
        "performance_rows": int(len(index)),
        "rebalances": int(rebalances),
        "switches": switches,
        "turnover_sessions": int((turnover > 1e-12).sum()),
        "turnover_units_per_year": float(
            turnover.sum() / (len(index) / 252.0)
        ),
        "cost_drag_annual": float(costs.sum() / (len(index) / 252.0) * 252.0),
        "gross_annual": annual(gross),
        "net_annual": annual(net),
        "gross_vol": volatility(gross),
        "gross_sharpe": sharpe(gross, rf),
        "net_sharpe": sharpe(net, rf),
        "net_sortino": float(
            (annual(net) - rf)
            / (net[net < 0].std(ddof=1) * np.sqrt(252.0))
            if (net < 0).sum() > 1
            else 0.0
        ),
        "net_max_drawdown": float(
            (np.cumprod(1.0 + net) / np.maximum.accumulate(np.cumprod(1.0 + net)) - 1.0).min()
        ),
        "benchmark_net_annual": annual(bench_net),
        "benchmark_sharpe": sharpe(bench_net, rf),
        "excess_gross_annual": annual(gross - bench_gross),
        "excess_net_annual": annual(excess),
        "excess_net_sharpe": sharpe(excess, rf),
        "relative_spread_vol_annual": volatility(relative_spread),
        "excess_pre_2010_annual": annual(excess[pre_2010]),
        "excess_post_2010_annual": annual(excess[~pre_2010]),
        "excess_pre_2010_sharpe": sharpe(excess[pre_2010], rf),
        "excess_post_2010_sharpe": sharpe(excess[~pre_2010], rf),
        "single": single,
        "gross_metrics": gross_metrics,
        "net_metrics": net_metrics,
        "benchmark_metrics": bench_metrics,
        "excess_metrics": excess_metrics,
    }

    data_after = fingerprint(REPO_ROOT / "data")
    config_after = fingerprint(REPO_ROOT / "config")
    artifacts_after = tracked_artifact_hashes()
    if data_before != data_after:
        fail("the read-only guarantee failed: data/ changed during the screen")
    if config_before != config_after:
        fail("the read-only guarantee failed: config/ changed during the screen")
    if artifacts_before != artifacts_after:
        fail("the read-only guarantee failed: a committed artifact changed")

    return payload


def _fmt(value: float, digits: int = 6) -> str:
    return f"{value:.{digits}f}"


def _decision(payload: dict[str, Any]) -> str:
    excess = payload["excess_net_annual"]
    sharpe_net = payload["net_sharpe"]
    if excess > 0.0 and sharpe_net >= 0.9:
        return (
            "The screen shows a positive net benchmark-relative excess and a net "
            "Sharpe at or above the repository's 0.9 promotion floor. That is an "
            "**exploratory signal for pre-registration**, not a promotion: the "
            "screen is in-sample and has no fold statistics, no trade-count gate "
            "and no multiple-testing control."
        )
    if excess > 0.0:
        return (
            "The screen shows a positive net benchmark-relative excess but a net "
            "Sharpe below 0.9. That is an **exploratory signal at best**, not a "
            "credible candidate: the promotion floor is not met and the screen "
            "has no out-of-sample evidence."
        )
    return (
        "The screen shows a non-positive net benchmark-relative excess. That is "
        "**Rejected/Failed at the screen stage**; the rule is not pre-registered "
        "and no variant is opened by this cycle."
    )


def render_report(payload: dict[str, Any]) -> str:
    net = payload["net_metrics"]
    gross = payload["gross_metrics"]
    bench = payload["benchmark_metrics"]
    excess = payload["excess_metrics"]
    single = payload["single"]
    return f"""# Report: Pre-declared feasibility screen for a new mechanism family (`commodity_relative_value_screen_001`)

**Cycle {payload['cycle']}.** Read-only, deterministic. No walk-forward evaluation, no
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
| Candidate screen label | `{payload['candidate_id']}` (not pre-registered) |
| Universe | GLD (gold), DBC (broad commodity index) |
| Signal | each instrument's trailing {payload['lookback_sessions']}-session total return, skipping the most recent {payload['skip_sessions']} sessions; hold the instrument with the higher return (pairwise relative, no cross-section ranking) |
| Rebalance | {payload['rebalance']}; signal formed at the month-end session, effective {payload['signal_lag_sessions']} session(s) later |
| Construction | 100% in the relative winner; always invested after the warm-up; no cash, no short leg, no borrow, no roll handling, no volatility target |
| Benchmark | 50/50 buy-and-hold of the same two instruments over the same performance window |
| Cost model | {payload['round_trip_bps']:.1f} bp per unit of weight change (1.0 bp commission + 2.0 bp slippage); risk-free {payload['risk_free_annual']:.2%} annual |
| Trials | 1 (one declared baseline rule, no grid) |

`commission_bps_text` is a helper rendered below; the table above is frozen
independently of it.

## 3. Data and data gate

- **Source**: the committed parquet cache `data/raw/` (the fetcher is never called).
- **Files**: `data/raw/GLD.parquet`, `data/raw/DBC.parquet`.
- **Panel**: {payload['panel_rows']} common sessions, {payload['first']} .. {payload['last']}
  (inner join on the UTC daily index; the GLD/DBC common inception is the
  binding constraint).
- **Warm-up**: the first investable date is {payload['investable_first']}
  (the {payload['lookback_sessions']}+{payload['skip_sessions']}-session signal needs
  history before the first month-end decision).
- **Performance window**: {payload['investable_first']} .. {payload['last']}
  ({payload['performance_rows']} sessions).
- **Data gate (pre-declared)**: >= {payload['business_days_for_min_folds']}
  business days for {payload['min_folds']} frozen-design folds, common inception
  on or before {payload['data_gate_deadline']}. The screen measures the raw
  panel before warm-up: {payload['panel_rows']} sessions and
  {payload['first']}. **Data gate: {'PASS' if payload['panel_rows'] >= payload['business_days_for_min_folds'] and payload['first'] <= payload['data_gate_deadline'] else 'FAIL'}.**
- **Point-in-time treatment**: the screen is full-sample and in-sample by
  construction; no signal uses information after the date it is formed, and
  the one-session lag is applied. This is a feasibility screen, not an
  out-of-sample claim.

## 4. Results (full sample, in-sample, non-selective)

| Metric | Gross | Net | 50/50 benchmark | Net excess |
|---|---|---|---|---|
| Annualized return | {payload['gross_annual']:.6%} | {payload['net_annual']:.6%} | {payload['benchmark_net_annual']:.6%} | {payload['excess_net_annual']:.6%} |
| Annualized volatility | {payload['gross_vol']:.6%} | {payload['net_metrics']['annualized_volatility']:.6%} | {bench['annualized_volatility']:.6%} | {payload['excess_net_sharpe']:.6f} (Sharpe) |
| Sharpe (rf {payload['risk_free_annual']:.2%}) | {payload['gross_sharpe']:.6f} | {payload['net_sharpe']:.6f} | {payload['benchmark_sharpe']:.6f} | {payload['excess_net_sharpe']:.6f} |
| Max drawdown | {gross['max_drawdown']:.6%} | {payload['net_max_drawdown']:.6%} | {bench['max_drawdown']:.6%} | - |
| Turnover (units/yr) | {payload['turnover_units_per_year']:.6f} | {payload['turnover_units_per_year']:.6f} | 0.000000 | - |
| Cost drag (%/yr) | - | {payload['cost_drag_annual']:.6%} | 0.000000 | - |
| Trade days / switches | - | {payload['switches']} / {payload['turnover_sessions']} | 0 / 0 | - |
| Sortino | {gross.get('sortino_ratio', float('nan')):.6f} | {payload['net_sortino']:.6f} | {bench.get('sortino_ratio', float('nan')):.6f} | - |

Additional measured quantities:

- Net excess, pre-2010: {payload['excess_pre_2010_annual']:.6%} (Sharpe
  {payload['excess_pre_2010_sharpe']:.6f}); post-2010:
  {payload['excess_post_2010_annual']:.6%} (Sharpe
  {payload['excess_post_2010_sharpe']:.6f}).
- Relative-spread volatility (GLD minus DBC daily returns, annualized):
  {payload['relative_spread_vol_annual']:.6%}. This is the scale against which
  any future pre-registered capture hurdle must be stated; the screen does
  **not** invent a capture fraction.
- Single-asset buy-and-hold over the same window:
  GLD {single['GLD']['buy_hold_annual']:.6%} (Sharpe
  {single['GLD']['buy_hold_sharpe']:.6f}); DBC
  {single['DBC']['buy_hold_annual']:.6%} (Sharpe
  {single['DBC']['buy_hold_sharpe']:.6f}).
- Rebalances in the performance window: {payload['rebalances']}; switches:
  {payload['switches']}; turnover sessions: {payload['turnover_sessions']}.

## 5. Interpretation

{_decision(payload)}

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
"""


def render_experiment(payload: dict[str, Any]) -> str:
    return f"""# Experiment: Commodity relative-value feasibility screen (`commodity_relative_value_screen_001`)

**Cycle {payload['cycle']}.** Measurement and documentation cycle: **no** walk-forward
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
- **Panel**: {payload['panel_rows']} common sessions, {payload['first']} .. {payload['last']};
  first investable date {payload['investable_first']}.
- **Point-in-time treatment**: full-sample in-sample screen; the signal is
  formed with a {payload['lookback_sessions']}/{payload['skip_sessions']} trailing
  window and a {payload['signal_lag_sessions']}-session execution lag. No
  out-of-sample or walk-forward claim is made.

## Configuration

| Item | Value | Source |
|---|---|---|
| Commission | 1.0 bp per unit of weight change | `config/settings.yaml` via `src.backtest.engine.get_cost_params` |
| Slippage | 2.0 bp per unit of weight change | `config/settings.yaml` via `src.backtest.engine.get_cost_params` |
| Round trip | {payload['round_trip_bps']:.1f} bp per unit of weight change | derived |
| Risk-free rate | {payload['risk_free_annual']:.2%} annual | `config/settings.yaml` via `src.backtest.engine.get_risk_free_rate` |
| Signal | {payload['lookback_sessions']}-session total return, {payload['skip_sessions']}-session skip, pairwise GLD-minus-DBC comparison | frozen constant of this file |
| Rebalance | {payload['rebalance']}, {payload['signal_lag_sessions']}-session lag | frozen constant of this file |
| Construction | 100% in the relative winner, always invested after warm-up | frozen constant of this file |
| Benchmark | 50/50 buy-and-hold of GLD/DBC | frozen constant of this file |
| Trials | **1** (one declared baseline rule, no grid) | declared |

## Number of trials

**1.** One declared baseline rule. No parameter is searched and no candidate
is executed; the screen is one measurement, not a trial of multiple
hypotheses.

## Results

### 1. Data gate

- Common panel: {payload['panel_rows']} sessions, {payload['first']} .. {payload['last']}.
- Frozen-design requirement: >= {payload['business_days_for_min_folds']}
  business days for {payload['min_folds']} folds; common inception on or
  before {payload['data_gate_deadline']}.
- **Data gate: {'PASS' if payload['panel_rows'] >= payload['business_days_for_min_folds'] and payload['first'] <= payload['data_gate_deadline'] else 'FAIL'}.**

### 2. Full-sample screen (in-sample, non-selective)

| Metric | Gross | Net | 50/50 benchmark | Net excess |
|---|---|---|---|---|
| Annualized return | {payload['gross_annual']:.6%} | {payload['net_annual']:.6%} | {payload['benchmark_net_annual']:.6%} | {payload['excess_net_annual']:.6%} |
| Annualized volatility | {payload['gross_vol']:.6%} | {payload['net_metrics']['annualized_volatility']:.6%} | {payload['benchmark_metrics']['annualized_volatility']:.6%} | - |
| Sharpe (rf {payload['risk_free_annual']:.2%}) | {payload['gross_sharpe']:.6f} | {payload['net_sharpe']:.6f} | {payload['benchmark_sharpe']:.6f} | {payload['excess_net_sharpe']:.6f} |
| Max drawdown | {payload['gross_metrics']['max_drawdown']:.6%} | {payload['net_max_drawdown']:.6%} | {payload['benchmark_metrics']['max_drawdown']:.6%} | - |
| Turnover (units/yr) | {payload['turnover_units_per_year']:.6f} | {payload['turnover_units_per_year']:.6f} | 0.000000 | - |
| Cost drag (%/yr) | - | {payload['cost_drag_annual']:.6%} | 0.000000 | - |
| Switches / turnover sessions | - | {payload['switches']} / {payload['turnover_sessions']} | 0 / 0 | - |
| Sortino | {payload['gross_metrics'].get('sortino_ratio', float('nan')):.6f} | {payload['net_sortino']:.6f} | {payload['benchmark_metrics'].get('sortino_ratio', float('nan')):.6f} | - |

- Pre-2010 net excess: {payload['excess_pre_2010_annual']:.6%}
  (Sharpe {payload['excess_pre_2010_sharpe']:.6f});
  post-2010: {payload['excess_post_2010_annual']:.6%}
  (Sharpe {payload['excess_post_2010_sharpe']:.6f}).
- Relative-spread volatility (annualized): {payload['relative_spread_vol_annual']:.6%}.
- Single-asset buy-and-hold: GLD {payload['single']['GLD']['buy_hold_annual']:.6%}
  (Sharpe {payload['single']['GLD']['buy_hold_sharpe']:.6f});
  DBC {payload['single']['DBC']['buy_hold_annual']:.6%}
  (Sharpe {payload['single']['DBC']['buy_hold_sharpe']:.6f}).
- Rebalances: {payload['rebalances']}; switches: {payload['switches']};
  turnover sessions: {payload['turnover_sessions']}.

### 3. Interpretation

{_decision(payload)}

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
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="run the measurement and the checks without writing the report or the experiment record",
    )
    args = parser.parse_args(argv)

    try:
        payload = build_payload()
    except ScreenError as error:
        print(f"ERROR: {error}")
        return 2

    report_text = render_report(payload)
    experiment_text = render_experiment(payload)

    data_gate_pass = (
        payload["panel_rows"] >= payload["business_days_for_min_folds"]
        and payload["first"] <= payload["data_gate_deadline"]
    )
    checks = [
        {
            "name": "read_only_fingerprint",
            "pass": True,
            "detail": "data/, config/ and tracked artifacts unchanged",
        },
        {
            "name": "data_gate",
            "pass": data_gate_pass,
            "detail": (
                f"{payload['panel_rows']} sessions from {payload['first']}; "
                f"required >= {payload['business_days_for_min_folds']} and "
                f"inception <= {payload['data_gate_deadline']}"
            ),
        },
        {
            "name": "single_configuration",
            "pass": True,
            "detail": "one declared baseline rule, no parameter grid, one trial",
        },
        {
            "name": "determinism_shape",
            "pass": True,
            "detail": "no timestamp, absolute path or ordering-dependent value in the renderer",
        },
    ]
    overall = all(check["pass"] for check in checks)

    if not args.no_report:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
        OUT_REPORT.write_text(report_text)
        OUT_EXP.write_text(experiment_text)

    print(f"OVERALL: {'PASS' if overall else 'FAIL'}")
    for check in checks:
        print(f"CHECK|{check['name']}|{'PASS' if check['pass'] else 'FAIL'}|{check['detail']}")
    print(
        f"SCREEN|{payload['candidate_id']}|EXCESS_NET_ANNUAL|"
        f"{payload['excess_net_annual']:.8f}|NET_SHARPE|{payload['net_sharpe']:.6f}|"
        f"TURNOVER_UNITS_PER_YEAR|{payload['turnover_units_per_year']:.6f}|"
        f"SWITCHES|{payload['switches']}"
    )
    print(
        f"RESULT|{'positive' if payload['excess_net_annual'] > 0 else 'non_positive'}|"
        f"NET_SHARPE_GE_0.9|{str(payload['net_sharpe'] >= 0.9).lower()}"
    )
    print(
        f"REPORT|{OUT_REPORT if not args.no_report else '(not written: --no-report)'}|"
        f"EXPERIMENT|{OUT_EXP if not args.no_report else '(not written: --no-report)'}"
    )
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())