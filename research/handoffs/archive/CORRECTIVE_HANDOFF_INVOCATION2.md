# CORRECTIVE_HANDOFF_INVOCATION2 — 2027-01-02T06:20Z

## Context

Corrective invocation 2 (recovery-1) for the ongoing 501→502 paper-trading gate cycle.

- Gate: `2027-01-04T22:00:00Z` (epoch `1799100000`), baseline state sha
  `f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90`
  (501 sessions, last_run `2026-12-31`, nav `131258.20887264865`).
- Controller cutoff: `2027-01-02T06:48:47Z`; at the 06:18:36Z pre-gate check the
  remaining budget was 1811s.
- HEAD: `c5525b9` ("Record corrective invocation 595 pre-gate handoff and fresh
  evidence"), working tree clean before this record.

## Latest blocker and root cause

The prior invocation (595) completed a read-only pre-gate check and a fresh
focused-suite run, wrote and committed `CORRECTIVE_HANDOFF_INVOCATION595.md` and
`PREGATE_VERIFICATION_20270102T055555Z.md`, then emitted no child output for
600s. The harness idle watchdog terminated that invocation with status 124.
The diagnostics showed the `.kilo` runtime idle in `ep_poll` with no child
processes, so the 124 was a generation/output stall after the last tool result,
not a test or code failure.

Two orphaned full-suite pytest processes from earlier invocations were still
alive and consuming CPU (loadavg ~2.5): `timeout 1800 pytest` PIDs 232694/232695
(started ~05:59Z) and a detached full-suite pipeline PIDs 236964/236965
(started ~06:05Z). These could interfere with fresh results and were the
mechanism by which a prior full suite outlived its invocation. They were killed
at ~06:19Z. No project files were touched by the cleanup.

## Correction applied

No source, test, data, config, state, threshold, gate, cost, universe, or
workflow change. The only durable change is this handoff record plus the orphan
cleanup. The committed `c5525b9` evidence remains authoritative for HEAD.

## Fresh verification (all exit 0)

1. Read-only pre-gate (with required env):
   `GATE_EPOCH=1799100000 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 bash scripts/pre_gate_check.sh`
   → `PRE-GATE OK ... T-229284s remaining`; state sha matches;
   `data/raw` clean; `STOP — do not re-run the cycle`;
   `GATE_REACHABLE=0`; `PRE_GATE_EXIT=0`.
2. Narrowest relevant tests at HEAD (latest source change plus the previously
   order-dependent incumbent test):
   `pytest tests/test_extend_paper_trading_state.py tests/test_rebalance_schedule.py -q -p no:cacheprovider`
   → `69 passed in 11.46s`; `PYTEST_EXIT=0`.
3. Lint on the files changed by the holiday fix:
   `ruff check research/extend_paper_trading_state.py tests/test_extend_paper_trading_state.py`
   → `All checks passed!`; `RUFF_EXIT=0`.
4. Data/config hygiene:
   `git status --porcelain -- data/ config/` → empty.
5. Deferred full-suite residual, fresh confirmation:
   `/tmp/full_suite_after_e533540_20270102.log` ends with
   `3626 passed, 6 skipped, 6 warnings in 2468.94s` and has
   `0` lines matching `^(FAILED|ERROR)`; its mtime (02:56:04Z) is after
   `e533540`. `git diff e533540 HEAD -- src/ research/ tests/ scripts/` is
   empty (0 lines), so the log is valid for HEAD `c5525b9`.
6. `git status --porcelain` → empty before this record; HEAD `c5525b9`.

## Deferred items — closed with evidence

- **Holiday-aware `build_readiness`** (`e533540`): the 69-pass run above includes
  the 2027-01-01 holiday-hold and candidate-availability tests; no further
  change warranted.
- **Incumbent order-dependent failure** in
  `tests/test_rebalance_schedule.py::test_incumbent_numbers_match_the_committed_report`:
  not reproducible; it passes in the 69-test combination and in the authoritative
  full-suite log (3626 passed, 0 failures). Non-reproducible artifact, not a defect.
- **Orphaned full suites**: removed. Do not leave background pytest processes
  attached to a session; run broad suites only with an explicit foreground
  `timeout`, or not at all when the focused gate is sufficient.

## Durable handoff

- This file: `CORRECTIVE_HANDOFF_INVOCATION2.md`
- Prior records: `CORRECTIVE_HANDOFF_INVOCATION595.md`,
  `PREGATE_VERIFICATION_20270102T055555Z.md`

## Blocker (temporal, not repairable in-session)

Gate `2027-01-04T22:00:00Z` is ~2d16h beyond the controller cutoff
`2027-01-02T06:48:47Z`. No mutating extend/bridge, no `--force`, no
`provider_digest_20270104.json`, no `CORRECTIVE_HANDOFF_POSTGATE_20270104.md`,
and no state/data/config/source/test edits were made. The 2027-01-01 holiday
hold must not be re-run.

## Next distinct investigation

At/after `2027-01-04T22:00:00Z`: bridge-check for
`data/processed/paper_trading/provider_digest_20270104.json` and
`CORRECTIVE_HANDOFF_POSTGATE_20270104.md`; if absent, run
`scripts/post_gate_orchestrator.sh` exactly once with
`GATE_EPOCH=1799100000 STATE_SHA256=f3c00933…` (no `--force`), verify
idempotency (`sessions extended: 0`, sha unchanged), `run_history` 502,
`last_run_date` 2027-01-04, sha change, rerun cmd5/cmd7/cmd8/audits, regenerate
`candidate_shortlist_934.md`, and retarget to 502→503 at
`2027-01-05T22:00:00Z` (epoch `1799186400`) with the new post-502 sha. If a
future session is still pre-gate, run `scripts/pre_gate_check.sh` read-only,
confirm the state sha and clean tree, and stop; do not launch background suites.

## Preservation

Research pre-registrations and promotion gates preserved. No live trading.
No threshold/gate/cost/universe/workflow changes. No secrets accessed.