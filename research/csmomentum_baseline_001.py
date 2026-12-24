#!/usr/bin/env python3
"""Cross-sectional momentum baseline backtest on the S&P 500 panel.

Reads the locally cached panel ``data/raw/sp500/prices.parquet`` (no network)
and runs a 12-month lookback / 1-month hold cross-sectional momentum strategy:

* Signal: 12-month return excluding the most recent month (lookback=252,
  skip=21 trading days), computed with strictly lagged data.
* Selection: top decile long, bottom decile short, equal-weighted
  (dollar-neutral long/short), rebalanced monthly at month-end.
* Signal lag: positions formed at a month-end become effective the next
  trading day.
* Costs: fees 1 bps + spread 1 bps + slippage 0.5 bps = 2.5 bps per unit of
  daily turnover (absolute weight change).

Outputs ``research/experiments/csmomentum_baseline_001.md`` with gross and net
returns, Sharpe, CAGR, max drawdown, turnover and trade count for the full
sample and chronological train/validation/test splits.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PANEL_PATH = REPO_ROOT / "data" / "raw" / "sp500" / "prices.parquet"
REPORT_DIR = REPO_ROOT / "research" / "experiments"
REPORT_PATH = REPORT_DIR / "csmomentum_baseline_001.md"

# Strategy parameters (frozen baseline).
LOOKBACK_DAYS = 252  # ~12 months
SKIP_DAYS = 21  # ~1 month, avoids short-term reversal
TOP_FRACTION = 0.10  # top decile long / bottom decile short
PPY = 252  # trading days per year (equity convention)
RF_ANNUAL = 0.0  # canonical Sharpe convention (matches promotion gate)

# Cost model: fees 1bps + spread 1bps + slippage 0.5bps per unit turnover.
COMMISSION_BPS = 1.0
SPREAD_BPS = 1.0
SLIPPAGE_BPS = 0.5
TOTAL_COST_BPS = COMMISSION_BPS + SPREAD_BPS + SLIPPAGE_BPS  # 2.5 bps

# Chronological splits (mirrors repo convention).
TRAIN_END = "2009-12-31"
VAL_END = "2017-12-31"
TEST_START = "2018-01-01"


def _get_git_hash() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def load_panel(path: Path = PANEL_PATH) -> pd.DataFrame:
    """Load Close prices from the cached MultiIndex parquet panel.

    Columns are (field, ticker); this extracts the ``Close`` level and
    forward-fills within each symbol. No network access.
    """
    if not path.exists():
        raise FileNotFoundError(f"price panel not found: {path}")
    panel = pd.read_parquet(path)
    close = panel.xs("Close", level=0, axis=1)
    close.index = pd.to_datetime(close.index)
    if close.index.tz is None:
        close.index = close.index.tz_localize("UTC")
    else:
        close.index = close.index.tz_convert("UTC")
    close = close.sort_index().ffill()
    return close


def compute_momentum(prices: pd.DataFrame, lookback: int = LOOKBACK_DAYS,
                     skip: int = SKIP_DAYS) -> pd.DataFrame:
    """Per-asset 12-month return excluding the most recent month.

    momentum[t] = prices[t - skip] / prices[t - skip - lookback] - 1.
    All inputs are strictly lagged relative to signal formation time t.
    """
    if prices.empty:
        return prices
    shifted = prices.shift(skip)
    past = shifted.shift(lookback)
    return (shifted / past) - 1.0


def month_end_dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Last trading day of each calendar month present in *index*.

    Uses the original index labels (via ``groupby(...).tail(1).index``) so the
    returned timestamps are guaranteed members of *index* and keep its tz.
    """
    ser = pd.Series(range(len(index)), index=index)
    return ser.groupby([index.year, index.month]).tail(1).index


def build_cs_weights(close: pd.DataFrame, momentum: pd.DataFrame,
                     lookback: int = LOOKBACK_DAYS,
                     skip: int = SKIP_DAYS,
                     top_fraction: float = TOP_FRACTION) -> pd.DataFrame:
    """Long-short equal-weight cross-sectional momentum weights.

    At each month-end, assets are ranked by momentum; the top decile receives
    equal positive weight and the bottom decile equal negative weight
    (dollar-neutral). Weights are forward-held within the month and shifted
    by one day (signal computed on day t is effective on day t+1).
    """
    weights = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    rebalance_dates = month_end_dates(close.index)

    for rb in rebalance_dates:
        if rb not in momentum.index:
            continue
        m = momentum.loc[rb].dropna()
        if m.empty:
            continue
        n_select = max(1, round(len(m) * top_fraction))
        if n_select < 1:
            continue
        top = m.nlargest(n_select)
        bottom = m.nsmallest(n_select)

        new_w = pd.Series(0.0, index=close.columns, dtype=float)
        if len(top) > 0:
            new_w[top.index] = 1.0 / len(top)
        if len(bottom) > 0:
            new_w[bottom.index] = -1.0 / len(bottom)
        weights.loc[rb] = new_w

    # Hold constant within the month, then apply one-day signal lag.
    weights = weights.ffill().shift(1).fillna(0.0)
    return weights


