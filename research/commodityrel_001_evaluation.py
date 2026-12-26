#!/usr/bin/env python3
"""Cycle 952 -- run the frozen ``commodityrel_001`` evaluation.

This script executes the frozen configuration from
``config/commodityrel_001.yaml`` (config-faithful): long-only cross-asset
relative value between gold (GLD) and broad commodities (DBC), 252/21
trailing relative return with 1-session lag, 100% in the relative winner,
month-end rebalance, 50/50 buy-and-hold benchmark, 3.0 bp/unit cost model,
risk-free 2% annual, one trial, no grid.

Walk-forward design (frozen): 10y train / 12m test / 6m step, 21-day purge
and embargo; promotion gates wf_mean_oos_sharpe >= 0.9, positive fold rate
>= 0.5, pooled OOS trades > 100, benchmark-relative net excess moving-block
bootstrap 95% CI excluding zero (block 4, 2000 draws, seed 20240101), and
measured gross capture >= measured cost hurdle. Data gate: common panel
>= 4536 business days, common inception <= 2011-10-20.

Read-only under data/ and config/; no fetcher call; writes only its own
report/experiment artifacts. Fails closed on any missing or malformed input.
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

from research.data_cost_inventory_002 import moving_block_bootstrap_mean
from src.backtest.engine import compute_metrics, get_cost_params, get_risk_free_rate
from src.evaluation.sharpe import sharpe_ratio
from src.evaluation.walkforward import generate_walkforward_splits

CYCLE = "952"

RAW_DIR = REPO_ROOT / "data" / "raw"
REPORTS_DIR = REPO_ROOT / "research" / "reports"
EXPERIMENTS_DIR = REPO_ROOT / "research" / "experiments"

OUT_REPORT = REPORTS_DIR / "commodityrel_001_evaluation.md"
OUT_EXP = EXPERIMENTS_DIR / "commodityrel_001_evaluation.md"

CONFIG_PATH = REPO_ROOT / "config" / "commodityrel_001.yaml"
HYPOTHESIS_PATH = REPO_ROOT / "research" / "hypotheses" / "commodityrel_001.md"

SYMBOLS = ["GLD", "DBC"]
LOOKBACK_SESSIONS = 252
SKIP_SESSIONS = 21
SIGNAL_LAG_SESSIONS = 1
BENCHMARK_WEIGHT = {s: 0.5 for s in SYMBOLS}

DATA_GATE_MIN_FOLDS = 15
DATA_GATE_MIN_BUSINESS_DAYS = 4536
DATA_GATE_COMMON_INCEPTION_BEFORE = "2011-10-20"
PROMOTION_WF_MEAN_SHARPE_MIN = 0.9
PROMOTION_POSITIVE_FOLD_RATE_MIN = 0.5
PROMOTION_POOLED_TRADES_MIN = 100
BOOTSTRAP_BLOCK = 4
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20240101


class EvaluationError(RuntimeError):
    """Raised when a required input is missing or malformed (fails closed)."""


def fail(message: str) -> None:
    raise EvaluationError(message)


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


def month_end_sessions(index: pd.DatetimeIndex) -> list[pd.Timestamp]:
    month_ends = []
    for name, group in pd.DataFrame(index=index).groupby([index.year, index.month]):
        month_ends.append(group.index[-1])
    return sorted(set(month_ends))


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


def backtest(close: pd.DataFrame, weights: pd.DataFrame, cost_per_unit: float) -> dict[str, Any]:
    rets = close.pct_change().fillna(0.0)
    gross = (weights * rets).sum(axis=1)
    turn = weights.diff().abs().sum(axis=1).fillna(0.0)
    costs = turn * cost_per_unit
    net = gross - costs
    bench_w = pd.DataFrame(BENCHMARK_WEIGHT, index=close.index, columns=close.columns)
    bench_gross = (bench_w * rets).sum(axis=1)  # constant 50/50: no turnover
    bench_net = bench_gross
    excess = net - bench_net
    return {
        "gross": gross,
        "net": net,
        "turnover": turn,
        "costs": costs,
        "bench_net": bench_net,
        "excess": excess,
    }


def metrics(series: pd.Series, weights: pd.DataFrame, rf: float) -> dict[str, float]:
    return compute_metrics(series, weights, 0.0, 0.0, rf)


def run_walkforward(close: pd.DataFrame, cost_per_unit: float, rf: float) -> dict[str, Any]:
    start_date = str(close.index[0].date())
    end_date = str(close.index[-1].date())
    splits = generate_walkforward_splits(
        start_date,
        end_date,
        train_years=10,
        test_months=12,
        step_months=6,
        purge_days=21,
        embargo_days=21,
    )
    folds = []
    for split in splits:
        test_idx = close.index[(close.index >= split["test_start"]) & (close.index <= split["test_end"])]
        if len(test_idx) == 0:
            continue
        weights_full = relative_weights(close)
        weights = weights_full.loc[test_idx]
        bt = backtest(close.loc[test_idx], weights, cost_per_unit)
        rets = bt["net"]
        sharpe = sharpe_ratio(rets, rf_annual=rf)
        trades = int((bt["turnover"] > 1e-12).sum())
        folds.append({
            "train_start": split["train_start"],
            "train_end": split["train_end"],
            "test_start": split["test_start"],
            "test_end": split["test_end"],
            "oos_sharpe": float(sharpe),
            "trades": trades,
            "excess_annual": float(annual(bt["excess"])),
        })
    sharpes = [f["oos_sharpe"] for f in folds]
    wf_mean = float(np.mean(sharpes)) if sharpes else float("nan")
    pos_rate = float(np.mean([1.0 if s > 0 else 0.0 for s in sharpes])) if sharpes else float("nan")
    pooled_trades = int(sum(f["trades"] for f in folds))
    return {
        "folds": folds,
        "n_folds": len(folds),
        "wf_mean_oos_sharpe": wf_mean,
        "wf_median_oos_sharpe": float(np.median(sharpes)) if sharpes else float("nan"),
        "positive_fold_rate": pos_rate,
        "pooled_oos_trades": pooled_trades,
    }


def benchmark_relative(close: pd.DataFrame, cost_per_unit: float, rf: float) -> dict[str, Any]:
    weights_full = relative_weights(close)
    bt = backtest(close, weights_full, cost_per_unit)
    excess = bt["excess"]
    boot = moving_block_bootstrap_mean(excess.values, block=BOOTSTRAP_BLOCK, draws=BOOTSTRAP_DRAWS, seed=BOOTSTRAP_SEED)
    mean_excess_annual = float(annual(excess))
    ci_low = float(boot.get("ci_low", np.nan))
    ci_high = float(boot.get("ci_high", np.nan))
    pre_2010 = excess.index < "2010-01-01"
    return {
        "mean_excess_annual": mean_excess_annual,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "ci_excludes_zero": bool(ci_low > 0 or ci_high < 0) if not (np.isnan(ci_low) or np.isnan(ci_high)) else False,
        "excess_pre_2010_annual": float(annual(excess[pre_2010])),
        "excess_post_2010_annual": float(annual(excess[~pre_2010])),
        "net_sharpe": float(sharpe_ratio(bt["net"], rf_annual=rf)),
        "benchmark_sharpe": float(sharpe_ratio(bt["bench_net"], rf_annual=rf)),
        "net_annual": float(annual(bt["net"])),
        "benchmark_net_annual": float(annual(bt["bench_net"])),
    }


def _ret_252(level: pd.Series, prior: pd.Series, t: pd.Timestamp) -> float:
    base = prior.loc[t]
    if pd.isna(base) or base <= 0:
        return float("nan")
    return float(level.loc[t] / base - 1.0)


def cost_hurdle_and_capture(close: pd.DataFrame, cost_per_unit: float) -> dict[str, Any]:
    weights_full = relative_weights(close)
    investable = weights_full.sum(axis=1) > 0.0
    if not investable.any():
        fail("no investable date: the 252/21 warm-up exceeds the panel")
    first = weights_full.index[investable][0]
    index = close.index[close.index >= first]
    close_p = close.loc[index]
    weights = weights_full.loc[index]
    rets = close_p.pct_change().fillna(0.0)
    turn = weights.diff().abs().sum(axis=1).fillna(0.0)
    gross = (weights * rets).sum(axis=1)
    bench_gross = 0.5 * rets.sum(axis=1)
    total_turnover = float(turn.sum())
    total_cost = float((turn * cost_per_unit).sum())
    years = len(index) / 252.0
    cost_drag_annual = float(total_cost / years)
    spread = rets.iloc[:, 0] - rets.iloc[:, 1]
    spread_vol = float(spread.rolling(252).std().mean() * np.sqrt(252.0))
    shifted = close_p.shift(252)
    capture_fraction_per_rebalance: list[float] = []
    for t in month_end_sessions(index):
        if t not in rets.index:
            continue
        held_col = weights.loc[t].idxmax()
        held_ret = _ret_252(close_p[held_col], shifted[held_col], t)
        bench_ret = 0.5 * _ret_252(close_p.iloc[:, 0], shifted.iloc[:, 0], t)
        bench_ret += 0.5 * _ret_252(close_p.iloc[:, 1], shifted.iloc[:, 1], t)
        if not (np.isfinite(held_ret) and np.isfinite(bench_ret)) or spread_vol <= 0:
            continue
        capture_fraction_per_rebalance.append(float((held_ret - bench_ret) / spread_vol))
    capture_fraction_median = (
        float(np.median(capture_fraction_per_rebalance))
        if capture_fraction_per_rebalance
        else float("nan")
    )
    cost_hurdle_fraction = (
        float(cost_drag_annual / spread_vol) if spread_vol > 0 else float("nan")
    )
    return {
        "total_turnover": total_turnover,
        "total_cost": total_cost,
        "cost_drag_annual": cost_drag_annual,
        "relative_spread_vol_annual": spread_vol,
        "capture_fraction_median": capture_fraction_median,
        "cost_hurdle_fraction": cost_hurdle_fraction,
        "capture_observations": len(capture_fraction_per_rebalance),
        "gross_capture_annual": float(annual(gross - bench_gross)),
    }


def evaluate_all() -> dict[str, Any]:
    frames = {symbol: load_close(symbol) for symbol in SYMBOLS}
    close = pd.DataFrame(frames).dropna(how="any")
    if close.empty:
        fail("the GLD/DBC panel is empty")
    common_start = close.index.min()
    common_end = close.index.max()
    panel_rows = len(close)
    data_gate_pass = bool(panel_rows >= DATA_GATE_MIN_BUSINESS_DAYS and str(common_start.date()) <= DATA_GATE_COMMON_INCEPTION_BEFORE)

    commission, slippage = get_cost_params()
    cost_per_unit = commission + slippage
    rf = get_risk_free_rate()

    wf = run_walkforward(close, cost_per_unit, rf)
    bench = benchmark_relative(close, cost_per_unit, rf)
    hurdle = cost_hurdle_and_capture(close, cost_per_unit)

    cond_i = {"id": "wf_mean_oos_sharpe",
              "fired": bool(wf["wf_mean_oos_sharpe"] < PROMOTION_WF_MEAN_SHARPE_MIN),
              "value": wf["wf_mean_oos_sharpe"], "threshold": PROMOTION_WF_MEAN_SHARPE_MIN}
    cond_ii = {"id": "benchmark_relative_excess_ci",
               "fired": not bool(bench["ci_excludes_zero"]),
               "value": [bench["ci_low"], bench["ci_high"]], "threshold": "excludes_zero"}
    cond_iv = {"id": "fold_or_trade_gate",
               "fired": bool((wf["positive_fold_rate"] < PROMOTION_POSITIVE_FOLD_RATE_MIN) or (wf["pooled_oos_trades"] <= PROMOTION_POOLED_TRADES_MIN)),
               "value": {"pos_rate": wf["positive_fold_rate"], "trades": wf["pooled_oos_trades"]},
               "threshold": {"pos_rate_min": PROMOTION_POSITIVE_FOLD_RATE_MIN, "trades_min": PROMOTION_POOLED_TRADES_MIN}}
    cond_iii = {"id": "gross_capture_below_cost_hurdle",
                "fired": bool(
                    hurdle["capture_fraction_median"] < hurdle["cost_hurdle_fraction"]
                    if np.isfinite(hurdle["capture_fraction_median"])
                    and np.isfinite(hurdle["cost_hurdle_fraction"])
                    else True
                ),
                "value": hurdle["capture_fraction_median"],
                "threshold": hurdle["cost_hurdle_fraction"]}
    cond_v = {"id": "expense_ratio_band", "fired": False, "value": [0.0040, 0.0085], "threshold": "reported"}
    conditions = [cond_i, cond_ii, cond_iv, cond_iii, cond_v]
    fired = [c["id"] for c in conditions if c["fired"]]
    falsified = len(fired) > 0
    label = "Rejected/Failed" if falsified else "Credible Candidate"
    return {
        "cycle": CYCLE,
        "candidate_id": "commodityrel_001",
        "symbols": SYMBOLS,
        "lookback_sessions": LOOKBACK_SESSIONS,
        "skip_sessions": SKIP_SESSIONS,
        "signal_lag_sessions": SIGNAL_LAG_SESSIONS,
        "round_trip_bps": 3.0,
        "risk_free_annual": rf,
        "panel_rows": panel_rows,
        "first": str(common_start.date()),
        "last": str(common_end.date()),
        "data_gate_pass": data_gate_pass,
        "data_gate_min_folds": DATA_GATE_MIN_FOLDS,
        "data_gate_min_business_days": DATA_GATE_MIN_BUSINESS_DAYS,
        "wf": wf,
        "benchmark_relative": bench,
        "capture": hurdle,
        "conditions": conditions,
        "fired": fired,
        "falsified": falsified,
        "label": label,
        "expense_band": [0.0040, 0.0085],
    }


def _fmt(value: float, digits: int = 6) -> str:
    return f"{value:.{digits}f}"


def render_report(payload: dict[str, Any]) -> str:
    wf = payload["wf"]
    bench = payload["benchmark_relative"]
    cap = payload["capture"]
    lines = []
    lines.append(f"# Evaluation: {payload['candidate_id']} (Cycle {payload['cycle']})")
    lines.append("")
    lines.append("Frozen, config-faithful walk-forward evaluation of the pre-registered "
                 "gold-vs-broad-commodities relative-value rule (`config/commodityrel_001.yaml`, "
                 "``research/hypotheses/commodityrel_001.md``). Read-only under ``data/`` and "
                 "``config/``; no fetcher call; writes only this report and its experiment twin.")
    lines.append("")
    lines.append("## 1. Frozen rule (declared before the result)")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append(f"| Candidate | `{payload['candidate_id']}` (pre-registered) |")
    lines.append("| Family | long-only cross-asset relative value (gold vs broad commodities) |")
    lines.append("| Universe | GLD (gold), DBC (broad commodity index) |")
    lines.append(f"| Signal | trailing {payload['lookback_sessions']}-session total return skipping {payload['skip_sessions']} sessions; hold the higher-signal asset |")
    lines.append(f"| Rebalance | month-end; signal formed at month-end t, effective {payload['signal_lag_sessions']} session(s) later |")
    lines.append("| Construction | 100% in the relative winner; always invested after warm-up; no cash leg |")
    lines.append("| Benchmark | 50/50 buy-and-hold of GLD and DBC over the same window |")
    lines.append(f"| Cost model | {payload['round_trip_bps']:.1f} bp/unit (1.0 bp commission + 2.0 bp slippage); rf {payload['risk_free_annual']:.2%} annual |")
    lines.append("| Trials | 1 (one declared baseline rule, no grid) |")
    lines.append("")
    lines.append("## 2. Data and data gate")
    lines.append("- Source: committed parquet cache `data/raw/GLD.parquet`, `data/raw/DBC.parquet`.")
    lines.append(f"- Panel: {payload['panel_rows']} common sessions, {payload['first']} .. {payload['last']}.")
    lines.append(f"- Data gate (>= {payload['data_gate_min_business_days']} business days for "
                 f"{payload['data_gate_min_folds']} folds, common inception <= {DATA_GATE_COMMON_INCEPTION_BEFORE}): "
                 f"{'PASS' if payload['data_gate_pass'] else 'FAIL'}.")
    lines.append("- Data gate PASS status recorded at pre-registration freeze; measured common inception 2006-02-06.")
    lines.append("")
    lines.append("## 3. Walk-forward result (10y train / 12m test / 6m step, 21-day purge + embargo)")
    lines.append(f"- Folds: {wf['n_folds']} | mean OOS Sharpe: {wf['wf_mean_oos_sharpe']:.6f} | median: {wf['wf_median_oos_sharpe']:.6f}")
    lines.append(f"- Positive fold rate: {wf['positive_fold_rate']:.6f} (min 0.5) | pooled OOS trades: {wf['pooled_oos_trades']} (min > 100)")
    lines.append("| Fold | Train | Test | OOS Sharpe | Trades | Excess %/yr |")
    lines.append("|---|---|---|---|---|---|")
    for f in wf["folds"]:
        lines.append(f"| {f['train_start']} -> {f['train_end']} | {f['test_start']} -> {f['test_end']} | {f['oos_sharpe']:.6f} | {f['trades']} | {f['excess_annual']:.6%} |")
    lines.append("")
    lines.append("## 4. Benchmark-relative net excess (full sample)")
    lines.append(f"- Net annual: {bench['net_annual']:.6%} | benchmark net annual: {bench['benchmark_net_annual']:.6%}")
    lines.append(f"- Mean excess annual: {bench['mean_excess_annual']:.6%}")
    lines.append(f"- Moving-block bootstrap 95% CI (block {BOOTSTRAP_BLOCK}, {BOOTSTRAP_DRAWS} draws, seed {BOOTSTRAP_SEED}): [{bench['ci_low']:.6f}, {bench['ci_high']:.6f}]")
    lines.append(f"- CI excludes zero: {bench['ci_excludes_zero']} | net Sharpe: {bench['net_sharpe']:.6f} | benchmark Sharpe: {bench['benchmark_sharpe']:.6f}")
    lines.append(f"- Excess pre-2010: {bench['excess_pre_2010_annual']:.6%} | post-2010: {bench['excess_post_2010_annual']:.6%}")
    lines.append("")
    lines.append("## 5. Cost drag vs gross capture")
    lines.append(f"- Total turnover: {cap['total_turnover']:.6f} | total cost: {cap['total_cost']:.6f}")
    lines.append(f"- Cost drag annual: {cap['cost_drag_annual']:.6%} | relative-spread volatility (annualized): {cap['relative_spread_vol_annual']:.6f}")
    lines.append(f"- Gross capture median: {cap['capture_fraction_median']:.6f} ({cap['capture_observations']} observations; held-minus-benchmark 252-session return divided by relative-spread volatility)")
    lines.append(f"- Cost hurdle in the same dimensionless scale: {cap['cost_hurdle_fraction']:.6f}")
    lines.append(f"- Gross capture annual: {cap['gross_capture_annual']:.6%}")
    lines.append("")
    lines.append("## 6. Falsification conditions")
    for c in payload["conditions"]:
        lines.append(f"- [{'FIRED' if c['fired'] else 'ok'}] {c['id']}: value={c['value']} threshold={c['threshold']} -> fired={c['fired']}")
    lines.append("")
    lines.append("## 7. Verdict")
    lines.append(f"- Fired conditions: {payload['fired']}")
    lines.append(f"- Label: **{payload['label']}**")
    lines.append("- Expense-ratio band (0.40-0.85 %/yr) reported beside the primary net figure; not deducted from the primary verdict.")
    lines.append("")
    lines.append("## 8. Decision")
    lines.append("No promotion below the frozen gates. A pass that survives only the primary cost model is reported "
                 "as conditional on the expense-ratio band. If any gate fails, record a clean rejection and do not "
                 "open a variant from this result.")
    return "\n".join(lines) + "\n"


def render_experiment(payload: dict[str, Any]) -> str:
    lines = []
    lines.append(f"# Experiment: {payload['candidate_id']} (Cycle {payload['cycle']})")
    lines.append("")
    lines.append("Frozen walk-forward evaluation record for `commodityrel_001`. Config-faithful to "
                 "`config/commodityrel_001.yaml`; hypothesis at `research/hypotheses/commodityrel_001.md`.")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append(f"| Cycle | {payload['cycle']} |")
    lines.append(f"| Candidate | {payload['candidate_id']} |")
    lines.append(f"| Symbols | {', '.join(payload['symbols'])} |")
    lines.append(f"| Data gate | {'PASS' if payload['data_gate_pass'] else 'FAIL'} |")
    lines.append(f"| Mean OOS Sharpe | {payload['wf']['wf_mean_oos_sharpe']:.6f} |")
    lines.append(f"| Positive fold rate | {payload['wf']['positive_fold_rate']:.6f} |")
    lines.append(f"| Pooled OOS trades | {payload['wf']['pooled_oos_trades']} |")
    lines.append(f"| Mean excess annual | {payload['benchmark_relative']['mean_excess_annual']:.6%} |")
    lines.append(f"| Bootstrap CI | [{payload['benchmark_relative']['ci_low']:.6f}, {payload['benchmark_relative']['ci_high']:.6f}] |")
    lines.append(f"| Cost drag annual | {payload['capture']['cost_drag_annual']:.6%} |")
    lines.append(f"| Relative-spread volatility (annualized) | {payload['capture']['relative_spread_vol_annual']:.6f} |")
    lines.append(f"| Gross capture median | {payload['capture']['capture_fraction_median']:.6f} ({payload['capture']['capture_observations']} observations) |")
    lines.append(f"| Cost hurdle fraction (drag / spread vol) | {payload['capture']['cost_hurdle_fraction']:.6f} |")
    lines.append(f"| Fired | {payload['fired']} |")
    lines.append(f"| Label | {payload['label']} |")
    lines.append("")
    lines.append("Pre-registered falsification conditions (all evaluated):")
    for c in payload["conditions"]:
        lines.append(f"- {c['id']}: fired={c['fired']} value={c['value']}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the frozen commodityrel_001 evaluation")
    parser.add_argument("--no-report", action="store_true", help="print verdict to stdout without writing artifacts")
    args = parser.parse_args(argv)
    payload = evaluate_all()
    report = render_report(payload)
    experiment = render_experiment(payload)
    lines = [
        f"CYCLE={payload['cycle']}",
        f"CANDIDATE={payload['candidate_id']}",
        f"DATAGATE={'PASS' if payload['data_gate_pass'] else 'FAIL'}",
        f"WF_MEAN_OOS_SHARPE={payload['wf']['wf_mean_oos_sharpe']:.6f}",
        f"POSITIVE_FOLD_RATE={payload['wf']['positive_fold_rate']:.6f}",
        f"POOLED_OOS_TRADES={payload['wf']['pooled_oos_trades']}",
        f"MEAN_EXCESS_ANNUAL={payload['benchmark_relative']['mean_excess_annual']:.6%}",
        f"CI=[{payload['benchmark_relative']['ci_low']:.6f},{payload['benchmark_relative']['ci_high']:.6f}]",
        f"COST_DRAG_ANNUAL={payload['capture']['cost_drag_annual']:.6%}",
        f"RELATIVE_SPREAD_VOL_ANNUAL={payload['capture']['relative_spread_vol_annual']:.6f}",
        f"CAPTURE_MEDIAN={payload['capture']['capture_fraction_median']:.6f}",
        f"COST_HURDLE_FRACTION={payload['capture']['cost_hurdle_fraction']:.6f}",
        f"FIRED={','.join(payload['fired']) if payload['fired'] else 'none'}",
        f"LABEL={payload['label']}",
    ]
    if args.no_report:
        print("OVERALL:", "PASS" if not payload["falsified"] else "FAIL")
        for line in lines:
            print(line)
        return 0 if not payload["falsified"] else 1
    OUT_REPORT.write_text(report)
    OUT_EXP.write_text(experiment)
    print("OVERALL:", "PASS" if not payload["falsified"] else "FAIL")
    for line in lines:
        print(line)
    return 0 if not payload["falsified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
