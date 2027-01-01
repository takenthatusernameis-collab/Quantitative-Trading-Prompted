# Pre-Gate Full Verification Record 2027-01-01T04:40Z

- now=1798778421 (2027-01-01T04:40:21Z) < gate 1798840800 (2027-01-01T22:00:00Z); T-62379s remaining.
- HEAD=fcf3220521488366cdb3823813e4a297200d191a (latest commit; includes 059a440 report regeneration and fcf3220 record).
- State sha256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 (baseline for gate 501→502); last_run_date=2026-12-31; run_history length=501; data/raw clean.
- Controller cutoff 2027-01-01T05:28:49Z (remaining budget 3211s at check); gate is T-62591s away, so GATE_REACHABLE=0. The 501→502 cycle is temporally unreachable this session; no mutating extend/bridge was attempted.
- This record supersedes the cheap-path-only record PREGATE_VERIFICATION_20270101T0434Z.md by running the full pre-gate verification suite fresh on the current HEAD, not just `pre_gate_check.sh`.

## Commands and observed results (all run in this session, sequential)

1. `GATE_EPOCH=1798840800 STATE_SHA256=f3c00933d802c5943473ba3692a89c3dda94056cd744c9e158ef80d525b12d90 bash scripts/pre_gate_check.sh`
   - EXIT=0
   - `PRE-GATE OK ... T-62591s remaining; state sha256 matches (...); data/raw clean. STOP — do not re-run the cycle.`
   - `GATE_REACHABLE=0: T-62591s > controller heartbeat (... cutoff 2027-01-01T05:28:49Z); remaining budget 3211s`

2. cmd5: 7-module pytest (test_paper_trading_extend, test_drift_persistence, test_verify_monday_extension_path, test_verify_forward_extension_path, test_real_extension_path, test_state_aggregate_audit, test_rolling_63d_gate_refresh)
   - `194 passed in 76.21s`, EXIT=0

3. cmd7a: `research/data_cost_inventory_001.py`
   - `OVERALL: PASS`; inventory 41 raw files, 216720 rows, 54767 missing prices, 0 duplicate timestamps; crypto manifest 8/8; cost model 1/2/3 bps, rf 0.0200; shortlist 30/35 incumbent etc.; DECISION NO-GO incumbent unchanged; EXIT=0

4. cmd7b: `research/data_cost_inventory_002.py`
   - All 16 checks PASS (anchor folds/Sharpe/trade rate, per-fold reproduction, 41/41 digests, data/config/committed artifacts unchanged, membership 7 incomplete/41 complete folds); `OVERALL: PASS`; EXIT=0

5. cmd7c: inventory pytest (test_data_cost_inventory_001, test_data_cost_inventory_002)
   - `44 passed in 93.21s`, EXIT=0

6. cmd8: ruff on RUFF4 (9 extension/audit scripts)
   - `All checks passed!`, EXIT=0

7. cmd8b: `research/drift_invariant_check.py`
   - `SUMMARY sessions=501 regime_transitions=11 high_turnover_sessions=11 threshold=0.5`; EXIT=0

8. cmd8c: `research/paper_record_raw_coverage_audit.py --extend-before 2026-12-30`
   - `SUMMARY sessions=501 covered=466 unverified=35 attested=35 coverage_end=2026-11-10 stored_sharpe=-1.55789424725185 covered_sharpe=-1.4394168982987599`
   - `OVERALL: PASS`; EXIT=0

9. cmd8d: `research/paper_trading_artifact_reconciliation_audit.py`
   - `SUMMARY sessions=501 attested=0 unattested=0 window=2025-01-02..2026-12-31`
   - `OVERALL: PASS`; EXIT=0

10. `research/verify_monday_extension_path.py`
    - `sessions_extended: 1`, `state_writes: 1`, `nav_after reproduces committed 2026-11-10 NAV: 132498.02732499802`
    - `canonical state hash unchanged: True`, `canonical data/raw unchanged: True`, `RESULT: PASS`; EXIT=0

11. Post-run integrity: `git status --porcelain` showed only the two pre-gate record files (0434Z untracked, 0440Z newly written); no tracked src/config/research/report or data/raw churn; `git status --porcelain -- data/ config/` empty.

## Conclusion

Focused pre-gate verification actually succeeded fresh and directly on HEAD fcf3220: full 7-module suite 194 passed, inventory suite 44 passed, all three audits PASS, drift consistent with the 501-session state, and the canonical state/data hashes intact. The separate 501→502 gate cycle at 2027-01-01T22:00:00Z remains temporally blocked (T-62379s vs 3211s remaining budget) and is NOT claimed complete; no mutating action was taken and no bridge artifact was created. Both pre-gate records are committed here as durable evidence. Next distinct investigation: run the post-gate cycle once the controller budget reaches epoch 1798840800, starting with a bridge-check for existing 2027-01-01 artifacts, then at most one `post_gate_orchestrator.sh` (no `--force`) followed by idempotency and the full suite.