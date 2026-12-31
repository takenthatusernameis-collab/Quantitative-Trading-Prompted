# One implementation of the same-session volatility estimate everywhere, and the corrected successor backtest record for the incumbent (tsmomentum_vol_estimate_consolidation_001, Cycle 927)

## Status

- **OVERALL: PASS**
- Candidate: `tsmomentum_spytrend_001` (the incumbent)
- Default path: **bit-identical** to every script's pre-change implementation (max |diff| = 0.0, checked per script).
- Switch: `lag_vol_estimate` (default **off**) in all seven consolidated scripts; zero remaining inline same-session exposure estimates.
- Decision: **unchanged** -- NO-GO on both the published and the corrected path (failed gates: rolling_63d_sharpe, psr).
- Read-only: `data/` and `config/` byte-identical (**yes**); no committed artifact modified (**yes**); the published record and the committed paper-trading state are **not** overwritten.

## 1. Implementation consolidation (one implementation, one switch)

Each of the seven scripts that inlined the same-session volatility estimate now calls the shared `src.evaluation.risk.realized_vol_scale(port_ret, target_vol, lookback, lag_vol_estimate)` with `lag_vol_estimate=False` by default.  The default path of every script was compared against a frozen copy of its pre-change implementation on identical synthetic input; every comparison is max |diff| = 0.0, checked not asserted.