def portfolio_returns(close: pd.DataFrame, weights: pd.DataFrame) -> pd.Series:
    """Daily gross portfolio returns = sum(weights * asset returns)."""
    daily_ret = close.pct_change().fillna(0.0)
    common = close.index.intersection(weights.index)
    close = close.loc[common]
    weights = weights.loc[common]
    return (weights * daily_ret).sum(axis=1)


def turnover_series(weights: pd.DataFrame) -> pd.Series:
    """Daily turnover = sum of absolute weight changes."""
    return weights.diff().abs().sum(axis=1)


def apply_costs(gross: pd.Series, turnover: pd.Series, cost_bps: float) -> pd.Series:
    """Net returns = gross - turnover * cost_bps."""
    cost = turnover * (cost_bps / 10000.0)
    return gross - cost


def compute_metrics(returns: pd.Series, ppy: int = PPY,
                    rf_annual: float = RF_ANNUAL) -> dict:
    """Performance metrics for a return series (canonical Sharpe, rf=0)."""
    if returns is None or returns.empty:
        return {}
    n = len(returns)
    if n == 0:
        return {}
    ann_return = (1 + returns).prod() ** (ppy / n) - 1
    ann_vol = returns.std() * np.sqrt(ppy) if n > 1 else 0.0
    if n > 1 and float(np.ptp(returns.to_numpy())) == 0.0:
        ann_vol = 0.0
    sharpe = (ann_return - rf_annual) / ann_vol if ann_vol > 0 else 0.0
    cum = (1 + returns).cumprod()
    running_max = cum.expanding().max()
    drawdown = (cum / running_max) - 1.0
    max_drawdown = float(drawdown.min())
    cum_return = float(cum.iloc[-1] - 1.0)
    cagr = float((1 + cum_return) ** (ppy / n) - 1) if n > 0 else 0.0
    return {
        "total_return": float(cum_return),
        "cagr": cagr,
        "annualized_return": float(ann_return),
        "annualized_volatility": float(ann_vol),
        "sharpe_ratio": float(sharpe),
        "max_drawdown": max_drawdown,
    }


def format_metrics_block(label: str, m: dict, turnover: float,
                         trade_count: int) -> str:
    if not m:
        return f"### {label}\n(no data)\n\n"
    return (
        f"### {label}\n"
        f"- Total return: {m['total_return']:.2%}\n"
        f"- CAGR: {m['cagr']:.2%}\n"
        f"- Annualized return: {m['annualized_return']:.2%}\n"
        f"- Annualized volatility: {m['annualized_volatility']:.2%}\n"
        f"- Sharpe (rf={RF_ANNUAL:.0%}): {m['sharpe_ratio']:.4f}\n"
        f"- Max drawdown: {m['max_drawdown']:.2%}\n"
        f"- Annualized turnover: {turnover:.2f}x\n"
        f"- Trade count: {trade_count}\n\n"
    )


