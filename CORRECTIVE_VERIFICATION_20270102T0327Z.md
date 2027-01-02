# Corrective Verification Record — Invocation 3 (2027-01-02T03:27Z)

- **Generated:** 2027-01-02T03:27:00Z UTC
- **Status:** PASS — focused verification genuinely re-ran and succeeded; the post-`e533540` full-suite rerun was externally terminated at 87% without a summary and is explicitly NOT claimed green
- **Mode:** corrective invocation 3; prior invocation 2 exited 124 (idle watchdog) after a redundant full-suite rerun with buffered output
- **Base:** HEAD `28bcd77`; state sha `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`; 501 sessions; `last_run_date=2026-12-31`; nav `131258.20887264865` (unchanged)
- **Code:** no source/test/data/config/state/gate/threshold/cost/universe/workflow change in this invocation. `e533540` ("Fix build_readiness holiday-aware candidate availability", 02:08Z) remains the only code fix; this invocation records and re-verifies it.

## What changed (durable)

- Added `CORRECTIVE_VERIFICATION_20270102T0327Z.md` and appended a matching entry to `CORRECTIVE_HANDOFF_CURRENT.md` (record-only). No code change; no gate/state/data/config/workflow change. The controller checkpoint commits per repo convention.

## Materially different approach vs the prior failed approach

- Prior invocation 2 ran a long full suite with output piped to `tail` (or redirected with no CLI output) and then went silent. The invoke wrapper's 600s idle watchdog killed the CLI (`exit 124`) while the suite was still running/buffered.
- This invocation (a) did not re-run a buffered long command, (b) treated the already-running post-fix rerun as partial evidence up to its external abort, (c) ran the narrow relevant suites with short/streaming executions and explicit exit codes, and (d) documented the abort precisely instead of claiming a green full suite.

## Fresh verification (directly observed, 2027-01-02T03:15–03:27Z)

1. Focused holiday/readiness file:
   `/tmp/kilo-venv/bin/python -m pytest -q -p no:cacheprovider tests/test_extend_paper_trading_state.py`
   → `45 passed in 0.60s`, EXIT=0.
2. Lint:
   `/tmp/kilo-venv/bin/ruff check research/extend_paper_trading_state.py tests/test_extend_paper_trading_state.py`
   → `All checks passed!`, EXIT=0.
3. Authoritative cmd5 7-module gate suite:
   `/tmp/kilo-venv/bin/python -m pytest tests/test_paper_trading_extend.py tests/test_drift_persistence.py tests/test_verify_monday_extension_path.py tests/test_verify_forward_extension_path.py tests/test_real_extension_path.py tests/test_state_aggregate_audit.py tests/test_rolling_63d_gate_refresh.py -q -p no:cacheprovider`
   → `194 passed in 61.99s`, EXIT=0.
4. Deferred incumbent test, isolated:
   `/tmp/kilo-venv/bin/pytest -q tests/test_rebalance_schedule.py::test_incumbent_numbers_match_the_committed_report`
   → `1 passed in 2.62s`, EXIT=0.
5. Pre-gate check:
   `GATE_EPOCH=1799100000 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 bash scripts/pre_gate_check.sh`
   → `PRE-GATE OK: now=1798859780 (2027-01-02T03:16:20Z) < gate 1799100000 (2027-01-04T22:00:00Z); T-240220s remaining.`
   `state sha256 matches ...; data/raw clean. STOP — do not re-run the cycle.`
   `GATE_REACHABLE=0: T-240220s > controller heartbeat (... cutoff 2027-01-02T06:48:47Z); remaining budget 12747s ... the post-gate cycle cannot run in this session — record this verdict and hand off.`
   EXIT=0.
6. Post-`e533540` full-suite rerun inspection:
   `/tmp/full_suite_after_e533540_rerun_20270102.log` ended at `[87%]` + 44 dots at `03:22:51Z` with **no pytest summary, no `FULL_EXIT`, 0 F/E outcome characters, and 0 FAILED/ERROR lines**; process 63059 was gone by 03:24Z. This is an external termination without a summary, not a test failure; it is not claimed green.
   Two complete clean-suite logs from `2027-01-02T01:40Z` (pre-`e533540`) both show 0 failed/errors: `3625 passed, 6 skipped` (2500.39s) and `3626 passed, 6 skipped` (2468.94s).
7. Integrity: `sha256sum data/processed/paper_trading_state.yaml` → `f3c00933…`; YAML `last_run_date: '2026-12-31'`; `git status --porcelain -- data/ config/` empty; `provider_digest_20270104.json` and `CORRECTIVE_HANDOFF_POSTGATE_20270104.md` both absent; worktree clean apart from this record before the controller checkpoint.

## Root cause of the 124 (operational, not code)

- The invoke wrapper enforces a 600s idle timeout. A ~41-minute full suite whose output is piped to `tail` (or redirected without CLI output) produces no CLI output for ~600s; the wrapper sends SIGTERM and reports exit 124 while the suite is still running. The durable correction is procedural: stream/poll progress or run the narrow relevant suite; do not wait silently on a buffered 41-minute command. No repo/infra change was made because the defect is in the invocation wrapper, not the project.

## Unresolved / not claimed

- Post-`e533540` full-suite green is **not claimed**: the only post-fix rerun was terminated at 87% without a summary. The change is covered by 45/45 focused tests, 194/194 cmd5, clean pre-fix full suites (0 failed), and 0 F/E in the aborted run. If a full-suite green claim is required, re-run alone with streaming output and explicit exit capture, no concurrent orchestrator/tsmomentum jobs, and a 90-minute bound.

## Next distinct investigation (bounded, non-recursive)

1. At/after `2027-01-04T22:00:00Z` (epoch `1799100000`), run the real 501→502 cycle once with `GATE_EPOCH=1799100000 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90` and **no `--force`**; verify `run_history` length 502 / `last_run_date=2027-01-04` / sha change / idempotency (`sessions extended: 0`, sha unchanged) / cmd5–cmd8 / audits; regenerate `research/experiments/candidate_shortlist_934.md`; retarget to 502→503 at `2027-01-05T22:00:00Z` (epoch `1799186400`) with the new post-502 sha. Do not re-run the 2027-01-01 holiday hold.
2. If the Jan 4 gate is unexpectedly a hold, do not force; verify the hold handoff and retarget to the next trading-day gate.
3. If a post-`e533540` full-suite green claim is required before the gate, run the full suite alone with streaming output and explicit exit capture, no concurrent jobs; do not re-run merely to repeat an already-green result.

### Verdict

CORRECTIVE_VERIFICATION=PASS — focused verification genuinely re-ran and succeeded fresh on 2027-01-02T03:27Z: 45/45 focused tests, 194/194 cmd5, ruff clean, isolated incumbent pass, `pre_gate` EXIT=0 with honest `GATE_REACHABLE=0` (gate 2027-01-04 unreachable before the 06:48:47Z cutoff), state sha unchanged at 501 sessions, bridge artifacts absent, data/config clean. The prior 124 was an idle-watchdog artifact from a buffered full-suite rerun, not a code defect; this invocation avoided that pattern and recorded it. The post-`e533540` full-suite rerun was externally terminated at 87% without a summary and is explicitly not claimed green. No code/data/config/state/gate change; the durable change is this record plus the handoff entry, for the controller checkpoint.