| Script | Before | After | Default path max |diff| |
|---|---|---|---|---|
| `run_cycle5._apply_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |
| `run_cycle13._incumbent_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |
| `run_cycle15._incumbent_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |
| `run_cycle15_c4_corrected._incumbent_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |
| `run_cycle18._incumbent_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |
| `run_cycle19._incumbent_overlay` | inline `rolling(...).std() * sqrt(252)` | `realized_vol_scale(..., lag_vol_estimate=False)` | max |diff| = 0.000e+00 |

Inventory result: **zero** remaining inline same-session exposure estimates in any production or research path. The only permitted copies are the frozen pre-change reference implementations kept in this tool and in its test file, labelled as such.

### Per-script checks

- [run_cycle5._apply_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle5 no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle13._incumbent_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle13._incumbent_overlay no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle15._incumbent_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle15._incumbent_overlay no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle15_c4_corrected._incumbent_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle15_c4_corrected._incumbent_overlay no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle18._incumbent_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle18._incumbent_overlay no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle19._incumbent_overlay default bit-identical (weights)]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [run_cycle19._incumbent_overlay no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [run_cycle19.build_overlay_weights default bit-identical]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [month_end_candidate_reaudit.overlay_weights default bit-identical]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [month_end_candidate_reaudit.overlay_weights no longer inlines the same-session estimate]: PASS (observed: routed through realized_vol_scale, expected: routed)
- [zero remaining inline same-session estimates in the seven scripts]: PASS (observed: none, expected: none)

## 2. Reproduction anchor (fail closed)

Nothing is published unless the default path reproduces the incumbent's published artefacts exactly as committed.

| Quantity | Published | Reproduced |
|---|---|---|
| 48-fold walk-forward mean OOS Sharpe | 0.947307 | 0.947307 |
| Same, from `research/run_cycle6.py::run_walkforward` | 0.947307 | 0.947307 |
| Folds | 48 | 48 |
| Committed sessions overlapping the price cache | 466 of 501 (max abs diff = 5.421e-20) |

The published record is resolved by content and all 48 published folds are reproduced: test windows exactly, OOS Sharpe to the published precision, trade counts exactly.

## 3. Corrected successor record (supersedes nothing)

This is a **successor reference that supersedes nothing**: the published record `research/experiments/tsmomentum_regime_filter_wf_001.md`, the committed paper-trading state and every other committed record remain byte-identical. The corrected numbers are **lower on every record-level statistic**; the decision stays **NO-GO**.

### 3.1 The corrected 48-fold walk-forward table

| Statistic | Published (same-session) | Corrected (lagged) |
|---|---|---|
| Folds | 48 | 48 |
| Mean OOS Sharpe (all folds) | 0.947307 | 1.318605 |
| Mean OOS Sharpe excl. the numerical-artefact fold | 1.431928 | 1.346660 |
| Mean OOS Sharpe excl. each path's own worst fold | 1.431928 | 1.357135 |
| Median OOS Sharpe | 1.293299 | 1.232060 |
| Std OOS Sharpe | 3.479770 | 0.940538 |
| Min OOS Sharpe | -21.829879 | -0.492313 |
| Max OOS Sharpe | 3.912105 | 3.912105 |
| Positive folds | 91.67% | 91.67% |
| Pooled OOS trades | 6013 | 6002 |

**Artefact-fold caveat.** The default path's minimum fold is fold 12 (-21.829879) -- the numerical artefact: a near-flat segment (242 of 244 flat sessions) scored on the backtest-baseline scale. On the corrected path the same segment is entirely flat (244 of 244 sessions flat, zero dispersion) and the estimator returns 0.000000; the corrected path's own worst fold is fold 13 (-0.492313). The corrected all-fold mean (1.318605) is therefore a zero replacing a pathology, not a better strategy: on the strictest comparable statistic (both paths with the artefact fold excluded) the corrected path is **lower** (1.346660 vs 1.431928), and so is each path's mean excluding its own worst fold (1.357135 vs 1.431928). The corrected walk-forward mean must never be quoted without this fold-level table.

### 3.2 The corrected SMA-window plateau table

The six pre-specified SMA windows of the published record, re-derived on the corrected path over the 2018-2026 test period.

| SMA window | Test Sharpe | Ann. Return | Max DD | Trades | Sortino | Profit Factor | Meets 0.9? |
|---|---|---|---|---|---|---|---|
| 150 | 1.4140 | 0.1478 | -0.0696 | 1189 | 1.6953 | 1.35 | YES |
| 175 | 1.3671 | 0.1436 | -0.0696 | 1222 | 1.6439 | 1.34 | YES |
| 200 | 1.2408 | 0.1327 | -0.0795 | 1216 | 1.4666 | 1.31 | YES |
| 226 | 1.1438 | 0.1240 | -0.0795 | 1252 | 1.3508 | 1.29 | YES |
| 250 | 1.1060 | 0.1205 | -0.0841 | 1300 | 1.3158 | 1.28 | YES |
| 277 | 1.0466 | 0.1153 | -0.0897 | 1324 | 1.2502 | 1.26 | YES |
Windows with Sharpe >= 0.9: 6/6 (informational; the plateau gate is not part of this cycle).

### 3.3 The corrected 2018-2026 test-period statistics (own-path backtest)

| Statistic | Published (same-session) | Corrected (lagged) |
|---|---|---|
| Sharpe (backtest-baseline scale) | 1.417752 | 1.335983 |
| Max drawdown | -0.077940 | -0.079543 |
| Trade count | 1196 | 1194 |
| Annualized return | 0.144648 | 0.139767 |
| Annualized turnover | 13.3206 | 13.3534 |
| Annualized volatility | 0.087919 | 0.089647 |

The corrected path's own backtest reference is 1.335983, below the unchanged fixed reference 1.4178 measured on the same-session path. A corrected live record compared against the unchanged reference therefore faces a **stricter** bar than its own path's backtest; the comparison stays conservative.

### 3.4 The corrected record-level statistics and production gate table

| Statistic | Published | Corrected |
|---|---|---|
| Sessions | 466 | 466 |
| Canonical Sharpe | 1.583075 | 1.410227 |
| Trailing 63-session Sharpe (`rolling_63d_sharpe` gate value) | -1.439417 | -1.621363 |
| `rolling_63d_sharpe` gate (>= 0.9) | FAIL | FAIL |
| PSR (normal) vs 1.4178 | 0.592754 | 0.495713 |
| `psr` gate (>= 0.95) | FAIL | FAIL |
| Max drawdown | -6.562469% | -7.814098% |

| Gate | Published record | Corrected record | Threshold |
|---|---|---|---|
| `track_record_length` | 501.000000 | 466.000000 | >= 126 |
| `full_period_sharpe` | 1.463796 | 1.410227 | >= 0.9 |
| `rolling_63d_sharpe` | -1.557894 | -1.621363 | >= 0.9 |
| `max_drawdown` | -0.065625 | -0.078141 | >= -0.15 |
| `rolling_63d_max_dd` | -0.060466 | -0.073811 | >= -0.15 |
| `regime_flips` | 11.000000 | 11.000000 | >= 1 |
| `psr` | 0.526527 | 0.495713 | >= 0.95 |
| **decision** | **NO-GO** | **NO-GO** | failed gates: rolling_63d_sharpe, psr |

The corrected gate table is computed by the production code `src.simulation.evaluation.evaluate_go_no_go` on the corrected return series with the committed configuration. It is **NO-GO** with the same failed gates as the published path; the correction is not the cause of the gate failure and it does not rescue anything.

## 4. Corrected live paper-trading record start procedure (specified, not executed)

No live record is started in this cycle, no state file is written, and the fetcher is never called.  The following is an executable specification for a future cycle.

### 4.1 Configuration change

- Set `lag_vol_estimate: true` in the simulation config used to produce the new live record (the committed `config/simulation_candidate_001.yaml` and `config/paper_trading_config.yaml` are **not** edited; the switch is applied to a **new** config file for the new record only).
- Do **not** set the switch on any config that feeds a committed record; a computed record must never mix the two paths.

### 4.2 New state file path

- Start a **new** state file (e.g. `data/processed/paper_trading_state_corrected_001.yaml`) with its own drift flags and gate table; do **not** append to or modify `data/processed/paper_trading_state.yaml` (the committed record).

### 4.3 Re-initialised drift flags and gate table

- Re-initialise the drift flags and the production gate table for the new record from its first session; the `track_record_length` gate requires 126 sessions, so promotion evidence restarts from zero while the committed record stays published and NO-GO.

### 4.4 Restart cost

- **126 sessions** must be re-accumulated before the `track_record_length` gate can be evaluated on the corrected record.

### 4.5 PSR-reference consequence

- The corrected path's own 2018-2026 backtest reference is 1.335983; the unchanged fixed reference 1.4178 is a **stricter** bar than that record's own backtest.  Measuring a corrected live record against the unchanged reference is conservative.

A record that mixes the same-session and the lagged paths measures neither; the two paths must never be concatenated into a single record.

## 5. What this cycle does NOT change

- It does **not** cause the `rolling_63d_sharpe` failure: the corrected failing window is worse (-1.621363 vs -1.439417).
- It does **not** rescue the promotion decision: the PSR gate still fails on the corrected path (0.495713 < 0.95), and the decision stays NO-GO.
- It does **not** change the incumbent's published verdict: the candidate remains a **Credible Candidate** by its published verdict and **NO-GO** for promotion.
- The corrected walk-forward mean is **not** an edge, a recovery or a promotion: on the comparable statistic it is lower than the published path.
- No gate, threshold, universe, cost model, Sharpe convention, parameter, hypothesis or drift flag is changed; no candidate is selected, re-fit or re-ranked; the shortlist and the promotion decision are not re-stated.

## 6. Checks

- [committed_record_loaded]: PASS (observed: 501 sessions (state paper_trading_state.yaml, last 2026-12-31), expected: >= 126 sessions and >= 126-session gate)
- [committed_record_series_are_length_consistent]: PASS (observed: returns 501, dates 501, run_history 501, expected: all equal)
- [excluded_sessions_are_only_the_post_cache_tail]: PASS (observed: 35 excluded session(s) after cache end 2026-11-10: ['2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20', '2026-11-23', '2026-11-24', '2026-11-25', '2026-11-27', '2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18', '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24', '2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31'], expected: every excluded date strictly after the cache's last session)
- [default_path_reproduces_every_committed_session]: PASS (observed: max |diff| = 5.421e-20, expected: <= 1e-12)
- [published_walk_forward_mean_reproduced]: PASS (observed: 0.947307472025, expected: 0.947307472025)
- [published_walk_forward_fold_count_reproduced]: PASS (observed: 48 folds, expected: 48 folds)
- [published_record_resolved_by_content]: PASS (observed: tsmomentum_regime_filter_wf_001.md, expected: 48 published folds)
- [published_fold_table_reproduced]: PASS (observed: windows 0, OOS Sharpe 0, trades 0, expected: 0 mismatches)
- [published_machinery_still_reproduces_the_published_mean]: PASS (observed: 0.947307472025, expected: 0.947307472025)
- [published_test_period_baseline_reproduced]: PASS (observed: Sharpe 1.417752, trades 1196, expected: all 8 documented values of run_cycle7::DOCUMENTED (mismatching: none))
- [zero remaining inline same-session estimates in the seven scripts]: PASS (observed: none, expected: none)
- [lagged_estimate_is_the_same_session_estimate_shifted_one_session]: PASS (observed: max |diff| = 0.000e+00, expected: 0.0)
- [opt_in_switch_changes_the_path]: PASS (observed: max |diff| = 2.206e-02, expected: > 0)
- [switch_defaults_are_off_in_every_entry_point]: PASS (observed: SimulationConfig(), from_yaml, PaperTradingConfig -> all False, expected: all False)
- [no_config_file_sets_the_switch]: PASS (observed: 0 non-corrected config file(s) mention the switch, expected: 0)
- [corrected_config_is_specification_only_exception]: PASS (observed: config/simulation_candidate_001_corrected.yaml sets lag_vol_estimate: true (specification-only, not an activated record), expected: declared exception present)
- [no_record_feeding_config_sets_the_switch]: PASS (observed: 0 record-feeding config(s) mention the switch, expected: 0)
- [committed_record_gate_value_reproduced]: PASS (observed: -1.439416898299, expected: -1.439416898299)
- [corrected_path_does_not_rescue_the_promotion_decision]: PASS (observed: default NO-GO, corrected NO-GO, expected: NO-GO on both paths)
- [corrected_path_is_worse_on_every_record_statistic]: PASS (observed: canonical 1.410227 < 1.583075, trailing -1.621363 < -1.439417, PSR 0.495713 < 0.592754, expected: lower on every record statistic)
- [corrected_record_matches_cycle926_values]: PASS (observed: canonical 1.410227, trailing -1.621363, PSR 0.495713, max DD -0.078141, expected: matches Cycle 926 corrected values)
- [corrected_walk_forward_matches_cycle926_values]: PASS (observed: mean 1.318605, excl artefact 1.346660, excl worst 1.357135, median 1.232060, worst fold 13 (-0.492313), trades 6002, expected: matches Cycle 926 corrected values)
- [corrected_sma_plateau_table_built]: PASS (observed: 6 windows, expected: 6 windows)
- [corrected_test_period_reference_is_lower]: PASS (observed: corrected 1.335983 < published 1.417752, expected: lower)
- [corrected_test_period_matches_cycle926_value]: PASS (observed: 1.335983, expected: 1.335983)
- [data_unchanged]: PASS
- [config_unchanged]: PASS
- [committed_artifacts_unchanged]: PASS

## 7. Reproduction commands

```bash
python research/tsmomentum_vol_estimate_consolidation.py
python -m pytest -q tests/test_tsmomentum_vol_estimate_consolidation.py
python -m pytest -q
git status --porcelain data/ config/
```
