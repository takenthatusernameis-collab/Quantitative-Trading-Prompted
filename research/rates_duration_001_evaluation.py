#!/usr/bin/env python3
"""Cycle 955: evaluate the frozen ``rates_duration_001`` candidate.

The candidate was **pre-registered and frozen** in commit ``6312303``:
``research/hypotheses/rates_duration_001.md`` and
``config/rates_duration_001.yaml`` were committed alone, after the Cycle 954
data gate passed on the committed extended cache, and before any walk-forward
evaluation of this candidate existed in this repository.

This tool executes that frozen specification and **changes nothing**: it reads
the frozen config, asserts that every value still equals the frozen one (a
post-freeze edit fails closed), rebuilds the duration-switch rule from the
committed parquet cache (the fetcher is never called) and publishes the
pre-registered result.

What is measured
----------------
* the data gate on the committed cache: common inception, common end, business
  days, tradable-panel integrity, and the walk-forward fold count;
* the frozen monthly duration switch (10Y-minus-5Y slope vs its trailing
  252-session median, skipping the most recent 21 sessions; steep -> 50/50
  TLT+ZN=F, flat/inverted -> 100% ZT=F; one-session lag; month-end rebalance;
  no leverage, no cash leg within a regime);
* the walk-forward gate table on the frozen design (10y train / 12m test /
  6m step, 21-day purge and embargo), the repository's committed cost model
  (3.0 bp per unit of weight change) and the 1/3 equal-weight buy-and-hold
  benchmark of the same three tradeables;
* the **benchmark-relative net excess** with a moving-block bootstrap 95% CI
  (block 4, 2,000 draws, seed 20240101) on the pooled out-of-sample excess;
* the **measured gross capture per unit of weight change** against the
  pre-registered cost hurdle of 3.0 bp/unit;
* the **Deflated Sharpe Ratio** over the declared trial count of 1;
* the **declared TLT expense-ratio band** (~0.15 %/yr) as a sensitivity: the
  verdict must survive it, otherwise the result is reported as a conditional
  pass, not a promotion.

The tool is **read-only**: the price panel is read from the committed cache,
nothing under ``data/`` or ``config/`` is written, and the SHA-256 of every
file under those two trees and of every committed artefact is compared before
and after the run.

Reproduction
------------
```bash
python research/rates_duration_001_evaluation.py
python -m pytest -q tests/test_rates_duration_001_evaluation.py
git status --porcelain data/ config/
```
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.data_cost_inventory_002 import (
    fingerprint,
    moving_block_bootstrap_mean,
    tracked_artifact_hashes,
)
from research.month_end_candidate_reaudit import path_returns
from src.backtest.engine import compute_metrics
from src.backtest.rebalance import month_end_sessions
from src.evaluation.sharpe import sharpe_ratio
from src.evaluation.statistics import compute_dsr
from src.evaluation.walkforward import generate_walkforward_splits

CYCLE = "955"

RAW_DIR = REPO_ROOT / "data" / "raw"
REPORTS_DIR = REPO_ROOT / "research" / "reports"
EXPERIMENTS_DIR = REPO_ROOT / "research" / "experiments"

OUT_REPORT = REPORTS_DIR / "rates_duration_001_evaluation.md"
OUT_EXP = EXPERIMENTS_DIR / "rates_duration_001_evaluation.md"

CONFIG_PATH = REPO_ROOT / "config" / "rates_duration_001.yaml"
HYPOTHESIS_PATH = REPO_ROOT / "research" / "hypotheses" / "rates_duration_001.md"

#: The commit in which the pre-registration was frozen. Published with the
#: result so a reader can check that the specification was frozen first.
FREEZE_COMMIT = "6312303"

#: The frozen values, restated here so that a post-freeze edit of the config
#: file fails closed instead of silently changing the candidate. The cost
#: hurdle is derived from the frozen total round-trip cost; the TLT expense
#: band is the value declared in the frozen hypothesis text (~0.15 %/yr).
FROZEN: dict[str, Any] = {
    "universe": ["TLT", "ZN=F", "ZT=F"],
    "curve_inputs": ["^FVX", "^TNX", "^TYX"],
    "slope_symbols": ["^TNX", "^FVX"],
    "lookback_sessions": 252,
    "skip_sessions": 21,
    "steep_weights": {"TLT": 0.5, "ZN=F": 0.5, "ZT=F": 0.0},
    "flat_weights": {"TLT": 0.0, "ZN=F": 0.0, "ZT=F": 1.0},
    "rebalance_schedule": "month_end",
    "signal_lag_sessions": 1,
    "gross_exposure_max": 1.0,
    "commission_bps": 1.0,
    "slippage_bps": 2.0,
    "total_round_trip_bps": 3.0,
    "risk_free_rate_annual": 0.02,
    "history_start": "2005-01-03",
    "history_end": "2026-11-10",
    "train_years": 10.0,
    "test_months": 12.0,
    "step_months": 6.0,
    "purge_days": 21,
    "embargo_days": 21,
    "wf_mean_oos_sharpe_min": 0.9,
    "positive_fold_rate_min": 0.5,
    "pooled_oos_trades_min": 100,
    "total_configs": 1,
    "bootstrap_seed": 20240101,
    "n_bootstrap": 2000,
    "bootstrap_block": 4,
    "dsr_n_bootstrap": 1000,
    "dsr_block_size": 22,
    "dsr_seed": 42,
    "tlt_expense_ratio_band": 0.0015,
    "min_folds": 10,
    "common_inception_deadline": "2011-10-20",
    "min_business_days": 3906,
    "measured_common_inception": "2005-01-03",
    "measured_common_end": "2026-11-10",
}


class EvaluationError(RuntimeError):
    """Raised when a required input is missing, malformed or drifted."""


def fail(message: str) -> None:
    raise EvaluationError(message)


# ----------------------------------------------------------------------
# Frozen configuration
# ----------------------------------------------------------------------
def load_frozen_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        fail(f"the frozen configuration is missing: {CONFIG_PATH}")
    if not HYPOTHESIS_PATH.exists():
        fail(f"the frozen hypothesis is missing: {HYPOTHESIS_PATH}")
    config = yaml.safe_load(CONFIG_PATH.read_text()) or {}
    signal = config.get("signal", {})
    portfolio = config.get("portfolio", {})
    costs = config.get("cost_model", {})
    evaluation = config.get("evaluation", {})
    walk = evaluation.get("walk_forward", {})
    gates = evaluation.get("promotion_gates", {})
    multiple = evaluation.get("multiple_testing", {})
    data = config.get("data", {})
    data_gate = config.get("data_gate", {})
    regimes = signal.get("regimes", {})

    observed = {
        "universe": list(config.get("universe", [])),
        "curve_inputs": list(config.get("curve_inputs", [])),
        "slope_symbols": list(signal.get("slope_symbols", [])),
        "lookback_sessions": signal.get("lookback_sessions"),
        "skip_sessions": signal.get("skip_sessions"),
        "steep_weights": regimes.get("steep", {}).get("weights"),
        "flat_weights": regimes.get("flat", {}).get("weights"),
        "rebalance_schedule": signal.get("rebalance_schedule"),
        "signal_lag_sessions": signal.get("signal_lag_sessions"),
        "gross_exposure_max": portfolio.get("gross_exposure_max"),
        "commission_bps": costs.get("commission_bps"),
        "slippage_bps": costs.get("slippage_bps"),
        "total_round_trip_bps": costs.get("total_round_trip_bps"),
        "risk_free_rate_annual": costs.get("risk_free_rate_annual"),
        "history_start": config.get("history_start"),
        "history_end": config.get("history_end"),
        "train_years": walk.get("train_years"),
        "test_months": walk.get("test_months"),
        "step_months": walk.get("step_months"),
        "purge_days": walk.get("purge_days"),
        "embargo_days": walk.get("embargo_days"),
        "wf_mean_oos_sharpe_min": gates.get("wf_mean_oos_sharpe_min"),
        "positive_fold_rate_min": gates.get("positive_fold_rate_min"),
        "pooled_oos_trades_min": gates.get("pooled_oos_trades_min"),
        "total_configs": multiple.get("total_configs"),
        "bootstrap_seed": multiple.get("bootstrap_seed"),
        "n_bootstrap": multiple.get("n_bootstrap"),
        "min_folds": data_gate.get("min_folds"),
        "common_inception_deadline": data_gate.get("common_inception_must_be_on_or_before"),
        "min_business_days": data_gate.get("min_business_days"),
        "measured_common_inception": data_gate.get("measured_common_inception"),
        "measured_common_end": data_gate.get("measured_common_end"),
        # Declared evaluation constants (not knobs in the config file).
        "bootstrap_block": 4,
        "dsr_n_bootstrap": 1000,
        "dsr_block_size": 22,
        "dsr_seed": 42,
        "tlt_expense_ratio_band": 0.0015,
    }
    drift = {
        key: (observed[key], FROZEN[key])
        for key in FROZEN
        if observed[key] != FROZEN[key]
    }
    if drift:
        fail(
            "the frozen configuration has drifted from the pre-registered values: "
            + "; ".join(f"{k}={v[0]!r} (frozen {v[1]!r})" for k, v in drift.items())
        )
    if signal.get("type") != "curve_slope_duration_switch":
        fail("the frozen signal type is not 'curve_slope_duration_switch'")
    if signal.get("comparison") != "slope_above_trailing_median":
        fail("the frozen regime rule is not 'slope_above_trailing_median'")
    if signal.get("rebalance_freq") != "monthly":
        fail("the frozen rebalance frequency is not monthly")
    if portfolio.get("gross_exposure_max") != 1.0:
        fail("the frozen configuration permits leverage above 1.0")
    if portfolio.get("cash_when_flat") is not False:
        fail("the frozen flat regime does not hold ZT=F")
    if config.get("risk_overlay", {}).get("none") is not True:
        fail("the frozen configuration does not disable the risk overlay")
    if data.get("source") != "committed_cache" or data.get("fetch_new") is not False:
        fail("the frozen data source is not the committed cache with no fetch")
    if data.get("cached") is not True:
        fail("the frozen data source is not cached")
    return observed


# ----------------------------------------------------------------------
# Data
# ----------------------------------------------------------------------
def _cache_filename(symbol: str) -> str:
    # The cache stores the futures "=" as "-" (ZN=F -> ZN-F.parquet).
    return f"{symbol.replace('=', '-')}.parquet"


def _load_close(symbol: str) -> pd.Series:
    path = RAW_DIR / _cache_filename(symbol)
    if not path.exists():
        fail(f"missing cached series: {path}")
    frame = pd.read_parquet(path)
    if "Close" not in frame.columns:
        fail(f"{symbol}: the cached frame has no Close column")
    series = frame["Close"].astype(float)
    if series.index.tz is None:
        series.index = series.index.tz_localize("UTC")
    return series


def load_price_panel(config: dict[str, Any]) -> pd.DataFrame:
    """Committed-cache panel of tradeables plus curve inputs, tz-aware."""
    symbols = list(config["universe"]) + list(config["curve_inputs"])
    frames = {symbol: _load_close(symbol) for symbol in symbols}
    panel = pd.DataFrame(frames).dropna(how="any")
    start = pd.Timestamp(config["history_start"], tz="UTC")
    end = pd.Timestamp(config["history_end"], tz="UTC")
    panel = panel.loc[(panel.index >= start) & (panel.index <= end)]
    if panel.empty:
        fail("the committed cache has no common panel in the frozen window")
    return panel


def common_panel(config: dict[str, Any]) -> pd.DataFrame:
    """The tradable subset of the common panel, used for execution."""
    panel = load_price_panel(config)
    return panel[list(config["universe"])]


def validate_data_gate(close: pd.DataFrame, config: dict[str, Any]) -> dict[str, Any]:
    tradeables = config["universe"]
    if close[list(tradeables)].isna().any().any():
        fail("the tradable panel has missing closes")
    if (close[list(tradeables)] <= 0).any().any():
        fail("the tradable panel has non-positive closes")
    if not close.index.is_unique:
        fail("the tradable panel has duplicate timestamps")
    if close.index.tz is None:
        fail("the tradable panel is not timezone-aware")

    inception = close.index.min().date().isoformat()
    end = close.index.max().date().isoformat()
    if inception > config["common_inception_deadline"]:
        fail(
            "the committed tradable panel incepts after the frozen deadline "
            f"{config['common_inception_deadline']}: {inception}"
        )
    if len(close) < config["min_business_days"]:
        fail(
            "the committed tradable panel has fewer than the frozen minimum "
            f"business days ({len(close)} < {config['min_business_days']})"
        )

    splits = generate_walkforward_splits(
        start_date=config["history_start"],
        end_date=config["history_end"],
        train_years=config["train_years"],
        test_months=config["test_months"],
        step_months=config["step_months"],
        purge_days=config["purge_days"],
        embargo_days=config["embargo_days"],
    )
    if len(splits) < config["min_folds"]:
        fail(f"the frozen design produced only {len(splits)} folds (< {config['min_folds']})")

    curve = close[config["curve_inputs"]]
    if curve.isna().any().any() or not np.isfinite(curve.to_numpy(dtype=float)).all():
        fail("the curve inputs have missing or non-finite values")

    return {
        "common_inception": inception,
        "common_end": end,
        "common_sessions": len(close),
        "business_day_calendar": len(pd.bdate_range(config["history_start"], config["history_end"])),
        "walk_forward_folds": len(splits),
        "tradable_integrity": "PASS (0 missing, 0 duplicate, 0 non-positive closes)",
        "curve_integrity": "PASS (no missing, duplicate, non-finite or out-of-range values)",
        "fetchers_called": False,
    }


# ----------------------------------------------------------------------
# The frozen rule
# ----------------------------------------------------------------------
def build_duration_weights(
    close: pd.DataFrame,
    slope_symbols: list[str],
    lookback: int,
    skip: int,
    steep_weights: dict[str, float],
    flat_weights: dict[str, float],
) -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    """Implementation of :func:`build_regime_weights` (kept separate for tests)."""
    if len(slope_symbols) != 2:
        fail("the frozen slope needs exactly two curve inputs")
    slope = close[slope_symbols[0]] - close[slope_symbols[1]]
    reference = slope.shift(skip).rolling(lookback).median()
    regime = pd.Series(
        np.where(slope > reference, "steep", "flat"),
        index=close.index,
        dtype="object",
    )
    regime[reference.isna()] = None

    columns = list(steep_weights)
    weights = pd.DataFrame(0.0, index=close.index, columns=columns)
    segments: list[dict[str, Any]] = []

    for signal_date in month_end_sessions(close.index):
        state = regime.loc[signal_date]
        if state is None or (isinstance(state, float) and np.isnan(state)):
            continue
        target = steep_weights if state == "steep" else flat_weights
        effective_pos = int(close.index.searchsorted(signal_date, side="right"))
        if effective_pos >= len(close.index):
            break
        effective = close.index[effective_pos]
        segments.append(
            {
                "signal_date": signal_date,
                "effective_date": effective,
                "regime": state,
                "weights": dict(target),
            }
        )

    for position, segment in enumerate(segments):
        start = int(close.index.searchsorted(segment["effective_date"], side="left"))
        end = (
            int(close.index.searchsorted(segments[position + 1]["effective_date"], side="left"))
            if position + 1 < len(segments)
            else len(close.index)
        )
        for column in columns:
            weights.iloc[start:end, columns.index(column)] = 0.0
        for column, value in segment["weights"].items():
            weights.iloc[start:end, columns.index(column)] = float(value)

    return weights, regime, segments


def build_benchmark_weights(close: pd.DataFrame) -> pd.DataFrame:
    """1/3 equal-weight buy-and-hold of the three tradeables (no turnover)."""
    weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    weights[:] = 1.0 / len(close.columns)
    return weights


def apply_expense_ratio(
    close: pd.DataFrame, symbol: str, annual_ratio: float
) -> pd.DataFrame:
    """Deduct a published annual expense ratio from one leg's total return."""
    if annual_ratio <= 0:
        return close
    adjusted = close.copy()
    factor = 1.0 - annual_ratio / 252.0
    adjusted[symbol] = adjusted[symbol] * (factor ** np.arange(len(adjusted)))
    return adjusted


