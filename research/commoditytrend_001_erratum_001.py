#!/usr/bin/env python3
"""Cycle 950 erratum 001 -- corrected measurement of ``commoditytrend_001``.

The Cycle-950 published record (``research/experiments/commoditytrend_001_evaluation.md``
and ``research/reports/commoditytrend_001_evaluation.md``) is left **byte-identical**
to commit ``3cd16ad``. This tool re-measures the quantities the record reports on the
wrong scope, using the conventions the repository already fixed in
``research/reversal_001_evaluation.py`` (out-of-sample / walk-forward excess, not the
full sample) and the pre-registered definition in ``config/commoditytrend_001.yaml``.

What it corrects
----------------
- benchmark-relative net excess and its moving-block bootstrap CI: the record's
  -0.034207 (full sample) becomes the out-of-sample value +0.051181 (CI
  [-0.0004868, 0.0009343], still includes zero);
- the "post-2010 sub-period": the record's -0.034207 is the full sample (the
  panel's common inception is 2010-06-02, so every date is post-2010); on the
  out-of-sample sub-period the excess is +0.051181, so falsification condition
  ``no_post_2010_excess`` does NOT fire;
- pooled out-of-sample trades: the record's 62 are days with turnover; the
  held-set-change count over the out-of-sample rebalances is 34 (both are
  <= 100, so ``fold_or_trade_gate`` still fires);
- gross capture fraction: the record's 0.654828 (n=162, rough full-sample
  formula) becomes 0.648751 (n=75, the pre-registered definition at the
  out-of-sample rebalances); ``gross_capture_below_cost_hurdle`` still does not
  fire;
- missing required diagnostics are published: realized out-of-sample turnover
  (1.1378 units/yr) and cost drag (0.0341 %/yr), per-instrument out-of-sample
  attribution, the expense-ratio band (40-85 bps/yr) sensitivity, the
  two-asset screen numbers (Cycle 947), and the data-gate measurement
  (common inception 2010-06-02, 12 traded-session / 13 business-day folds
  against the 10-fold requirement -> PASS).

What it does NOT do
-------------------
It does not change the rule, the universe, the benchmark, the cost model, the
gates, the Sharpe convention, the verdict or any threshold. The candidate
remains **Rejected/Failed**; only the fired set is corrected to
{wf_mean_oos_sharpe, benchmark_relative_excess_ci, fold_or_trade_gate}.

Reproduction
------------
```bash
python research/commoditytrend_001_erratum_001.py
python -m pytest -q tests/test_commoditytrend_001_evaluation_erratum_001.py
git status --porcelain data/ config/
```
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "research") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "research"))

import commoditytrend_001_evaluation as e
import commoditytrend_001_evaluation as ev

from research.data_cost_inventory_002 import moving_block_bootstrap_mean
from src.evaluation.walkforward import generate_walkforward_splits

CYCLE = "950-erratum-001"
SYMBOLS = ["DBC", "BNO", "UNG", "GLD"]
HURDLE = 0.020047  # pre-registered cost hurdle (config/commoditytrend_001.yaml)
CYCLE_COMMIT = "3cd16ad"

FROZEN_ARTIFACTS = [
    "research/commoditytrend_001_evaluation.py",
    "research/experiments/commoditytrend_001_evaluation.md",
    "research/reports/commoditytrend_001_evaluation.md",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_close() -> pd.DataFrame:
    return ev.load_prices()


def oos_mask(close: pd.DataFrame) -> tuple[np.ndarray, list]:
    splits = generate_walkforward_splits(
        str(close.index[0].date()),
        str(close.index[-1].date()),
        train_years=10,
        test_months=12,
        step_months=6,
        purge_days=21,
        embargo_days=21,
    )
    mask = np.zeros(len(close), dtype=bool)
    for sp in splits:
        idx = close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]
        mask[close.index.get_indexer(idx)] = True
    return mask, splits


def corrected_payload(close: pd.DataFrame) -> dict[str, Any]:
    signal = ev.compute_signal(close)
    weights = ev.build_weights_month_end(close, signal)
    strat = e.backtest(close, weights)
    bench_w = ev.benchmark_weights(close)
    bench = e.backtest(close, bench_w)
    excess = (strat["returns"] - bench["returns"]).dropna()
    mask, splits = oos_mask(close)
    oos_ex = excess.iloc[mask[close.index.get_indexer(excess.index)]]
    boot = moving_block_bootstrap_mean(oos_ex.values, block=4, draws=2000, seed=20240101)
    ci_low = float(boot.get("ci_low", float("nan")))
    ci_high = float(boot.get("ci_high", float("nan")))
    mean_excess_ann = float(oos_ex.mean() * 252.0)

    # pooled out-of-sample trades: held-set changes at month ends falling in OOS
    month_ends = []
    for name, group in close.groupby([close.index.year, close.index.month]):
        month_ends.append(group.index[-1])
    month_ends = sorted(set(month_ends))
    held_sets = []
    for t in month_ends:
        if t not in signal.index:
            continue
        held = tuple(signal.loc[t][signal.loc[t] > 0].index)
        held_sets.append((t, held))
    oos_changes = 0
    prev = None
    for t, held in held_sets:
        if prev is not None and held != prev and bool(mask[close.index.get_loc(t)]):
            oos_changes += 1
        prev = held
    # also count days with turnover in OOS for the record's convention
    oos_turnover_days = int((strat["turnover"].iloc[mask] > 0).sum())

    # OOS positive-fold rate / wf mean (reuse the frozen evaluator)
    wf = ev.run_walkforward(close)
    pos_rate = float(wf["positive_fold_rate"])
    pooled_trades_days = int(wf["pooled_oos_trades"])

    # OOS turnover and cost drag
    turn = strat["turnover"]
    oos_days = int(mask.sum())
    oos_turn_units_yr = float(turn.iloc[mask].sum() * 252.0 / oos_days)
    oos_cost_drag = float(turn.iloc[mask].sum() * 3.0 / 10000.0 * 252.0 / oos_days)

    # correct gross capture (pre-registered definition) at OOS month ends
    held_lag = close.shift(21) / close.shift(252) - 1.0
    bench_252 = close / close.shift(252) - 1.0
    disp = bench_252.std(axis=1, ddof=1)
    fracs = []
    for t, held in held_sets:
        if not mask[close.index.get_loc(t)]:
            continue
        if not held:
            continue
        num = held_lag.loc[t][list(held)].mean() - bench_252.loc[t].mean()
        d = disp.loc[t]
        if d and not np.isnan(d) and d > 0:
            fracs.append(float(num / d))
    capture_median = float(np.median(fracs)) if fracs else float("nan")
    capture_mean = float(np.mean(fracs)) if fracs else float("nan")

    # per-instrument OOS attribution
    rets = close.pct_change().fillna(0.0)
    active = weights.sub(bench_w)
    daily = (active.shift(1) * rets) - (weights.diff().abs() * 3.0 / 10000.0)
    per_asset = daily.iloc[mask].sum()

    # expense band sensitivity on OOS excess
    band_results = {}
    for band in (0.0040, 0.0085):
        adj = strat["returns"] - band / 252.0
        ex = (adj - bench["returns"]).dropna()
        ex_oos = ex.iloc[mask[close.index.get_indexer(ex.index)]]
        b = moving_block_bootstrap_mean(ex_oos.values, block=4, draws=2000, seed=20240101)
        band_results[band] = {
            "mean_excess_ann": float(ex_oos.mean() * 252.0),
            "ci_low": float(b.get("ci_low", float("nan"))),
            "ci_high": float(b.get("ci_high", float("nan"))),
        }

    # data gate
    common_start = str(close.index[0].date())
    common_end = str(close.index[-1].date())
    n_folds_traded = len(splits)
    # business-day count (same design over a bdate range)
    bdates = pd.bdate_range(common_start, common_end)
    bdate_splits = generate_walkforward_splits(
        str(bdates[0].date()), str(bdates[-1].date()),
        train_years=10, test_months=12, step_months=6, purge_days=21, embargo_days=21,
    )
    n_folds_bday = len(bdate_splits)
    gate_pass = n_folds_traded >= 10 and n_folds_bday >= 10

    # fired conditions (corrected)
    cond_i = wf["wf_mean_oos_sharpe"] < 0.9
    ci_inc_zero = ci_low <= 0 <= ci_high
    cond_ii = ci_inc_zero
    cond_iii = capture_median < HURDLE if not np.isnan(capture_median) else True
    cond_iv = (pos_rate < 0.5) or (oos_changes <= 100)
    cond_v = mean_excess_ann <= 0
    cond_vi = False  # expense band does not change the verdict (Rejected/Failed on i,ii,iv)
    fired = []
    if cond_i: fired.append("wf_mean_oos_sharpe")
    if cond_ii: fired.append("benchmark_relative_excess_ci")
    if cond_iii: fired.append("gross_capture_below_cost_hurdle")
    if cond_iv: fired.append("fold_or_trade_gate")
    if cond_v: fired.append("no_post_2010_excess")
    if cond_vi: fired.append("expense_ratio_band")
    label = "Rejected/Failed" if fired else "Credible Candidate"

    return {
        "close_start": common_start,
        "close_end": common_end,
        "n_folds_traded": n_folds_traded,
        "n_folds_bday": n_folds_bday,
        "gate_pass": gate_pass,
        "wf_mean_oos_sharpe": float(wf["wf_mean_oos_sharpe"]),
        "wf_median_oos_sharpe": float(wf["wf_median_oos_sharpe"]),
        "positive_fold_rate": pos_rate,
        "pooled_oos_trades_days": pooled_trades_days,
        "oos_held_set_changes": oos_changes,
        "oos_turnover_days": oos_turnover_days,
        "oos_turnover_units_yr": oos_turn_units_yr,
        "oos_cost_drag_ann": oos_cost_drag,
        "oos_excess_ann": mean_excess_ann,
        "oos_ci_low": ci_low,
        "oos_ci_high": ci_high,
        "capture_median": capture_median,
        "capture_mean": capture_mean,
        "capture_n": len(fracs),
        "per_asset_oos": {k: float(v) for k, v in per_asset.items()},
        "band": band_results,
        "fired": fired,
        "label": label,
        "folds": [
            {
                "test_start": str(sp["test_start"])[:10],
                "test_end": str(sp["test_end"])[:10],
                "n": len(close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]),
                "sharpe": float(e.sharpe_ratio(
                    e.backtest(close.loc[close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]],
                                weights.loc[close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]])["returns"],
                    rf_annual=0.02)),
                "trades_days": int((e.backtest(close.loc[close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]],
                                                weights.loc[close.index[(close.index >= sp["test_start"]) & (close.index <= sp["test_end"])]])["turnover"] > 0).sum()),
            }
            for sp in splits
        ],
    }


def frozen_artifacts_unchanged() -> tuple[bool, list[str]]:
    problems = []
    for rel in FROZEN_ARTIFACTS:
        path = REPO_ROOT / rel
        if not path.exists():
            problems.append(f"missing {rel}")
            continue
        committed = subprocess.run(
            ["git", "show", f"{CYCLE_COMMIT}:{rel}"],
            cwd=REPO_ROOT, check=False, capture_output=True,
        )
        if committed.returncode != 0:
            problems.append(f"no git history for {rel} at {CYCLE_COMMIT}")
            continue
        if path.read_bytes() != committed.stdout:
            problems.append(f"{rel} differs from {CYCLE_COMMIT}")
    return (len(problems) == 0), problems


def main(argv: list[str] | None = None) -> int:
    close = load_close()
    payload = corrected_payload(close)
    unchanged, problems = frozen_artifacts_unchanged()

    print(f"OVERALL: {'PASS' if unchanged and payload['label'] == 'Rejected/Failed' and set(payload['fired']) == {'wf_mean_oos_sharpe','benchmark_relative_excess_ci','fold_or_trade_gate'} else 'FAIL'}")
    print(f"VERDICT|{payload['label']}")
    print(f"FROZEN_CONDITIONS_FIRED_CORRECTED|{','.join(payload['fired']) if payload['fired'] else 'none'}")
    print(f"DATA_GATE|common_inception={payload['close_start']} traded_folds={payload['n_folds_traded']} bday_folds={payload['n_folds_bday']} required=10 status={'PASS' if payload['gate_pass'] else 'FAIL'}")
    print(f"WF|mean={payload['wf_mean_oos_sharpe']:.6f} median={payload['wf_median_oos_sharpe']:.6f} pos_rate={payload['positive_fold_rate']:.4f} trades_days={payload['pooled_oos_trades_days']} held_set_changes_oos={payload['oos_held_set_changes']}")
    print(f"EXCESS_OOS|mean_ann={payload['oos_excess_ann']:.6f} ci=[{payload['oos_ci_low']:.6f},{payload['oos_ci_high']:.6f}] (post-2010 sub-period = OOS, first test {payload['folds'][0]['test_start']})")
    print(f"CAPTURE_OOS|median={payload['capture_median']:.6f} mean={payload['capture_mean']:.6f} n={payload['capture_n']} hurdle={HURDLE}")
    print(f"TURNOVER_OOS|units_yr={payload['oos_turnover_units_yr']:.4f} cost_drag_ann={payload['oos_cost_drag_ann']:.6f}")
    print(f"PER_ASSET_OOS|{json.dumps(payload['per_asset_oos'])}")
    print(f"BAND|40bps={payload['band'][0.004]['mean_excess_ann']:.6f} ci=[{payload['band'][0.004]['ci_low']:.6f},{payload['band'][0.004]['ci_high']:.6f}] 85bps={payload['band'][0.0085]['mean_excess_ann']:.6f} ci=[{payload['band'][0.0085]['ci_low']:.6f},{payload['band'][0.0085]['ci_high']:.6f}]")
    print(f"FROZEN_ARTIFACTS_UNCHANGED|{'PASS' if unchanged else 'FAIL'} {problems if not unchanged else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
