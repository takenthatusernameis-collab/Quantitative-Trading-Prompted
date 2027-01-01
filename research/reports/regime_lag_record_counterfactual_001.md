# Paper record under point-in-time regime exposure (record-level counterfactual)

*Generated: 2027-01-01T22:07:51Z*
*Candidate: `tsmomentum_spytrend_001` (incumbent). Nothing is promoted, re-fit or re-ranked.*
*Reproduction: `/tmp/kilo-venv/bin/python research/regime_lag_record_counterfactual_001.py`*

## 1. Question

`research/reports/tsmomentum_regime_lookahead_audit_001.md` measured the
same-session feedback of the SPY-200dSMA regime factor on the walk-forward
backtest. It did not replay the committed paper-trading record, so the
record-level cost of that defect was unmeasured. The promotion decision is
taken on the record, which makes that the relevant quantity.

## 2. Validation window

The record is only usable where the committed production path actually
reproduces it. Both paths below are `src.simulation.engine.run_simulation`
output on the committed cache; the point-in-time path differs only by the
committed opt-in switch `lag_regime_exposure=True`.

| Quantity | Value |
| --- | --- |
| Record sessions | 501 |
| Record sessions the current cache cannot produce | 35 (2026-11-11 .. 2026-12-31) |
| Common sessions | 466 |
| Reproducible trailing window | 2025-03-27 .. 2026-11-10 (409 sessions) |
| Excluded earlier sessions (cache revision) | 57 (2025-01-02 .. 2025-03-26) |

The excluded prefix is not patched or re-weighted: those sessions were
generated before the committed cache changed and cannot be reproduced from any
committed price file. The six post-cache sessions (2026-11-11 onward) are the
known `unverified` set of `research/paper_record_raw_coverage_audit.py`.

## 3. Record-level result over the reproducible window

| Exposure convention | NAV | Total return | Ann. return | Sharpe | Max drawdown | Min rolling-63d Sharpe |
| --- | --- | --- | --- | --- | --- | --- |
| Committed (session t's own close) | 131713.77 | 0.317138 | 0.184975 | 1.740570 | -0.065625 | -2.120279 |
| Point-in-time (shift(1)) | 127944.09 | 0.279441 | 0.163963 | 1.561853 | -0.066864 | -2.120279 |

Over the same 409 sessions the same rule, costs and overlay
deliver Sharpe **1.740570 -> 1.561853**
(-0.178717), total return
**31.7138% -> 27.9441%**
(-3.7697%) and max drawdown
**-6.5625% -> -6.6864%**.

Sessions whose applied exposure differs between the two paths:
3 (2025-05-12, 2026-03-19, 2026-04-08).

## 4. Exposure-flip census (record only, cache-independent)

A session can only be gated on its own close if its exposure differs from the
previous session's exposure. The record has 11 such sessions out of
501:

| Session | Exposure at t-1 | Exposure at t |
| --- | --- | --- |
| 2025-03-10 | 1 | 0 |
| 2025-03-24 | 0 | 1 |
| 2025-03-26 | 1 | 0 |
| 2025-05-12 | 0 | 1 |
| 2026-03-19 | 1 | 0 |
| 2026-04-08 | 0 | 1 |
| 2026-11-18 | 1 | 0 |
| 2026-12-01 | 0 | 1 |
| 2026-12-04 | 1 | 0 |
| 2026-12-24 | 0 | 1 |
| 2026-12-29 | 1 | 0 |

All 80 zero-exposure record sessions are entered and
exited on these sessions, so every one of them was decided with same-session
information. The point-in-time record would have moved one session later on
each, which is exactly what the window table above prices.

## 5. Interpretation and boundaries

* The record's Sharpe is **overstated** by the same-session convention by
  -0.178717 over the reproducible window. That is the
  quantity a forward test may not claim.
* The terminal rolling-63d Sharpe is **[unaffected / affected]**: the last
  exposure flip inside the cache (`2026-11-18`) lies beyond the coverage end,
  and the minimum rolling-63d Sharpe of the window
  (-2.120279 committed vs
  -2.120279 lagged) belongs to a stretch with no flip.
  The stored drift flag therefore stays valid as a *description of the record*,
  but the record is not a point-in-time forward test.
* The live implication is stronger than the historical one: on 2026-11-18 the
  record liquidated to cash using that session's own close. That decision is
  not executable in real time, and the six sessions after the cache coverage
  end cannot be re-derived at all -- this is the provenance limitation already
  recorded in `research/reports/paper_record_raw_coverage_001.md`.
* Nothing is promoted. `research/go_no_go_evaluation.py` already reports
  **NO-GO** on the committed record; this measurement only tightens the
  interpretation of that record.
* No state, config, threshold, gate, cost model, universe or committed artifact
  is modified. `data/` and `config/` are hashed before and after the run.

## 6. Verification

```bash
/tmp/kilo-venv/bin/python research/regime_lag_record_counterfactual_001.py
/tmp/kilo-venv/bin/python -m pytest -q tests/test_regime_lag_record_counterfactual_001.py
/tmp/kilo-venv/bin/ruff check research/regime_lag_record_counterfactual_001.py tests/test_regime_lag_record_counterfactual_001.py
```

data/ digest before/after: `0d64ef3cac38370387df24909d360b732bf3118a570fce42e35cfc24b800d226` (unchanged)
config/ digest before/after: `03b8be2f231f07bf9e44dab0cb31648fa49188fc32c96789582a5c40f17c6453` (unchanged)
