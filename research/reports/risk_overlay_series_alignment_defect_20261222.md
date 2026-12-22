# Risk overlay alignment defect: Series returns + string-column weights silently produce an all-zero portfolio

- Date: 2026-12-22T09:20Z
- Status: FIXED 2026-12-22T10:07:54Z (commit 9c6f929). The historical defect, reproduction and impact are
  retained below for audit; the applied fix and verification are in "Fix applied" and "Verification status".
- Detected by: `tests/test_evaluation_risk.py::test_series_returns_with_string_weight_columns_is_broken`
  (strict xfail, since flipped to the passing `..._is_aligned` regression test)
- Files: `src/evaluation/risk.py` (fixed), `research/tsmomentum_same_session_vol_correction.py`
  (Series mirror helpers updated; the two frozen DataFrame copies unchanged),
  `research/run_cycle5.py`, `research/run_cycle3.py`, `research/run_cycle4.py`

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

## Fix applied (2026-12-22T10:07:54Z, commit 9c6f929)

The proposed row-wise alignment is implemented in `src/evaluation/risk.py` at lines 58, 67, 87, 102,
133, 139 and 157:

```python
port_ret = weights.mul(daily_ret, axis=0).sum(axis=1)
...
net_ret = scaled_weights.mul(daily_ret, axis=0).sum(axis=1) - costs
```

This covers all three portfolio computations in `volatility_target_overlay`, `drawdown_control_overlay`
and `combined_risk_overlay`. The two genuinely frozen DataFrame copies in
`research/tsmomentum_same_session_vol_correction.py` (`legacy_apply_overlay`, `legacy_target_weights`)
are intentionally unchanged; the two Series mirror helpers (`legacy_volatility_target_overlay`,
`legacy_combined_risk_overlay`) were updated to fixed mirrors so the Series parity check is meaningful,
with docstrings stating they are mirrors kept in sync with `risk.py`.

`tests/test_evaluation_risk.py::test_series_returns_with_string_weight_columns_is_aligned` is now a
passing regression test (the former strict-xfail contract test was flipped), and the zero-volatility
fixture uses exact zeros so `replace(0, nan)` is actually exercised. No gate, threshold, universe, cost
model, Sharpe convention, parameter, hypothesis or drift flag was changed; `data/` and `config/` are
byte-identical and the paper-trading state sha is unchanged.

## Verification status (2026-12-22T10:04–10:07Z, all EXIT=0)

- Repro and all original numbers re-derived live at 2026-12-22T09:15–09:20Z with `/tmp/kilo-venv/bin/python`
  (Python 3.14.4, pandas 3.1.2).
- `pytest -q tests/test_evaluation_risk.py` → 26 passed in 0.59s.
- `pytest -q tests/test_post_gate_orchestrator.py tests/test_candidate_shortlist_934.py tests/test_evaluation_risk.py`
  → 119 passed in 30.64s (re-run this session: 119 passed in 30.64s).
- `/tmp/verify_risk_fix.py` → OVERALL: PASS (12/12): DataFrame results numerically identical to the pre-fix
  expressions (max|diff| = 0.0 for the canonical case); Series results now non-zero (gross 1.0154 / 1.0154 /
  2.6202) where the old path was 0.0, each equal to the frozen mirror (max|diff| = 0.0).
- `/tmp/test_edge_cols.py` → 5/5 DataFrame column-order/subset cases finite (120/120), no NaN,
  max|diff| vs pre-fix ≤ 1.8e-18 (machine epsilon); the `DIFF` labels are strict-equality noise on ~1e-18
  floats, not behavioral change.
- `research/drift_invariant_check.py` → sessions=494 regime_transitions=9 high_turnover_sessions=9
  threshold=0.5, DRIFT_EXIT=0.
- `research/paper_record_raw_coverage_audit.py` → OVERALL: PASS (494/466/28, attested=22), COVERAGE_EXIT=0.
- `research/paper_trading_artifact_reconciliation_audit.py` → OVERALL: PASS (attested=0), RECON_EXIT=0.
- `ruff check src scripts` → All checks passed, RUFF_REPO_EXIT=0.
- `py_compile` on the changed files → COMPILE OK.
- `sha256sum data/processed/paper_trading_state.yaml` → `1ebbebb6052bfae3d22a2c93368bda2517af3e2b438d78b5bf1b693056d1e8e3`
  (unchanged; 494 sessions, last_run 2026-12-21, NAV 131189.64902767597).
- `git status --porcelain -- data/raw` → empty (canonical cache clean).
- The strict-xfail marker is gone; the suite goes red if the defect is reintroduced without the regression
  test or if the marker is re-added.
- No state, `data/raw`, config, threshold, gate, cost, universe, or workflow file was modified by the fix.