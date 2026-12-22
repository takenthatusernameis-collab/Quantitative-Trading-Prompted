# Risk overlay alignment defect: Series returns + string-column weights silently produce an all-zero portfolio

- Date: 2026-12-22T09:20Z
- Status: OPEN (not fixed; behavioral change would alter committed research outputs, so it is the next bounded task)
- Detected by: `tests/test_evaluation_risk.py::test_series_returns_with_string_weight_columns_is_broken` (strict xfail) added this session
- Files: `src/evaluation/risk.py` (untouched), `research/tsmomentum_same_session_vol_correction.py`, `research/run_cycle5.py`, `research/run_cycle3.py`, `research/run_cycle4.py`

## Symptom

`volatility_target_overlay`, `drawdown_control_overlay`, and `combined_risk_overlay` accept `returns: pd.Series`
per their signatures/docstrings, but compute the portfolio return as:

```python
port_ret = (weights * daily_ret).sum(axis=1)          # volatility_target_overlay / drawdown_control_overlay
vol_port_ret = (vol_targeted_weights * daily_ret).sum(axis=1)   # combined_risk_overlay
net_ret = (scaled_weights * daily_ret).sum(axis=1) - costs      # all three
```

When `weights` has string column labels (asset names, e.g. `A0/A1/A2` or real tickers) and `daily_ret` is a
`pd.Series` indexed by dates, `DataFrame * Series` aligns the Series index with the DataFrame **columns**
(pandas default `axis="columns"`), not with the DataFrame index. The result is a frame with NaN values
(the union of asset columns and dates), `.sum(axis=1)` skips the NaN and yields `0.0`, so:

- `port_ret` is all zeros -> realized vol is 0 -> `realized_vol_scale` is 0 everywhere -> `scaled_weights` is 0
- `net_ret` is an all-zero series; `metrics["avg_exposure"] == 0.0`, `trade_count == 0`, annualized vol 0
- no exception, no warning; the overlay silently "works" as a flat cash book

The same applies to `(vol_targeted_weights * daily_ret)` inside `combined_risk_overlay`.

## Minimal reproduction (verified live, 2026-12-22T09:15Z)

```python
import numpy as np, pandas as pd
from src.evaluation.risk import volatility_target_overlay, realized_vol_scale

idx = pd.date_range("2020-01-01", periods=120, freq="D", tz="UTC")
rets = pd.Series(np.random.default_rng(5).normal(0.001, 0.01, 120), index=idx)   # documented Series input
w = pd.DataFrame(np.random.default_rng(9).uniform(0, 1, (120, 3)),
                 index=idx, columns=["A0", "A1", "A2"])
w = w.div(w.sum(axis=1), axis=0)

net, metrics = volatility_target_overlay(rets, w, target_vol=0.15, vol_lookback=21,
                                        commission_bps=1.0, slippage_bps=2.0)
print(net.head().tolist())          # [0.0, 0.0, 0.0, 0.0, 0.0]  (all 120 are 0.0)
print(metrics["avg_exposure"])      # 0.0

# correct alignment for comparison:
print(w.mul(rets, axis=0).sum(axis=1).head().tolist())   # non-zero portfolio returns
```

Observed: `net_ret` is `0.0` for every session and `avg_exposure == 0.0`. With a `DataFrame` of returns
(T x assets, columns matching the weight columns) the same call produces a non-degenerate, non-zero series,
which is the shape `research/run_cycle4.py:118` passes.

## Why the existing checks did not catch it

1. `tests/test_evaluation_risk.py` originally used a date-indexed `Series` with string-column weights and
   asserted only types/keys (`isinstance(net_ret, pd.Series)`, key presence), so the all-zero result passed.
2. `research/tsmomentum_same_session_vol_correction.py:731-737` passes
   `asset_returns = default_path["daily_ret"].sum(axis=1)` (a Series) with string-column `gated` weights,
   then compares the new helpers against a frozen copy in the same file (`legacy_volatility_target_overlay`,
   lines 256-280) that contains the identical expression. Both are zero, so
   `default_risk_overlay_helpers_are_bit_identical_to_the_pre_change_implementation` passes with diff 0.0
   while both are wrong.
3. `research/run_cycle5.py:124` and `:629` replicate the same expression for the same reason.

## Impact

- Any caller using the documented Series input with named-asset weights receives a flat zero-return book:
  risk overlays report zero exposure/Sharpe/turnover instead of the intended vol-targeted/decreasing-exposure
  result. This understates risk-managed activity and would misstate any metrics derived from those overlays.
- The DataFrame path (returns matrix aligned to weight columns) is correct and is what `run_cycle4` uses, so
  committed run_cycle4-style numbers are not affected by this defect.

## Proposed fix (next task, smallest sufficient change)

Use explicit row-wise alignment in `src/evaluation/risk.py`:

```python
port_ret = weights.mul(daily_ret, axis=0).sum(axis=1)
...
net_ret = scaled_weights.mul(daily_ret, axis=0).sum(axis=1) - costs
```

Apply to the three portfolio computations in `volatility_target_overlay`, `drawdown_control_overlay`, and
`combined_risk_overlay` (and, if the frozen copies are meant to stay byte-identical, either update them in
lockstep or keep them frozen and document that the legacy copies retain the defect). Then:

1. flip `test_series_returns_with_string_weight_columns_is_broken` from xfail to a passing regression test
   (assert non-zero net returns, `avg_exposure > 0`, and equality with a manual `.mul(axis=0)` composition);
2. re-run `research/tsmomentum_same_session_vol_correction.py`'s new-vs-legacy comparison and inspect whether
   the legacy copy must be updated or the check re-scoped;
3. re-run the focused gate suite, drift, coverage, reconciliation, and confirm `data/processed/paper_trading_state.yaml`
   sha and `data/raw` cleanliness are unchanged (this is a research-utility fix, not a state mutation);
4. re-derive any committed report that quotes metrics from the Series path before/after, and record the delta.

## Verification status of this report

- Repro and all numbers above re-derived live at 2026-12-22T09:15–09:20Z with `/tmp/kilo-venv/bin/python`
  (Python 3.14.4, pandas 3.1.2).
- The xfail marker is `strict=True`, so the suite goes red if someone "fixes" it without flipping the marker
  or if the defect is reintroduced.
- No source, state, `data/raw`, config, threshold, gate, cost, universe, or workflow file was modified.