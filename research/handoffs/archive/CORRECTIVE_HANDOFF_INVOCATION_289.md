# Corrective Handoff — invocation 289 (2026-12-19T00:20Z)

## Entry blocker (not a repo defect)

`/home/runner/work/_temp/kilo-session-4-recovery-288.log` exited 1 with the
model-provider message `Sign up for free to continue and explore 500 other
models.` — an external provider/quota failure, not a code, state, or data
defect. The worktree was clean at HEAD `18d7a41` with only the pre-gate
`NEXT_AGENT_TASK.md` status block. No mutating work was possible from that
log alone, so this invocation re-derived the evidence from the repo and the
2026-12-18 cycle log.

## Root cause of the recurring 2026-12-18 cmd4c failure (materially different from the "missing /tmp/kilo-venv" theory)

The 2026-12-18 cycle did **not** fail for lack of a venv. All three tsmomentum
tools ran to completion (~3.5–4 min each) and wrote their committed
report/experiment files in place, then exited 1. Cause: each tool's
`committed_artifacts_unchanged` guard hashes every tracked file under
`research/reports` and `research/experiments`. Writing its own refreshed report
in place made the tool flag its own output (and the previous tool's output in
the same cmd4c batch) as a modified committed artifact, exit 1, and write a
report documenting `overall: FAIL` / `committed_artifacts_unchanged: false`.
The controller then committed that FAIL report (`55bd60e`, 22:08:22Z), so the
next cycle regenerated the same correct PASS content and failed again on the
same self/cross flag — a recurrent false failure, not a stale data state.

Evidence: `orchestrator_run_20261218_corrective3.log` shows cmd4c starting at
22:00:12Z, the second tool failing at 22:04:16Z, the third at 22:08:36Z, each
after a full ~4-min run and after printing its report; `git show
HEAD:research/reports/tsmomentum_same_session_vol_correction_001.md` contains
`"overall": "FAIL"` and `"committed_artifacts_unchanged": false`; re-running
that one tool from a clean tree with scratch outputs exits 0 and produces
PASS. The venv was present and functional at 22:00 (cmd2/cmd5/pytest used it;
a missing interpreter would fail in <1s with rc=127, not after 4 min with a
written report).

## Correction (smallest sufficient)

1. `scripts/post_gate_orchestrator.sh` cmd4c: run each tool with
   `--report-out` / `--experiment-out` into a scratch dir, validate all three,
   and only then install the six regenerated files into
   `research/reports|experiments/<tool>_001.md`. The read-only guard therefore
   still proves data/config and every other committed artifact are unchanged,
   while the tool's own expected refresh no longer self-flags. Installation is
   skipped if any tool exits non-zero. `TSMOM_ROOT`/`TSMOM_SCRATCH_DIR`
   override the targets for test isolation; `mkdir -p` creates destinations.
2. `tests/test_post_gate_orchestrator.py`: the stub now writes scratch
   report/experiment files; `_run` isolates `TSMOM_ROOT`/`TSMOM_SCRATCH_DIR`
   for any stubbed full cycle so tests cannot overwrite the repository's
   committed reports; the existing full-cycle test asserts the scratch args;
   new tests assert install after all tools pass and no install when one tool
   fails.
3. Regenerated `research/reports/tsmomentum_same_session_vol_correction_001.md`
   (and its experiment) to the accurate PASS content; the other two tools were
   already byte-identical, so only that one file changed.

No threshold, gate, cost, universe, clock-gate, state, or `data/raw` change was
made. No manual commit (AGENTS: controller checkpoints).

## Verification (actual commands and observed results)

- `bash -n scripts/post_gate_orchestrator.sh` → `BASH_OK`
- `/tmp/kilo-venv/bin/python -m pytest -q tests/test_post_gate_orchestrator.py`
  → `70 passed in 23.76s`
- `/tmp/kilo-venv/bin/python -m pytest -q tests/test_post_gate_orchestrator.py
  tests/test_pre_gate_check.py tests/test_post_gate_handoff_consistency.py
  tests/test_drift_persistence.py tests/test_drift_invariant_check.py`
  → `168 passed, 1 skipped in 28.12s`
- `/tmp/kilo-venv/bin/ruff check tests/test_post_gate_orchestrator.py` →
  `All checks passed!` (exit 0)
- `/tmp/kilo-venv/bin/ruff check src` → `All checks passed!` (exit 0)
- Real tools, two independent passes to scratch:
  `/tmp/kilo-venv/bin/python research/<tool>.py --report-out ... --experiment-out ...`
  → all three `RC=0` in both passes; second pass byte-identical to the installed
  files (`IDENTICAL` for all three tools) — regeneration is deterministic and
  the installed reports no longer self-flag.
- `research/drift_invariant_check.py` → `OK ... sessions=493
  regime_transitions=9 high_turnover_sessions=9 threshold=0.5`, exit 0
- `research/paper_record_raw_coverage_audit.py` → `OVERALL: PASS`
  (sessions=493 covered=466 unverified=27 attested=21), exit 0
- `research/paper_trading_artifact_reconciliation_audit.py` → `OVERALL: PASS`
  (attested=0), exit 0
- `GATE_EPOCH=1797717600 STATE_SHA256=0ea58e40... bash scripts/pre_gate_check.sh`
  → `PRE-GATE OK`, `GATE_REACHABLE=0` (T-77981s > remaining budget 16159s;
  cutoff 2026-12-19T04:49:38Z precedes gate 22:00:00Z), exit 0
- `git status --porcelain` → only
  `research/reports/tsmomentum_same_session_vol_correction_001.md`,
  `scripts/post_gate_orchestrator.sh`,
  `tests/test_post_gate_orchestrator.py`; `data/raw` untouched; state sha
  unchanged `0ea58e40…`.

## Unresolved / limits

- The 2026-12-19T22:00:00Z gate is unreachable in this session
  (cutoff ~04:49:38Z < gate). No mutating extend was run and no bridge was
  launched; pre-gate verification only, per `NEXT_AGENT_TASK.md`.
- The 20261218 handoff remains `Status: FAILED` — historically accurate for
  that cycle; this invocation does not rewrite it. The root cause and fix are
  recorded here instead.
- The model-provider auth error in corrective-288 is external; no repo change
  can resolve it.
- The three modified files are unstaged and await the controller checkpoint
  (AGENTS forbids manual commits).

## Next distinct step

At/after 2026-12-19T22:00:00Z: first check whether a bridge already ran the
cycle (`state sha`, `data/processed/paper_trading/provider_digest_20261219.json`,
`CORRECTIVE_HANDOFF_POSTGATE_20261219.md` `Status: OK`). If none, ensure
`/tmp/kilo-venv` exists, run `pre_gate_check.sh` (expect `GATE_REACHABLE=1`),
then at most one `scripts/post_gate_orchestrator.sh` (full, not `--read-only`)
and expect cmd4c PASS with the install lines and handoff `Status: OK`. Do not
re-run cmd4c in place; the fixed cmd4c regenerates to scratch and installs.