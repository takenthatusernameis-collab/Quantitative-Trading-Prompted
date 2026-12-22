# compute_metrics constant-series numerical gap (2026-12-22)

## Status

OPEN (not fixed). Test-only regression contract added in
`tests/test_backtest_engine_periods.py::test_compute_metrics_constant_positive_returns_fail_closed_zero_sharpe`
(strict-xfail). No source change this session: fixing `compute_metrics` would
alter computed overlay/backtest metrics and could change committed report
numbers, so the fix is a separate bounded task with its own re-derivation
check.

## Evidence

`src/backtest/engine.py::compute_metrics` computes
`ann_vol = returns.std() * sqrt(periods_per_year)` and
`sharpe = (ann_return - rf) / ann_vol if ann_vol > 0 else 0.0`.
For a perfectly constant positive return series, floating-point summation makes
`returns.std()` a tiny non-zero value (~1e-17) instead of exactly 0.0, so
`ann_vol` is ~2.9e-17 (> 0) and `sharpe` is ~3.9e17 instead of the intended
fail-closed 0.0. Minimal repro (10 constant `0.01` returns, weights `1.0`/`0.0`):

```
returns = [0.01] * 10, weights = [[1.0, 0.0]] * 10
compute_metrics(...) -> annualized_volatility = 2.9027475788800784e-17
                       sharpe_ratio         = 3.883907157917566e+17
```

The exact-constant-zero case (`[0.0] * 10`) does produce exactly 0.0 and the
fail-closed branch (covered by a passing test). The gap is specifically the
floating-point non-exactly-zero std for a constant non-zero series.

The analogous guard already exists in `src/evaluation/sharpe.py`
(`ptp == 0.0 -> 0.0` in `sharpe_ratio` and `backtest_sharpe_ratio`), so
`compute_metrics` is inconsistent with the repository's own constant-series
convention.

## Defect mechanism

- `returns.std()` uses a floating-point mean; for a constant non-zero series
  the mean is not bit-identical to each element, leaving ~1e-17 deviations.
- `ann_vol > 0` therefore holds, bypassing the fail-closed branch.
- `sortino` is similarly affected through `downside_vol` when all returns are
  constant-negative (downside std also ~1e-17).

## Proposed fix (next bounded task)

Mirror the `sharpe.py` guard exactly (no invented epsilon):

- after `ann_vol = returns.std() * sqrt(ppy) if n_days > 1 else 0.0`, add
  `if returns.ptp() == 0.0: ann_vol = 0.0`
- for the downside branch, after
  `downside_vol = downside.std() * sqrt(ppy) if len(downside) > 1 else 0.0`,
  add `if len(downside) > 1 and downside.ptp() == 0.0: downside_vol = 0.0`

This only changes exactly-constant series (`ptp == 0.0`), leaving all
non-constant paths bit-identical.

## Verification plan for the fix

1. Flip the strict-xfail to a passing regression test (asserts
   `annualized_volatility == 0.0` and `sharpe_ratio == 0.0` for constant
   positive returns; also constant-negative for sortino).
2. Run `pytest -q tests/test_backtest_engine_periods.py` → all pass, 0 xfail.
3. Re-run the focused gate suite
   (`test_post_gate_orchestrator.py`, `test_candidate_shortlist_934.py`,
   `test_evaluation_risk.py`) and the compute_metrics consumers
   (`test_eval_cryptofunding.py`, `test_paper_trading_drawdown.py`).
4. Re-run `research/drift_invariant_check.py`,
   `paper_record_raw_coverage_audit.py`, and
   `paper_trading_artifact_reconciliation_audit.py`; confirm the state sha and
   `data/raw` are untouched.
5. Re-derive any committed number produced through `compute_metrics` on a
   constant-return period (grep the experiment/report corpus for such inputs).
   If a committed figure changes, file an erratum-style correction rather than
   silently editing the record.
6. `ruff check` clean; diff limited to `src/backtest/engine.py`, the test file,
   and the report.

## Scope boundaries

- Test-only this session; no source, config, threshold, gate, cost, universe,
  workflow, state, or `data/raw` change.
- Does not affect the post-gate extend (which does not call `compute_metrics`
  on the paper state path) and does not change any committed artifact by itself.