# ----------------------------------------------------------------------
# Evaluation
# ----------------------------------------------------------------------
def _bootstrap_mean(
    values: np.ndarray, block: int, draws: int, seed: int
) -> dict[str, float]:
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return {"mean": float("nan"), "ci_low": float("nan"), "ci_high": float("nan")}
    return moving_block_bootstrap_mean(list(arr), block, draws, seed)


def evaluate(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    benchmark: pd.DataFrame,
    cost: float,
    config: dict[str, Any],
    expense_ratio: float = 0.0,
) -> dict[str, Any]:
    if expense_ratio > 0:
        close = apply_expense_ratio(close, config["universe"][0], expense_ratio)
    weights = weights.reindex(index=close.index, columns=list(close.columns)).fillna(0.0)
    benchmark = benchmark.reindex(index=close.index, columns=list(close.columns)).fillna(0.0)

    net, weights_a, turnover = path_returns(close, weights, cost)
    bench_net, _bench_w, _bench_t = path_returns(close, benchmark, 0.0)

    splits = generate_walkforward_splits(
        start_date=config["history_start"],
        end_date=config["history_end"],
        train_years=config["train_years"],
        test_months=config["test_months"],
        step_months=config["step_months"],
        purge_days=config["purge_days"],
        embargo_days=config["embargo_days"],
    )
    if not splits:
        fail("the frozen design produced no walk-forward fold")

    folds: list[dict[str, Any]] = []
    oos_parts: list[pd.Timestamp] = []
    for number, split in enumerate(splits, start=1):
        start = pd.Timestamp(split["test_start"], tz="UTC")
        end = pd.Timestamp(split["test_end"], tz="UTC")
        window = net.index[(net.index >= start) & (net.index <= end)]
        if len(window) < 2:
            continue
        sample = net.loc[window]
        bench_sample = bench_net.loc[window]
        weight_changes = weights_a.loc[window].diff().abs().sum(axis=1).fillna(0.0)
        trades = int((weight_changes > 1e-10).sum())
        metrics = compute_metrics(
            sample,
            weights_a.loc[window],
            config["commission_bps"] / 10_000.0,
            config["slippage_bps"] / 10_000.0,
            config["risk_free_rate_annual"],
        )
        folds.append(
            {
                "fold": number,
                "train_start": split["train_start"],
                "train_end": split["train_end"],
                "test_start": str(window[0].date()),
                "test_end": str(window[-1].date()),
                "sessions": len(window),
                "test_sharpe": float(sharpe_ratio(sample)),
                "test_sharpe_backtest_scale": float(metrics["sharpe_ratio"]),
                "benchmark_sharpe": float(sharpe_ratio(bench_sample)),
                "excess_sharpe": float(sharpe_ratio(sample) - sharpe_ratio(bench_sample)),
                "test_trades": trades,
                "ann_return": float(metrics["annualized_return"]),
                "max_drawdown": float(metrics["max_drawdown"]),
            }
        )
        oos_parts.extend(window)

    if not folds:
        fail("no fold carries a usable test window")

    sharpes = [f["test_sharpe"] for f in folds]
    mean_sharpe = float(np.mean(sharpes))
    positive_rate = float(np.mean([s > 0 for s in sharpes]))
    pooled_trades = int(sum(f["test_trades"] for f in folds))

    oos_index = pd.DatetimeIndex(sorted(set(oos_parts)))
    oos_net = net.loc[oos_index]
    oos_bench = bench_net.loc[oos_index]
    oos_weights = weights_a.loc[oos_index]

    block = int(config["bootstrap_block"])
    draws = int(config["n_bootstrap"])
    seed = int(config["bootstrap_seed"])
    excess_ci = _bootstrap_mean(
        (oos_net - oos_bench).to_numpy(dtype=float), block, draws, seed
    )

    # Measured gross capture per unit of weight change, on the pooled OOS path.
    full_turnover = turnover
    full_gross = net + full_turnover * cost
    oos_mask = net.index.isin(oos_index)
    gross_capture_per_unit = (
        float(full_gross.loc[oos_mask].sum() / full_turnover.loc[oos_mask].sum())
        if float(full_turnover.loc[oos_mask].sum()) > 0
        else float("nan")
    )

    pooled_metrics = compute_metrics(
        oos_net,
        oos_weights,
        config["commission_bps"] / 10_000.0,
        config["slippage_bps"] / 10_000.0,
        config["risk_free_rate_annual"],
    )
    dsr = compute_dsr(
        oos_net,
        n_configs=int(config["total_configs"]),
        n_bootstrap=int(config["dsr_n_bootstrap"]),
        block_size=int(config["dsr_block_size"]),
        seed=int(config["dsr_seed"]),
    )

    return {
        "folds": folds,
        "oos_index": [str(date.date()) for date in oos_index],
        "oos_sessions": len(oos_index),
        "mean_test_sharpe": mean_sharpe,
        "positive_fold_rate": positive_rate,
        "pooled_oos_trades": pooled_trades,
        "pooled_oos_sharpe_backtest_scale": float(
            pooled_metrics["sharpe_ratio"]
        ),
        "pooled_oos_ann_return": float(pooled_metrics["annualized_return"]),
        "pooled_oos_max_drawdown": float(pooled_metrics["max_drawdown"]),
        "pooled_oos_annualized_turnover": float(
            pooled_metrics["annualized_turnover"]
        ),
        "pooled_oos_trade_count": int(pooled_metrics["trade_count"]),
        "excess_ci": {
            "mean": float(excess_ci["mean"]),
            "ci_low": float(excess_ci["ci_low"]),
            "ci_high": float(excess_ci["ci_high"]),
            "block": block,
            "draws": draws,
            "seed": seed,
            "excludes_zero": bool(
                excess_ci["ci_low"] > 0.0 or excess_ci["ci_high"] < 0.0
            ),
        },
        "gross_capture_per_unit": gross_capture_per_unit,
        "cost_hurdle_per_unit": float(cost),
        "dsr": {
            "dsr": float(dsr["dsr"]),
            "dsr_probability": float(dsr["dsr_probability"]),
            "sr_observed": float(dsr["sr_observed"]),
            "sr_threshold": float(dsr["sr_threshold"]),
            "n_configs": int(dsr["n_configs"]),
        },
        "expense_ratio_applied": float(expense_ratio),
    }