def generate_report(close: pd.DataFrame, weights: pd.DataFrame,
                    gross: pd.Series, net: pd.Series,
                    gross_turnover: float, net_turnover: float,
                    gross_trades: int, net_trades: int,
                    periods: dict, path: Path = REPORT_PATH) -> Path:
    today = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    gross_full = compute_metrics(gross)
    net_full = compute_metrics(net)
    gross_split = {k: compute_metrics(v["gross_returns"]) for k, v in periods.items()}
    net_split = {k: compute_metrics(v["net_returns"]) for k, v in periods.items()}

    lines: list[str] = []
    lines.append("# Experiment: csmomentum_baseline_001 — Cross-Sectional Momentum (S&P 500)")
    lines.append("")
    lines.append("## Metadata")
    lines.append("- Data: `data/raw/sp500/prices.parquet` (42 S&P 500 tickers, 1990-01-02 to 2024-12-30)")
    lines.append(f"- Universe: {close.shape[1]} tickers")
    lines.append(f"- Code revision: {_get_git_hash()}")
    lines.append(f"- Generated: {today}")
    lines.append("")
    lines.append("## Parameters (Baseline - Fixed)")
    lines.append(f"- Lookback: {LOOKBACK_DAYS} trading days (~12 months)")
    lines.append(f"- Skip: {SKIP_DAYS} trading days (~1 month)")
    lines.append(f"- Selection: top {TOP_FRACTION:.0%} long / bottom {TOP_FRACTION:.0%} short, equal-weighted")
    lines.append("- Rebalancing: monthly at month-end, one-day signal lag")
    lines.append(f"- Cost model: fees 1 bps + spread 1 bps + slippage 0.5 bps = {TOTAL_COST_BPS} bps per unit turnover")
    lines.append(f"- Sharpe convention: canonical, risk-free {RF_ANNUAL:.0%} annual, {PPY} periods/year")
    lines.append("")
    lines.append("## Full Sample")
    lines.append("### Gross (before costs)")
    lines.append(format_metrics_block("Gross — Full Sample", gross_full, gross_turnover, gross_trades))
    lines.append("### Net (after costs)")
    lines.append(format_metrics_block("Net — Full Sample", net_full, net_turnover, net_trades))
    lines.append("")
    lines.append("## Chronological Splits")
    lines.append(f"- Train: ≤ {TRAIN_END}")
    lines.append(f"- Validation: 2010-01-01 to {VAL_END}")
    lines.append(f"- Test: ≥ {TEST_START}")
    lines.append("")
    for period in ("train", "validation", "test"):
        g = gross_split.get(period, {})
        n = net_split.get(period, {})
        t_ret = periods[period]["gross_returns"]
        t_w = periods[period]["weights"].reindex(t_ret.index).fillna(0.0)
        g_turn = float(turnover_series(t_w).sum() / len(t_ret) * PPY) if len(t_ret) else 0.0
        g_trades = int((turnover_series(t_w) > 1e-10).sum())
        lines.append(f"### {period.title()}")
        lines.append(format_metrics_block("Gross", g, g_turn, g_trades))
        lines.append(format_metrics_block("Net", n, g_turn, g_trades))
    lines.append("")
    lines.append("## Cost Assumptions")
    lines.append("| Component | Value |")
    lines.append("|-----------|-------|")
    lines.append(f"| Commission | {COMMISSION_BPS} bps |")
    lines.append(f"| Spread | {SPREAD_BPS} bps |")
    lines.append(f"| Slippage | {SLIPPAGE_BPS} bps |")
    lines.append(f"| Total round-trip cost | {TOTAL_COST_BPS} bps per unit turnover |")
    lines.append("")
    lines.append("Costs applied per day proportional to absolute weight change (turnover).")
    lines.append("")
    lines.append("## Reproduction Commands")
    lines.append("```bash")
    lines.append("# From repository root")
    lines.append("python3 research/csmomentum_baseline_001.py")
    lines.append("```")
    lines.append("")
    lines.append("---")
    lines.append("*Report generated by research/csmomentum_baseline_001.py*")
    lines.append(f"*{today}*")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return path


def main() -> int:
    close = load_panel()
    momentum = compute_momentum(close, lookback=LOOKBACK_DAYS, skip=SKIP_DAYS)
    weights = build_cs_weights(close, momentum)

    gross = portfolio_returns(close, weights)
    turnover = turnover_series(weights)
    net = apply_costs(gross, turnover, TOTAL_COST_BPS)

    gross_turnover = float(turnover.sum() / len(gross) * PPY) if len(gross) else 0.0
    gross_trades = int((turnover > 1e-10).sum())

    # Chronological splits (gross and net returns per period).
    train_end = pd.Timestamp(TRAIN_END, tz="UTC")
    val_end = pd.Timestamp(VAL_END, tz="UTC")
    periods = {
        "train": {
            "gross_returns": gross[gross.index <= train_end],
            "net_returns": net[net.index <= train_end],
            "weights": weights[weights.index <= train_end],
        },
        "validation": {
            "gross_returns": gross[(gross.index > train_end) & (gross.index <= val_end)],
            "net_returns": net[(net.index > train_end) & (net.index <= val_end)],
            "weights": weights[(weights.index > train_end) & (weights.index <= val_end)],
        },
        "test": {
            "gross_returns": gross[gross.index > val_end],
            "net_returns": net[net.index > val_end],
            "weights": weights[weights.index > val_end],
        },
    }

    report_path = generate_report(
        close=close, weights=weights, gross=gross, net=net,
        gross_turnover=gross_turnover, net_turnover=gross_turnover,
        gross_trades=gross_trades, net_trades=gross_trades,
        periods=periods,
    )

    net_full = compute_metrics(net)
    print(f"Report saved to: {report_path}")
    print(
        f"Full sample — Net: CAGR {net_full.get('cagr', 0):.2%} | "
        f"Sharpe {net_full.get('sharpe_ratio', 0):.4f} | "
        f"MaxDD {net_full.get('max_drawdown', 0):.2%} | "
        f"Trades {gross_trades}"
    )
    print(
        f"Test (OOS) — Net Sharpe: {compute_metrics(periods['test']['net_returns']).get('sharpe_ratio', 0):.4f} | "
        f"Trades: {int((turnover_series(periods['test']['weights']) > 1e-10).sum())}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
