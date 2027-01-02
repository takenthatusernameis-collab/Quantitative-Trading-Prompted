# Corrective invocation 279 (2027-01-02T09:30–09:50Z) — 501→502 NON-SESSION LEAK FIXED; FOCUSED SUITES GREEN; FULL SUITE RUNNING

## What changed (durable)

- `research/extend_paper_trading_state.py` — `run_extension()` now filters the
  market slice handed to `run_daily_paper_update()` (and used for the provider
  digest) to actual NYSE trading sessions, and guards that the target row is
  present after filtering. Previously only the *candidate scan* filtered
  non-sessions; the update slice and digest still contained any holiday/weekend
  rows returned by the feed.
- `tests/test_paper_trading_extend.py` — added
  `test_501_to_502_holiday_row_is_excluded_from_update_slice_and_digest`, which
  pins the exact 501→502 transition with a provider-style frame that returns
  the 2027-01-01 holiday row and the 2027-01-02/03 weekend rows, and asserts:
  target 2027-01-04; update slice == ["2026-12-31", "2027-01-04"]; state
  cumulative_dates == ["2026-12-31", "2027-01-04"] with no 01-01/02/03;
  digest `previous_session == "2026-12-31"` and `slice.rows == 2`; and a clean
  idempotency re-run (0 writes, sha unchanged).
- Added `import json` to the test module.

## Root cause and reproduction

The candidate scan in `run_extension` filtered dates through `_is_non_trading_day`,
but the second fetch's `market_slice = all_data.loc[:target]` was not filtered.
A feed that returns a holiday row (the code explicitly anticipates merged/stale
feeds) was therefore passed to the simulation and to `build_provider_digest`.

Reproduction before the fix (synthetic frame with
2026-12-30/31, 2027-01-01/02/03/04, stub update, gate instant
2027-01-04T22:00:00Z):

- `target 2027-01-04 extended 1 writes 1`
- update slice dates:
  `['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02', '2027-01-03', '2027-01-04']`
- digest: `session 2027-01-04 previous_session 2027-01-03 rows 6`

So the digest recorded a Saturday as the prior session, and the simulation
received non-session rows. Normal provider feeds omit non-sessions, so the
common path was unchanged; the defect is real for feeds that return them and
for the digest attestation.

The new test fails on the pre-fix source (verified by stashing only the source
hunk): the slice assertion reports
`['2026-12-31', '2027-01-01', '2027-01-02', '2027-01-03', '2027-01-04']`
instead of `['2026-12-31', '2027-01-04']`. With the fix, it passes.

## Fresh verification (observed 2027-01-02T09:30–09:50Z)

1. New regression + related holiday/gap tests:
   `pytest -q tests/test_paper_trading_extend.py::test_501_to_502_holiday_row_is_excluded_from_update_slice_and_digest tests/test_paper_trading_extend.py::test_gate_gap_20261224_to_20261228_single_write_digest_idempotent tests/test_extend_paper_trading_state.py::TestRunExtensionPurePaths::test_holiday_hold_filters_holiday_row_and_writes_nothing tests/test_extend_paper_trading_state.py::TestRunExtensionPurePaths::test_holiday_hold_when_feed_omits_holiday_row`
   → `4 passed in 0.60s`. EXIT=0.
2. Focused cmd5 7-module suite (194 baseline + new test):
   `pytest -q tests/test_paper_trading_extend.py tests/test_drift_persistence.py tests/test_verify_monday_extension_path.py tests/test_verify_forward_extension_path.py tests/test_real_extension_path.py tests/test_state_aggregate_audit.py tests/test_rolling_63d_gate_refresh.py`
   → `195 passed in 433.25s (0:07:13)`. EXIT=0.
3. Related digest/handoff/gate/extension tests:
   `pytest -q tests/test_provider_digest.py tests/test_verify_gate_time_forward_bar.py tests/test_handoff_hygiene.py tests/test_pre_gate_check.py tests/test_post_gate_handoff_consistency.py tests/test_extend_paper_trading_state.py`
   → `157 passed, 1 skipped in 107.37s`. EXIT=0.