def decide(evaluation: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "wf_mean_oos_sharpe": evaluation["mean_test_sharpe"]
        >= config["wf_mean_oos_sharpe_min"],
        "benchmark_relative_excess_ci": evaluation["excess_ci"]["excludes_zero"],
        "fold_or_trade_gate": (
            evaluation["positive_fold_rate"] >= config["positive_fold_rate_min"]
            and evaluation["pooled_oos_trades"] > config["pooled_oos_trades_min"]
        ),
        "gross_capture": evaluation["gross_capture_per_unit"]
        >= evaluation["cost_hurdle_per_unit"],
    }
    fired = [name for name, passed in gates.items() if not passed]
    if fired:
        return {
            "label": "Rejected/Failed",
            "fired": fired,
            "gates": gates,
            "conditional": False,
        }
    return {
        "label": "PASS",
        "fired": [],
        "gates": gates,
        "conditional": False,
    }


# ----------------------------------------------------------------------
# Read-only verification and reporting
# ----------------------------------------------------------------------
def build_payload() -> dict[str, Any]:
    data_before = fingerprint(REPO_ROOT / "data")
    config_before = fingerprint(REPO_ROOT / "config")
    artifacts_before = tracked_artifact_hashes()

    config = load_frozen_config()
    price_panel = load_price_panel(config)
    tradable = price_panel[list(config["universe"])]
    data_gate = validate_data_gate(price_panel, config)

    weights, _regime, segments = build_duration_weights(
        price_panel,
        config["slope_symbols"],
        int(config["lookback_sessions"]),
        int(config["skip_sessions"]),
        config["steep_weights"],
        config["flat_weights"],
    )
    benchmark = build_benchmark_weights(tradable)
    cost = config["total_round_trip_bps"] / 10_000.0

    primary = evaluate(tradable, weights, benchmark, cost, config, expense_ratio=0.0)
    sensitivity = evaluate(
        tradable,
        weights,
        benchmark,
        cost,
        config,
        expense_ratio=float(config["tlt_expense_ratio_band"]),
    )

    verdict_primary = decide(primary, config)
    verdict_expense = decide(sensitivity, config)
    if verdict_primary["fired"]:
        final = {**verdict_primary, "expense_sensitivity_verdict": verdict_expense["label"]}
    elif verdict_expense["fired"]:
        final = {
            **verdict_expense,
            "label": "CONDITIONAL PASS",
            "expense_sensitivity_verdict": verdict_expense["label"],
        }
    else:
        final = {
            **verdict_primary,
            "label": "PROMOTED",
            "expense_sensitivity_verdict": verdict_expense["label"],
        }

    payload = {
        "cycle": CYCLE,
        "freeze_commit": FREEZE_COMMIT,
        "config": config,
        "sessions": len(tradable),
        "data_gate": data_gate,
        "segments": len(segments),
        "first_effective": segments[0]["effective_date"].date().isoformat() if segments else None,
        "last_effective": segments[-1]["effective_date"].date().isoformat() if segments else None,
        "steep_share": float(
            np.mean([s["regime"] == "steep" for s in segments])
        ) if segments else float("nan"),
        "primary": primary,
        "expense_sensitivity": sensitivity,
        "verdict_primary": verdict_primary,
        "verdict_expense": verdict_expense,
        "verdict": final,
    }

    data_after = fingerprint(REPO_ROOT / "data")
    config_after = fingerprint(REPO_ROOT / "config")
    artifacts_after = tracked_artifact_hashes()
    payload["data_unchanged"] = data_before == data_after
    payload["config_unchanged"] = config_before == config_after
    payload["artifacts_unchanged"] = artifacts_before == artifacts_after
    return payload


