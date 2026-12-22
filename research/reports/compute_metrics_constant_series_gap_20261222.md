# compute_metrics constant-series numerical gap (2026-12-22)

## Status

FIXED in this change (2026-12-22). The strict-xfail contract was flipped to a
passing regression test and a second constant-negative/Sortino regression was
added. The fix is the smallest exact guard that mirrors the existing
`src/evaluation/sharpe.py` convention: `ptp == 0.0` forces the volatility to
zero, which closes the Sharpe and Sortino divisions by failing closed. It is
bit-identical for every non-constant series, so no committed artifact number
produced from a real (non-constant) return path changes.

## Fix applied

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

## Fix applied

`src/backtest/engine.py::compute_metrics` now forces `ann_vol = 0.0` when
`n_days > 1` and `np.ptp(returns.to_numpy()) == 0.0`, and forces
`downside_vol = 0.0` when the downside subset has `ptp == 0.0`. (`Series.ptp`
is unavailable on the repo's pandas 3.1.2, so the numpy peak-to-peak is used,
matching `src/evaluation/sharpe.py`.) This only changes exactly-constant
series (`ptp == 0.0`), leaving all non-constant paths bit-identical.

## Verification (re-derived live 2026-12-22T11:40Z)

1. `pytest -q tests/test_backtest_engine_periods.py` -> **25 passed**, 0 xfailed.
2. Focused gate + consumer suite
   (`test_post_gate_orchestrator.py`, `test_candidate_shortlist_934.py`,
   `test_evaluation_risk.py`, `test_eval_cryptofunding.py`,
   `test_paper_trading_drawdown.py`) -> **197 passed**, PYTEST_EXIT=0.
3. Remaining `compute_metrics` consumers
   (`test_month_end_candidate_reaudit.py`, `test_eval_cryptofunding_001.py`) ->
   **44 passed**; synthetic-constant callers
   (`test_tsmomentum_fold_regime_attribution.py`,
   `test_regime_lag_record_counterfactual_001.py`, `test_drift.py`) -> **99 passed**.
4. `ruff check src scripts` -> All checks passed. (`ruff format --check` reports
   pre-existing reflows elsewhere in `engine.py`/this test file, none on the
   added lines; not reformatted to keep the diff minimal.)
5. Direct repro: constant positive -> `annualized_volatility=0.0`,
   `sharpe_ratio=0.0`, `sortino_ratio=0.0`; constant negative -> vol 0.0,
   sortino 0.0. A non-constant series matches the pre-fix closed form exactly
   (`vol 0.2922519461013049`, `sharpe 1.5046386624224064`, `sortino
   2.498526564865526`).
6. `research/drift_invariant_check.py` -> `sessions=494 regime_transitions=9
   high_turnover_sessions=9 threshold=0.5`, DRIFT_EXIT=0.
7. `paper_record_raw_coverage_audit.py --extend-before 2026-11-30` ->
   `OVERALL: PASS` (494/466/28, attested=22).
8. `paper_trading_artifact_reconciliation_audit.py --no-report` ->
   `OVERALL: PASS` (attested=0, window 2025-01-02..2026-12-21).
9. `sha256sum data/processed/paper_trading_state.yaml` unchanged
   (`1ebbebb6052bfae3d22a2c93368bda2517af3e2b438d78b5bf1b693056d1e8e3`);
   `git status --porcelain -- data/raw` empty.
10. No committed report number was produced from a constant-return period: the
    only constant inputs are the synthetic tests above, and the real-data
    `compute_metrics` callers are non-constant. No erratum required.

## Scope boundaries

- Source (`src/backtest/engine.py`) plus regression tests and this record; no
  config, threshold, gate, cost, universe, workflow, state, or `data/raw`
  change.
- Only exactly-constant series change (all non-constant paths bit-identical),
  so no committed real-data artifact number is altered. Does not affect the
  post-gate extend, which does not call `compute_metrics` on the paper state
  path.