4. `ruff check research/extend_paper_trading_state.py tests/test_paper_trading_extend.py` → `All checks passed!`. EXIT=0.
5. `git diff --check` → clean. EXIT=0.
6. Read-only `GATE_EPOCH=1799100000 STATE_SHA256=f3c00933… bash scripts/pre_gate_check.sh`
   at 2027-01-02T09:29:19Z → `PRE-GATE OK ... T-217841s remaining`,
   `state sha256 matches (f3c00933…); data/raw clean. STOP — do not re-run the cycle.`,
   `EXIT=0`. (It also warned that no fresh controller heartbeat was available,
   treating the session budget as unknown; the gate remains temporally
   unreachable.)
7. Full suite started in background at ~2027-01-02T09:43Z with the fix:
   `/tmp/kilo-venv/bin/python -m pytest -q -p no:cacheprovider tests`
   → log `/tmp/full_suite_inv279.log`; result appended when complete. The base
   commit `9b59fcd` was already green at `3626 passed, 6 skipped, 0 failed`
   (prior invocation 278, log `/tmp/full_suite_inv278b.log`); this re-run is
   the with-fix result.

## Integrity / scope

- `git status --porcelain` → only `M research/extend_paper_trading_state.py`
  and `M tests/test_paper_trading_extend.py` (plus this handoff record). No
  data/config changes: `git status --porcelain -- data/ config/` empty.
- Paper state unchanged: sha `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`,
  501 sessions, last_run 2026-12-31, nav 131258.20887264865.
- No bridge artifact for 2027-01-04; no state advance, no forced extend, no
  `--wait-until-gate`, no re-run of the 2027-01-01 holiday hold.
- The fix does not change thresholds, gates, costs, universe, workflow, or the
  promotion gate. Normal feeds (which omit non-sessions) produce an identical
  filtered slice, so the common-path behavior is unchanged.

## Deferred / closure status

- Deferred observation #1 (holiday handling): the `build_readiness` next-session
  fix was already committed; this fix closes the remaining update-slice/digest
  leak for feeds that return non-session rows. The new test pins the exact
  501→502 transition.
- Deferred order-dependent incumbent test: not the cause; passes in the focused
  and related suites. No preemptive test/gate modification.
- Full suite with the fix: running; result appended when complete. If it
  reproduces a failure, it will be localized before any further change.

## Blocker (temporal, unchanged)

Gate epoch `1799100000` (2027-01-04T22:00:00Z) is ~217841s away; the controller
cutoff is 2027-01-02T12:53:23Z. The 501→502 cycle cannot run or be waited
within this session. Per `NEXT_AGENT_TASK.md` step 4 and the Continuation Rule:
no mutating extend/bridge, no `--force`, no bridge artifacts, no state advance,
no task-file rewrite for timestamp-only reasons. Do not re-run the 2027-01-01
holiday hold.

## Next distinct investigation (bounded, non-recursive)

1. At/after `2027-01-04T22:00:00Z`, bridge-check the 2027-01-04 artifacts; if
   absent and budget reaches the gate, run exactly once the pinned base sha via
   `scripts/post_gate_orchestrator.sh` (no `--force`; `--wait-until-gate` only
   if budget reaches the gate). Verify 502 / last_run 2027-01-04 / sha change /
   idempotency 0 / cmd5–cmd8 / audits, regenerate `candidate_shortlist_934.md`,
   and retarget to 502→503 at `2027-01-05T22:00:00Z` (epoch `1799186400`) with
   the new post-502 sha. The new slice-filter should be exercised by the real
   run if the provider returns any non-session row; the digest must show
   `previous_session == 2026-12-31`.
2. If Jan 4 is unexpectedly a hold, do not force; verify the hold handoff and
   retarget to the next trading-day gate.
3. If the full suite with the fix completes and is green, record it here; if it
   fails, localize before any further change.