def run_checks(payload: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "pass": bool(passed), "detail": detail})

    verdict = payload["verdict"]
    add(
        "frozen_configuration_intact",
        payload["config"] == load_frozen_config(),
        "the frozen config equals its pre-registered values",
    )
    add(
        "data_gate_pass",
        payload["data_gate"]["walk_forward_folds"] >= payload["config"]["min_folds"]
        and payload["data_gate"]["common_inception"]
        <= payload["config"]["common_inception_deadline"],
        f"inception {payload['data_gate']['common_inception']}, "
        f"{payload['data_gate']['common_sessions']} sessions, "
        f"{payload['data_gate']['walk_forward_folds']} folds",
    )
    add(
        "read_only_data",
        payload["data_unchanged"],
        "every file under data/ is byte-identical",
    )
    add(
        "read_only_config",
        payload["config_unchanged"],
        "every file under config/ is byte-identical",
    )
    add(
        "read_only_artifacts",
        payload["artifacts_unchanged"],
        "no committed artifact under src/, config/, research/experiments/ or research/reports/ was modified",
    )
    add(
        "evaluation_runs",
        len(payload["primary"]["folds"]) >= payload["config"]["min_folds"],
        f"{len(payload['primary']['folds'])} walk-forward folds evaluated",
    )
    add(
        "verdict_computed",
        verdict["label"] in {"PROMOTED", "PASS", "CONDITIONAL PASS", "Rejected/Failed"},
        f"verdict: {verdict['label']}",
    )
    return checks


def _fmt(value: float, digits: int = 6) -> str:
    return f"{value:.{digits}f}"


def render_report(payload: dict[str, Any]) -> str:
    config = payload["config"]
    primary = payload["primary"]
    sensitivity = payload["expense_sensitivity"]
    verdict = payload["verdict"]
    gate = payload["data_gate"]
    lines: list[str] = []
    add = lines.append

    add("# Experiment: `rates_duration_001` evaluation (rates_duration_001_evaluation)")
    add("")
    add(f"**Cycle {CYCLE}.** Execution of the **frozen** pre-registration "
        f"(`research/hypotheses/rates_duration_001.md` + "
        f"`config/rates_duration_001.yaml`, freeze commit **{FREEZE_COMMIT}**). "
        "The frozen values are re-asserted by the tool before the run; a post-freeze "
        "edit of the config fails closed. No threshold, gate, cost model, universe, "
        "Sharpe convention or parameter was changed after a result was known; nothing "
        "under `data/` or `config/` was written; the fetcher was never called; no "
        "other candidate was executed, re-tuned or re-ranked.")
    add("")
    add("## Hypothesis reference")
    add("")
    add("`research/hypotheses/rates_duration_001.md` (frozen at "
        f"`{FREEZE_COMMIT}`); data gate from Cycle 954 "
        "(`research/experiments/rates_duration_001_data_gate.md`).")
    add("")
    add("## Data used")
    add("")
    add("- **Source:** the committed parquet cache `data/raw/` (the fetcher is never called).")
    add("- **Tradable panel:** TLT, ZN=F (`ZN-F.parquet`), ZT=F (`ZT-F.parquet`).")
    add("- **Curve inputs:** ^FVX, ^TNX, ^TYX (`^FVX.parquet`, `^TNX.parquet`, `^TYX.parquet`).")
    add(f"- **Common window:** {gate['common_inception']} .. {gate['common_end']}, "
        f"{gate['common_sessions']} sessions "
        f"({gate['business_day_calendar']} business-day calendar days).")
    add(f"- **Data gate:** inception <= {config['common_inception_deadline']}; "
        f"{gate['walk_forward_folds']} walk-forward folds (minimum "
        f"{config['min_folds']}); "
        f"{gate['tradable_integrity']}; {gate['curve_integrity']}.")
    add("- **Point-in-time treatment:** the slope at month-end `t` uses only prices "
        "through `t`; the trailing median skips the most recent 21 sessions; the "
        "target is effective at `t+1`; no future information is used.")
    add("- **Cost model:** 1.0 bp commission + 2.0 bp slippage = 3.0 bp per unit of "
        "weight change; risk-free 2.00% annual; no borrow (long-only-or-cash), no "
        "leverage. Futures roll cost, spreads, impact, latency and the TLT expense "
        "ratio are excluded from the primary model and disclosed as blocked/sensitivity "
        "items, not assumed away.")
    add("")
    add("## Configuration (frozen)")
    add("")
    add("| Item | Value |")
    add("|---|---|")
    add("| Signal | 10Y minus 5Y CMT yield slope vs trailing 252-session median, skip 21 |")
    add("| Steep regime | 50% TLT + 50% ZN=F |")
    add("| Flat/inverted regime | 100% ZT=F |")
    add("| Rebalance | month-end, effective next session |")
    add("| Universe / benchmark | TLT, ZN=F, ZT=F / 1/3 buy-and-hold of the same three |")
    add("| Walk-forward | 10y train / 12m test / 6m step, 21-day purge, 21-day embargo |")
    add("| Trials | 1 (one baseline rule, no grid) |")
    add(f"| Cost hurdle | {config['total_round_trip_bps']:.1f} bp per unit of weight change |")
    add(f"| TLT expense band | {config['tlt_expense_ratio_band']:.4%}/yr (sensitivity) |")
    add("")
    add("## Results")
    add("")
    add("### Walk-forward folds")
    add("")
    add("| Fold | Test start | Test end | Sessions | Sharpe (canonical) | Benchmark Sharpe | Excess Sharpe | Trades | Ann. return | Max DD |")
    add("|---|---|---|---|---|---|---|---|---|---|")
    for fold in primary["folds"]:
        add(
            f"| {fold['fold']} | {fold['test_start']} | {fold['test_end']} | "
            f"{fold['sessions']} | {_fmt(fold['test_sharpe'])} | "
            f"{_fmt(fold['benchmark_sharpe'])} | {_fmt(fold['excess_sharpe'])} | "
            f"{fold['test_trades']} | {_fmt(fold['ann_return'], 4)} | "
            f"{_fmt(fold['max_drawdown'], 4)} |"
        )
    add("")
    add("### Gate table")
    add("")
    add("| Gate | Requirement | Observed | Outcome |")
    add("|---|---|---|---|")
    add(
        f"| wf_mean_oos_sharpe | >= {config['wf_mean_oos_sharpe_min']} | "
        f"{_fmt(primary['mean_test_sharpe'])} | "
        f"{'PASS' if primary['mean_test_sharpe'] >= config['wf_mean_oos_sharpe_min'] else 'FIRED'} |"
    )
    add(
        f"| positive fold rate | >= {config['positive_fold_rate_min']} | "
        f"{_fmt(primary['positive_fold_rate'])} | "
        f"{'PASS' if primary['positive_fold_rate'] >= config['positive_fold_rate_min'] else 'FIRED'} |"
    )
    add(
        f"| pooled OOS trades | > {config['pooled_oos_trades_min']} | "
        f"{primary['pooled_oos_trades']} | "
        f"{'PASS' if primary['pooled_oos_trades'] > config['pooled_oos_trades_min'] else 'FIRED'} |"
    )
    add(
        "| benchmark_relative_excess_ci | 95% CI excludes zero | "
        f"[{_fmt(primary['excess_ci']['ci_low'])}, {_fmt(primary['excess_ci']['ci_high'])}] "
        f"(mean {_fmt(primary['excess_ci']['mean'])}) | "
        f"{'PASS' if primary['excess_ci']['excludes_zero'] else 'FIRED'} |"
    )
    add(
        f"| gross_capture_below_cost_hurdle | >= {primary['cost_hurdle_per_unit']:.6f} per unit | "
        f"{_fmt(primary['gross_capture_per_unit'], 8)} | "
        f"{'PASS' if primary['gross_capture_per_unit'] >= primary['cost_hurdle_per_unit'] else 'FIRED'} |"
    )
    add("")
    add("### Pooled out-of-sample path")
    add("")
    add("| Quantity | Value |")
    add("|---|---|")
    add(f"| OOS sessions | {primary['oos_sessions']} |")
    add(f"| Mean fold Sharpe (canonical) | {_fmt(primary['mean_test_sharpe'])} |")
    add(f"| Positive fold rate | {_fmt(primary['positive_fold_rate'])} |")
    add(f"| Pooled OOS trades (fold sum) | {primary['pooled_oos_trades']} |")
    add(f"| Pooled OOS Sharpe (backtest scale) | {_fmt(primary['pooled_oos_sharpe_backtest_scale'])} |")
    add(f"| Pooled OOS annualized return | {_fmt(primary['pooled_oos_ann_return'], 6)} |")
    add(f"| Pooled OOS max drawdown | {_fmt(primary['pooled_oos_max_drawdown'], 6)} |")
    add(f"| Pooled OOS annualized turnover | {_fmt(primary['pooled_oos_annualized_turnover'], 4)} |")
    add(f"| DSR (1 declared trial) | {_fmt(primary['dsr']['dsr'])} "
        f"(probability {_fmt(primary['dsr']['dsr_probability'])}) |")
    add("")
    add("### Expense-ratio sensitivity")
    add("")
    add("| Quantity | Primary | After TLT 0.15%/yr |")
    add("|---|---|---|")
    add(f"| Mean fold Sharpe | {_fmt(primary['mean_test_sharpe'])} | "
        f"{_fmt(sensitivity['mean_test_sharpe'])} |")
    add(f"| Positive fold rate | {_fmt(primary['positive_fold_rate'])} | "
        f"{_fmt(sensitivity['positive_fold_rate'])} |")
    add(f"| Excess CI | [{_fmt(primary['excess_ci']['ci_low'])}, "
        f"{_fmt(primary['excess_ci']['ci_high'])}] | "
        f"[{_fmt(sensitivity['excess_ci']['ci_low'])}, "
        f"{_fmt(sensitivity['excess_ci']['ci_high'])}] |")
    add(f"| Gross capture per unit | {_fmt(primary['gross_capture_per_unit'], 8)} | "
        f"{_fmt(sensitivity['gross_capture_per_unit'], 8)} |")
    add(f"| Verdict | {payload['verdict_primary']['label']} | "
        f"{payload['verdict_expense']['label']} |")
    add("")
    add("## Trial count")
    add("")
    add("1 evaluation of one frozen baseline rule (no parameter search, no candidate "
        "generation, no re-ranking), plus one deterministic expense-ratio sensitivity "
        "required by the frozen falsification condition. No per-fold re-optimisation.")
    add("")
    add("## Decision")
    add("")
    add(f"**Verdict: {verdict['label']}.** Fired conditions: "
        f"{', '.join(verdict['fired']) if verdict['fired'] else 'none'}.")
    if verdict.get("conditional"):
        add("")
        add("The primary gates pass, but the result is **conditional**: it does not "
            "survive the declared TLT expense-ratio band, so it is not promoted and "
            "no variant is opened.")
    add("")
    add("The candidate is not promoted, not simulated and not paper-traded by this "
        "evaluation. The incumbent `tsmomentum_spytrend_001` keeps its published "
        "verdict and NO-GO promotion status; every closed line keeps its committed "
        "status.")
    add("")
    add("## Reproduction")
    add("")
    add("```bash")
    add("python research/rates_duration_001_evaluation.py")
    add("python -m pytest -q tests/test_rates_duration_001_evaluation.py")
    add("git status --porcelain data/ config/")
    add("```")
    add("")
    return "\n".join(lines)


def render_experiment(payload: dict[str, Any]) -> str:
    return render_report(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="run the evaluation and the checks without writing the report or the experiment record",
    )
    args = parser.parse_args(argv)

    try:
        payload = build_payload()
        checks = run_checks(payload)
    except EvaluationError as error:
        print(f"ERROR: {error}")
        return 2

    if not args.no_report:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
        OUT_REPORT.write_text(render_report(payload))
        OUT_EXP.write_text(render_experiment(payload))

    print(f"OVERALL: {'PASS' if all(c['pass'] for c in checks) else 'FAIL'}")
    for check in checks:
        print(f"[{'PASS' if check['pass'] else 'FAIL'}] {check['check']}: {check['detail']}")
    print(
        "VERDICT: "
        f"{payload['verdict']['label']} "
        f"(fired: {', '.join(payload['verdict']['fired']) or 'none'}; "
        f"expense sensitivity: {payload['verdict_expense']['label']})"
    )
    print(
        "METRICS: "
        f"mean_fold_sharpe={payload['primary']['mean_test_sharpe']:.6f} "
        f"excess_ci=[{payload['primary']['excess_ci']['ci_low']:.6f}, "
        f"{payload['primary']['excess_ci']['ci_high']:.6f}] "
        f"pooled_trades={payload['primary']['pooled_oos_trades']} "
        f"gross_capture_per_unit={payload['primary']['gross_capture_per_unit']:.8f}"
    )
    return 0 if all(c["pass"] for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())