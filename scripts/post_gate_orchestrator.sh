#!/usr/bin/env bash
# Post-gate orchestrator (Cycle 1242) -- closes the gate-waiter gap.
#
# The detached waiter (gate_wait_and_run.sh) runs cmds 1,3,2,3,4,5,6,8 but:
#   * does NOT run cmd7 (data-cost inventory 001/002 + its tests);
#   * writes NO durable handoff;
#   * logs only to /tmp, which is lost on runner teardown.
#
# This script is the durable, restart-safe, gate-guarded replacement. It:
#   * refuses to run before the gate release (22:00 UTC 2026-11-12);
#   * runs the full cycle 1-8 in order;
#   * writes a durable handoff into the repository (not /tmp);
#   * is idempotent: re-running after a completed cycle is a verified no-op.
#
# Usage: scripts/post_gate_orchestrator.sh [--force] [--read-only]
#                                        [--wait-until-gate [--max-wait-seconds N]]
#   --force     skips the clock-gate pre-check (testing only). The handoff then
#               records "Gate state: NOT released" so a forced pre-gate run can
#               never be mistaken for post-gate evidence.
#   --read-only runs the verification portion (cmds 1,3,5,6,7,8) and SKIPS the
#               mutating extend (cmds 2,4). Safe to run before the gate.
#   --wait-until-gate
#               instead of exiting 3 before the gate, block (60s heartbeat) until
#               GATE_EPOCH is reached, then run the cycle. The wait is bounded by
#               the time-to-gate (GATE_EPOCH - now), unless a known controller
#               cutoff is earlier: an explicit future CUTOFF_EPOCH or a fresh
#               controller heartbeat ($RUNNER_TEMP/kilo-progress-state-*.txt or
#               $CONTROLLER_PROGRESS_FILE, updated_utc + remaining_seconds, fresh
#               within HEARTBEAT_MAX_AGE_SECONDS) is authoritative. If that
#               known cutoff precedes the gate, the script refuses immediately
#               with exit 3 and no handoff, because waiting would only block
#               until the harness kills the session with no durable record. A
#               stale/missing cutoff leaves the time-to-gate wait unchanged.
#               Use this from the session whose run is active across the gate
#               (see NEXT_AGENT_TASK.md "Note"). A session whose cutoff falls
#               before the gate must NOT use this flag; it now exits 3
#               immediately instead of blocking to the cutoff.
#   --max-wait-seconds N
#               cap the --wait-until-gate wait at N seconds; if the gate is still
#               not released afterwards, exit 3 (default: the time-to-gate, i.e.
#               GATE_EPOCH - now). N must be a positive integer.
#
# Both GATE_EPOCH and HANDOFF are env-overridable so this script is reusable for
# later gates without editing it. GATE_EPOCH is REQUIRED (no default): a stale
# default (previously 2026-11-12T22:00:00Z) let a bare `--read-only` invocation
# target an old, already-released gate and write that gate's durable handoff
# before the current gate, pre-writing a bridge artifact. Fail closed instead.
# HANDOFF defaults to the date of GATE_EPOCH (not a hard-coded filename), so a
# partial override of GATE_EPOCH alone cannot overwrite a different gate's record.
# Example for the 2026-11-13 gate (22:00 UTC = epoch 1794607200):
#   GATE_EPOCH=1794607200 bash scripts/post_gate_orchestrator.sh --wait-until-gate
#   # writes CORRECTIVE_HANDOFF_POSTGATE_20261113.md; override HANDOFF only for
#   # a custom filename, which must name the same gate date as GATE_EPOCH.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT" || exit 2

PY_EXPLICIT="${PYTHON:-}"
RUFF_EXPLICIT="${RUFF:-}"
VENV_DIR="${KILO_VENV_DIR:-/tmp/kilo-venv}"
PROVISION_SCRIPT="${PROVISION_SCRIPT:-$REPO_ROOT/scripts/provision_kilo_venv.sh}"
PY="${PYTHON:-$VENV_DIR/bin/python}"
RUFF="${RUFF:-$VENV_DIR/bin/ruff}"
# GATE_EPOCH is required: there is deliberately no default. A bare invocation
# must not silently fall back to an old, already-released gate epoch.
if [[ -z "${GATE_EPOCH:-}" ]]; then
  echo "FATAL: GATE_EPOCH is required (no default); pass the target gate epoch, e.g. GATE_EPOCH=1798840800 (2027-01-01T22:00:00Z)" >&2
  exit 2
fi
WAIT_UNTIL_GATE=0
MAX_WAIT_SECONDS=""
# Validate the clock-gate variable itself before anything derives a date or
# filename from it. A typo'd/empty/non-numeric GATE_EPOCH (e.g.
# GATE_EPOCH=17948_66400 or a quoted blank) previously flowed into `date -d "@"`
# and the `(( now_epoch < GATE_EPOCH ))` arithmetic: GNU date prints a bogus
# human date and arithmetic silently evaluates a non-numeric string as 0, so the
# gate would appear permanently open. Fail closed as a usage error (mirrors the
# GATE_EPOCH guard in scripts/pre_gate_check.sh).
if ! [[ "$GATE_EPOCH" =~ ^[0-9]+$ ]]; then
  echo "FATAL: GATE_EPOCH must be a non-negative integer epoch, got '$GATE_EPOCH'" >&2
  exit 2
fi

# Human-readable gate timestamp derived from GATE_EPOCH so the generated handoff
# is correct for whichever gate is targeted (defaults to the 2026-11-12 gate).
GATE_HUMAN="$(date -u -d "@$GATE_EPOCH" +%FT%TZ)"
GATE_DATE="$(date -u -d "@$GATE_EPOCH" +%Y%m%d)"
# Default the durable handoff to the gate being run. Previously this was the
# hard-coded 2026-11-12 filename, so overriding only GATE_EPOCH (the natural
# partial invocation) silently overwrote the 2026-11-12 record with 2026-11-13
# content -- the same durable-evidence hazard class as an ignored flag.
HANDOFF="${HANDOFF:-CORRECTIVE_HANDOFF_POSTGATE_${GATE_DATE}.md}"
PYTEST_GATE="tests/test_paper_trading_extend.py tests/test_drift_persistence.py tests/test_verify_monday_extension_path.py tests/test_verify_forward_extension_path.py tests/test_real_extension_path.py tests/test_state_aggregate_audit.py tests/test_rolling_63d_gate_refresh.py"
PYTEST7="tests/test_data_cost_inventory_001.py tests/test_data_cost_inventory_002.py"
# cmd8 lints every script the cycle EXECUTES, including cmd4b's
# paper_trading_record_status_audit.py. That script runs in the real post-gate
# cycle (it regenerates the record-status artifacts after the extend) but was
# absent from this list, so a latent defect in it would fail the cycle with
# Status: FAILED and no lint evidence -- the exact gap cmd8 exists to close for
# the other four extension scripts. It now passes ruff (EXE001 cleared by making
# the file executable) and is pinned here so it cannot silently drop out again.
RUFF4="research/drift_persistence_report.py research/drift_invariant_check.py research/extend_paper_trading_state.py research/verify_monday_extension_path.py research/verify_gate_time_forward_bar.py research/paper_trading_record_status_audit.py research/paper_record_raw_coverage_audit.py research/paper_trading_artifact_reconciliation_audit.py research/regime_lag_record_counterfactual_001.py"

log() { echo "[$(date -u +%FT%TZ)] $*"; }
fail() { log "FATAL: $*"; exit 1; }

# Fail closed when an explicit HANDOFF names a different gate date than
# GATE_EPOCH. Writing one gate's cycle into another gate's durable record is the
# mis-invocation hazard this script exists to prevent; the date must match.
if [[ "$(basename "$HANDOFF")" =~ (20[0-9]{6}) ]]; then
  HANDOFF_DATE="${BASH_REMATCH[1]}"
  if [[ "$HANDOFF_DATE" != "$GATE_DATE" ]]; then
    log "FATAL: HANDOFF '$HANDOFF' names gate date $HANDOFF_DATE but GATE_EPOCH is $GATE_HUMAN ($GATE_DATE); refusing to write another gate's durable record"
    exit 2
  fi
fi

# --- Step-failure tracking (self-evidencing) ---------------------------------
# The orchestrator must not claim "cycle complete" (or exit 0) when any sub-check
# fails. Each verification step records its exit status here; the handoff and the
# process exit code reflect the aggregate result.
FAILED=0
# The durable handoff must record what ACTUALLY ran, not the nominal cycle: in
# read-only mode cmds 2/4 are skipped, and a handoff that still claims "2 extend"
# would misrepresent the cycle to whoever reads it after the gate.
CMDS_RUN=""
CMDS_SKIPPED=""
mark_run() { CMDS_RUN="${CMDS_RUN:+$CMDS_RUN, }$1"; }
mark_skipped() { CMDS_SKIPPED="${CMDS_SKIPPED:+$CMDS_SKIPPED, }$1"; }
record_rc() {
  local rc="$1" label="$2"
  if (( rc != 0 )); then
    log "STEP FAILED (rc=$rc): $label"
    FAILED=1
  fi
}

# A step failure that is not a nonzero exit code (e.g. the extend exited 0 but
# did not append a session) must still mark the cycle failed and leave a durable
# reason in the handoff. Without this, rc=0 + "sessions extended: 0" would read
# as a successful cycle while run_history stayed on the prior session.
CYCLE_NOTES=""
record_failure() {
  local label="$1" reason="$2"
  log "STEP FAILED (rc=1): $label — $reason"
  FAILED=1
  CYCLE_NOTES="${CYCLE_NOTES}- ${label}: ${reason}
"
}

# --- 0. Clock gate -----------------------------------------------------------
READ_ONLY=0
FORCE=0
while (( $# > 0 )); do
  case "$1" in
    --read-only) READ_ONLY=1; shift ;;
    --force) FORCE=1; shift ;;
    --wait-until-gate) WAIT_UNTIL_GATE=1; shift ;;
    --max-wait-seconds)
      shift
      if (( $# == 0 )); then log "FATAL: --max-wait-seconds requires a value"; exit 2; fi
      case "$1" in
        ''|*[!0-9]*) log "FATAL: --max-wait-seconds requires a positive integer, got '$1'"; exit 2 ;;
      esac
      # 0 is not a usable wait budget: it silently degrades to "do not wait" and
      # exits 3 exactly like the no-wait path, which is indistinguishable from a
      # mis-invocation in the durable record. Require strictly positive.
      if (( $1 == 0 )); then log "FATAL: --max-wait-seconds requires a positive integer, got '$1'"; exit 2; fi
      MAX_WAIT_SECONDS="$1"; shift ;;
    -h|--help)
      log "usage: post_gate_orchestrator.sh [--read-only] [--force] [--wait-until-gate] [--max-wait-seconds N]"
      exit 0 ;;
    *)
      # A silently-ignored flag is a durable-evidence hazard for the gate-active
      # run: e.g. a typo'd --wait-until-gate would exit 3 before the gate and the
      # operator would see only "gate NOT released", never "unknown flag". Fail
      # closed with a usage error so mis-invocation is visible.
      log "FATAL: unknown argument '$1' (see --help)"; exit 2 ;;
  esac
done
now_epoch="$(date +%s)"
# --- Preflight: the interpreters must exist before any step runs ---------------
# ``/tmp/kilo-venv`` is ephemeral (recreated per job; see NEXT_AGENT_TASK.md
# "Runtime note"). If the run that is active at/after the gate is a fresh
# container without it, PYTHON/RUFF point at missing paths and EVERY step fails
# with an opaque ``No such file or directory`` (rc=127) -- and in the real
# (non-read-only) cycle that is the mutating extend (cmd2), which would abort
# mid-cycle after the script already logged "starting post-gate cycle". Detect
# the missing prerequisites up front and fail closed with an actionable message,
# before the clock wait or any step, so the operator re-creates the venv instead
# of reading a mid-cycle failure. Uses the same PY/RUFF the cycle invokes, so a
# pass here guarantees every later step can execute its interpreter.
# The default environment is ephemeral and the controller does not create it.
# In a fresh container the interpreters can be absent at gate time, which would
# abort the cycle before its first step with an opaque missing-interpreter error.
# When the caller has not supplied interpreters and the default environment is
# missing or incomplete, provision it idempotently from the pinned cycle
# requirements; provisioning failure still fails closed. Explicit PYTHON/RUFF
# overrides are never auto-provisioned (tests and custom environments).
_venv_ready() {
  for _prog in "$PY" "$RUFF"; do
    command -v "$_prog" >/dev/null 2>&1 || return 1
  done
  return 0
}
# Preflight must verify more than executable presence: a half-provisioned venv
# (bin/python and bin/ruff exist, but a required module such as pytest is
# missing) would otherwise pass this check, run the mutating extend (cmd2), and
# only fail later at cmd5/cmd7 -- advancing the paper-trading state without a
# verified cycle. Use the provisioner's own completeness check (it validates
# the full import set plus ruff) so the preflight and the provisioner cannot
# disagree. Explicit PYTHON/RUFF overrides are test/ops seams and are not
# auto-provisioned or import-checked, preserving their existing behavior.
if [[ -z "$PY_EXPLICIT" && -z "$RUFF_EXPLICIT" ]]; then
  if ! _venv_ready || ! "$PROVISION_SCRIPT" --check --venv "$VENV_DIR" >/dev/null 2>&1; then
    log "interpreter environment at $VENV_DIR is missing or incomplete; attempting automatic provisioning"
    if ! bash "$PROVISION_SCRIPT" --venv "$VENV_DIR"; then
      log "FATAL: automatic provisioning of $VENV_DIR failed; the gate cycle cannot run."
      log "       Provision it manually, then re-run:"
      log "       bash scripts/provision_kilo_venv.sh --venv $VENV_DIR"
      exit 2
    fi
    if ! "$PROVISION_SCRIPT" --check --venv "$VENV_DIR" >/dev/null 2>&1; then
      log "FATAL: automatic provisioning of $VENV_DIR did not produce a complete environment (missing required modules or ruff)"
      exit 2
    fi
  fi
fi
for _prog in "$PY" "$RUFF"; do
  if ! command -v "$_prog" >/dev/null 2>&1; then
    log "FATAL: required interpreter '$_prog' is missing or not executable; the gate cycle cannot run."
    log "       /tmp/kilo-venv is ephemeral -- recreate it, then re-run:"
    log "       bash scripts/provision_kilo_venv.sh --venv /tmp/kilo-venv"
    exit 2
  fi
done
# --- Base-state pin (documented contract, previously ignored) ----------------
# NEXT_AGENT_TASK.md Step 1 passes STATE_SHA256=<current state sha> so a cycle
# cannot run against a stale or unexpectedly advanced base. The script never
# read that variable, so a stale sha was silently accepted (a forced read-only
# run with a bogus sha exited 0 and wrote a handoff). When the caller provides
# it, fail closed on mismatch/missing state before the clock gate or any step.
# When it is omitted the check is skipped for backward compatibility, but the
# runbook's documented invocation always provides it.
STATE_FILE_PATH="data/processed/paper_trading_state.yaml"
if [[ -n "${STATE_SHA256:-}" ]]; then
  if [[ ! -f "$STATE_FILE_PATH" ]]; then
    log "FATAL: STATE_SHA256 provided but state file not found: $STATE_FILE_PATH"
    exit 2
  fi
  actual_state_sha="$(sha256sum "$STATE_FILE_PATH" | awk '{print $1}')"
  if [[ "$actual_state_sha" != "$STATE_SHA256" ]]; then
    log "FATAL: STATE_SHA256 ($STATE_SHA256) does not match current state sha ($actual_state_sha); refusing to run against a stale or unexpected base"
    exit 3
  fi
  log "state base sha verified: $actual_state_sha"
fi

# --- Single-runner lock (duplicate-waiter race) --------------------------------
# The gate is a one-shot resource and the mutating extend (cmd2) is the first
# write. If more than one orchestrator is waiting for the same gate (retried or
# restarted bridges), all of them can wake at the same instant, all read the
# pre-extension state, and all pass the same-date guard before cmd2 appends a
# duplicate 2026-12-30 session. Take an exclusive, non-blocking lock keyed by
# GATE_EPOCH before the clock gate and hold it for the whole run (the fd closes
# on exit, so a dead runner releases it). A second runner for the same gate
# exits 4 immediately instead of queueing behind or racing the first.
LOCK_FILE="${POST_GATE_LOCK_FILE:-.kilo-runtime/post_gate_orchestrator.${GATE_EPOCH}.lock}"
mkdir -p "$(dirname "$LOCK_FILE")" || { log "FATAL: cannot create lock directory for $LOCK_FILE"; exit 2; }
exec 9>>"$LOCK_FILE" || { log "FATAL: cannot open lock file $LOCK_FILE"; exit 2; }
if ! flock -n 9; then
  log "FATAL: another post-gate orchestrator already holds $LOCK_FILE for gate $GATE_HUMAN; refusing to run concurrently (duplicate-waiter guard)"
  exit 4
fi
log "single-runner lock acquired: $LOCK_FILE"

# --- Controller run cutoff (caps --wait-until-gate) ----------------------------
# Mirrors scripts/pre_gate_check.sh: an explicit future CUTOFF_EPOCH takes
# precedence, then a fresh controller heartbeat (CONTROLLER_PROGRESS_FILE, else
# the newest $RUNNER_TEMP/kilo-progress-state-*.txt) whose updated_utc +
# remaining_seconds is within HEARTBEAT_MAX_AGE_SECONDS and still in the future.
# Stale/missing heartbeats return 1 so the caller keeps the documented
# time-to-gate wait instead of inventing a budget from a previous session.
HEARTBEAT_MAX_AGE_SECONDS="${HEARTBEAT_MAX_AGE_SECONDS:-900}"
derive_run_cutoff() {
  local f="${CONTROLLER_PROGRESS_FILE:-}"
  local updated remaining updated_epoch age cutoff
  if [[ -z "$f" ]]; then
    [[ -n "${RUNNER_TEMP:-}" ]] || return 1
    if [[ -n "${GITHUB_RUN_ID:-}" && -n "${GITHUB_RUN_ATTEMPT:-}" ]]; then
      f="$RUNNER_TEMP/kilo-progress-state-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}.txt"
      [[ -f "$f" ]] || f=""
    fi
  fi
  if [[ -z "$f" || ! -f "$f" ]]; then
    [[ -n "${RUNNER_TEMP:-}" ]] || return 1
    f="$(ls -1t "$RUNNER_TEMP"/kilo-progress-state-*.txt 2>/dev/null | head -n 1 || true)"
  fi
  [[ -n "$f" && -f "$f" ]] || return 1
  updated="$(sed -n 's/^updated_utc=//p' "$f" | head -n 1)"
  remaining="$(sed -n 's/^remaining_seconds=//p' "$f" | head -n 1)"
  [[ -n "$updated" && "$remaining" =~ ^[0-9]+$ ]] || return 1
  (( remaining > 0 )) || return 1
  updated_epoch="$(date -u -d "$updated" +%s 2>/dev/null || true)"
  [[ "$updated_epoch" =~ ^[0-9]+$ ]] || return 1
  age=$(( now_epoch - updated_epoch ))
  (( age >= 0 && age <= HEARTBEAT_MAX_AGE_SECONDS )) || return 1
  cutoff=$(( updated_epoch + remaining ))
  (( cutoff > now_epoch )) || return 1
  printf '%s\n' "$cutoff"
}

if (( ! FORCE )); then
  if (( now_epoch < GATE_EPOCH )); then
    if (( WAIT_UNTIL_GATE )); then
      wait_seconds=$(( GATE_EPOCH - now_epoch ))
      if [ -n "$MAX_WAIT_SECONDS" ] && (( wait_seconds > MAX_WAIT_SECONDS )); then
        wait_seconds="$MAX_WAIT_SECONDS"
      fi
      # If a controller cutoff is known and precedes the gate, waiting is futile:
      # this session cannot run the post-gate cycle before it is killed, and the
      # old behavior blocked for the full time-to-gate and died with no handoff.
      # Refuse before sleeping. A cutoff after the gate cannot bind, since the
      # wait ends at the gate before it.
      run_cutoff=""
      if [[ -n "${CUTOFF_EPOCH:-}" && "$CUTOFF_EPOCH" =~ ^[0-9]+$ ]] && (( CUTOFF_EPOCH > now_epoch )); then
        run_cutoff="$CUTOFF_EPOCH"
      elif run_cutoff="$(derive_run_cutoff)"; then
        :
      fi
      if [[ -n "$run_cutoff" && "$run_cutoff" -lt "$GATE_EPOCH" ]]; then
        log "FATAL: known run cutoff $(date -u -d "@$run_cutoff" +%FT%TZ) precedes the gate $(date -u -d "@$GATE_EPOCH" +%FT%TZ); refusing to wait for a cycle that cannot complete before this session ends"
        exit 3
      fi
      log "clock gate NOT released (now=$now_epoch target=$GATE_EPOCH); waiting up to ${wait_seconds}s for release"
      wait_deadline=$(( now_epoch + wait_seconds ))
      while :; do
        now_epoch="$(date +%s)"
        (( now_epoch >= GATE_EPOCH )) && break
        (( now_epoch >= wait_deadline )) && break
        sleep_for=$(( wait_deadline - now_epoch ))
        (( sleep_for > 60 )) && sleep_for=60
        (( sleep_for < 1 )) && sleep_for=1
        sleep "$sleep_for"
        log "still waiting for gate: $(date -u +%FT%TZ) target $(date -u -d "@$GATE_EPOCH" +%FT%TZ)"
      done
      now_epoch="$(date +%s)"
      if (( now_epoch < GATE_EPOCH )); then
        log "wait budget exhausted before gate release (now=$now_epoch target=$GATE_EPOCH); refusing to run"
        exit 3
      fi
      log "clock gate released after wait"
    else
      log "clock gate NOT released (now=$now_epoch target=$GATE_EPOCH); refusing to run"
      log "re-run at/after $(date -u -d "@$GATE_EPOCH" +%FT%TZ) UTC"
      exit 3
    fi
  fi
fi
# The durable record must be unambiguous about WHICH side of the gate produced
# it. A `--force --read-only` run before the gate writes the same handoff file
# as the post-gate cycle, so "Status: OK" alone reads like post-gate evidence to
# the next session. Record the gate state explicitly instead.
now_epoch="$(date +%s)"
if (( now_epoch < GATE_EPOCH )); then
  PRE_GATE=1
  GATE_STATE="NOT released — pre-gate verification run only (T-$(( GATE_EPOCH - now_epoch ))s remaining; mutating extend withheld)"
else
  PRE_GATE=0
  GATE_STATE="released (gate epoch reached)"
fi
# The mutating extend (cmd2) and its idempotency re-run (cmd4) must NEVER run
# before the gate is released, whatever the flags. --force overrides only the
# exit-3 refusal so a pre-gate verification cycle can run; it does NOT
# re-enable the mutating extend, which would advance the paper-trading state
# before the target session is complete (NEXT_AGENT_TASK.md scope boundary:
# "Do not run a mutating extend before the target session gate").
#
# A --force FULL run before the gate previously ran the extend (cmd2 + cmd4)
# and then wrote a handoff claiming "full cycle (extend included)" /
# "Cmds skipped: none" while its OWN "Gate state" line said "NOT released ...
# mutating extend withheld" -- a self-contradictory durable record that is
# worse than either honest label, and exactly the class of false-evidence
# hazard this orchestrator exists to prevent (cf. Cycle 1258/1259/1260, where
# a handoff that reads "OK" but does not match what ran was the recurring
# defect). The extend is now gated on the clock, not on --read-only.
EXTEND_DISABLED=0
if (( READ_ONLY || PRE_GATE )); then
  EXTEND_DISABLED=1
fi
# The Mode line must describe what ACTUALLY ran. A pre-gate full run is NOT a
# "full cycle (extend included)"; claiming so would misrepresent the cycle to
# whoever reads the handoff after the gate (the acceptance criteria's expected
# "Mode: full cycle (extend included)" is produced only by the real post-gate
# run, i.e. the else branch here).
# Gate state takes precedence for the Mode label: a pre-gate run (whether
# --read-only or not) is "pre-gate verification"; a post-gate --read-only run
# is "read-only verification"; a post-gate full run is "full cycle (extend included)".
if (( PRE_GATE )); then
  MODE="pre-gate verification (extend withheld — gate not released)"
elif (( READ_ONLY )); then
  MODE="read-only verification"
else
  MODE="full cycle (extend included)"
fi
log "gate state: $GATE_STATE"
log "starting post-gate cycle (read_only=$READ_ONLY, extend_disabled=$EXTEND_DISABLED)"

# --- 1. Date -----------------------------------------------------------------
log "cmd1: date"
mark_run "1 date"
date -u
TZ=America/New_York date
record_rc $? "cmd1 date"

# --- 1b. Pre-extend session anchor (for the cmd8c digest guard) --------------
# research/paper_record_raw_coverage_audit.py documents (``--extend-before``)
# that a session appended by this cycle MUST carry a valid
# ``provider_digest_YYYYMMDD.json``, and fails closed (exit 1) when it does not.
# That contract was dead in the real cycle: cmd8c was invoked with no argument,
# so ``require_digest_for`` stayed None and a silently failed digest write would
# still read "Status: OK". Capture the pre-extension ``last_run_date`` here,
# before cmd2 mutates the state, and hand it to cmd8c.
#
# A plain text read (not an interpreter call) keeps this pre-step out of the
# python step sequence, so the cycle's ordering contract (extend is still the
# first python action) and its exit-code accounting are unchanged.
# STATE_FILE_PATH is pinned before the clock gate and base-sha check above.
EXTEND_BEFORE=""
if [[ -f "$STATE_FILE_PATH" ]]; then
  EXTEND_BEFORE="$(sed -n "s/^last_run_date:[[:space:]]*['\"]\{0,1\}\(20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]\)['\"]\{0,1\}[[:space:]]*\$/\1/p" "$STATE_FILE_PATH" | head -1)"
fi
# Only a real YYYY-MM-DD session date is passed on (mirrors the State-line
# last_run anchoring); a missing state or a malformed value must not turn into a
# bogus argument that fails the audit.
if [[ "$EXTEND_BEFORE" =~ ^20[0-9]{2}-[0-9]{2}-[0-9]{2}$ ]]; then
  log "pre-extend last_run anchor: $EXTEND_BEFORE (cmd8c digest requirement active)"
else
  EXTEND_BEFORE=""
  log "pre-extend last_run anchor unavailable; cmd8c digest requirement not armed"
fi

# --- 1c. Same-gate double-extension guard (pinned-base mode) -----------------
# The runbook allows exactly one cycle per gate and forbids a second cycle at
# the same gate. When the caller pins the base with STATE_SHA256 (the documented
# Step 1 invocation), a state that already includes the gate date -- a previous
# partial run appended it without finishing, or a stale GATE_EPOCH re-run -- must
# not be extended further: that would append the NEXT session and silently
# advance the paper-trading state past the intended gate. Fail closed. Read-only
# and pre-gate modes never extend, and an unpinned run keeps the prior
# behavior; the runbook always pins the base, so the protected path is the
# documented one.
if [[ -n "${STATE_SHA256:-}" ]] && (( ! EXTEND_DISABLED )) && [[ -n "$EXTEND_BEFORE" ]]; then
  GATE_DATE_ISO="$(date -u -d "@$GATE_EPOCH" +%F)"
  if [[ "$EXTEND_BEFORE" == "$GATE_DATE_ISO" || "$EXTEND_BEFORE" > "$GATE_DATE_ISO" ]]; then
    log "FATAL: pinned state last_run_date $EXTEND_BEFORE is not before gate date $GATE_DATE_ISO; refusing to extend past the gate (possible duplicate/partial cycle at this gate). Inspect the state and handoff before re-running."
    exit 3
  fi
fi

# --- 2. Extend (only if a completed candidate bar exists) --------------------
HOLIDAY_HOLD=0
if (( EXTEND_DISABLED )); then
  log "cmd2: SKIP extend (gate not released: $MODE)"
  mark_skipped "2 extend (gate not released)"
else
  log "cmd2: extend_paper_trading_state"
  mark_run "2 extend"
  # The extend exits 0 both when it appends a session and when it has no
  # finalized provider bar ("no new completed session", "sessions extended: 0",
  # zero writes). Trusting rc alone would write an OK handoff with the state
  # still on the prior session, violating the cycle's run_history/date
  # acceptance criteria. Detect the no-op explicitly and fail closed.
  state_pre_cmd2="$(sha256sum "$STATE_FILE_PATH" 2>/dev/null | awk '{print $1}')"
  "$PY" research/extend_paper_trading_state.py > /tmp/cmd2.out 2>&1
  cmd2_rc=$?
  tail -25 /tmp/cmd2.out
  cmd2_no_op_reason="$(sed -n 's/^no_op_reason:[[:space:]]*//p' /tmp/cmd2.out | head -n 1)"
  record_rc "$cmd2_rc" "cmd2 extend"
  if (( cmd2_rc == 0 )); then
    state_post_cmd2="$(sha256sum "$STATE_FILE_PATH" 2>/dev/null | awk '{print $1}')"
    if grep -qx 'sessions extended: 0' /tmp/cmd2.out; then
      cmd2_appended=0
    elif grep -qx 'sessions extended: 1' /tmp/cmd2.out; then
      cmd2_appended=1
    elif [[ -n "$state_pre_cmd2" && "$state_pre_cmd2" != "$state_post_cmd2" ]]; then
      # Ambiguous output (format drift): a state write is positive evidence of
      # an append; an unchanged sha is not.
      cmd2_appended=1
    else
      cmd2_appended=0
    fi
    if (( cmd2_appended == 0 )); then
      if [[ "$cmd2_no_op_reason" == "holiday_hold" ]]; then
        # Legitimate hold: the gate date is a non-trading day (weekend/NYSE
        # holiday) and the state is already at the latest completed session.
        # The 2026-11-26 Thanksgiving cycle completed this way; failing closed
        # would block every holiday gate. Still require the state sha to be
        # unchanged so a concurrent/partial write is not mistaken for a hold.
        if [[ -n "$state_pre_cmd2" && "$state_pre_cmd2" == "$state_post_cmd2" ]]; then
          HOLIDAY_HOLD=1
          log "cmd2: holiday hold — no new session (non-trading day); state unchanged (${state_pre_cmd2}); recording a legitimate no-op, not a failure"
        else
          record_failure "cmd2 extend reported holiday_hold but rewrote the state" "extend returned 0 with no_op_reason=holiday_hold but the state sha changed (${state_pre_cmd2:-absent} -> ${state_post_cmd2:-absent}); refusing to record a hold over a concurrent/partial write"
        fi
      else
        # Fail closed on any other no-op: the extend exits 0 both when it
        # appends a session and when it has no finalized provider bar ("no new
        # completed session", "sessions extended: 0", zero writes). A cycle that
        # trusted rc alone would write an OK handoff with the state still on the
        # prior session, violating the run_history/date acceptance criteria.
        # fetch_error / no_candidate_bar / no_complete_candidate are genuine
        # incomplete cycles (provider gap, in-progress, outage) and must fail
        # closed; only an explicit holiday_hold is a legitimate no-op.
        record_failure "cmd2 extend did not append a session" "extend returned 0 but reported 0 sessions appended and the state sha was unchanged (${state_pre_cmd2:-absent}); no_op_reason='${cmd2_no_op_reason:-unknown}'. Treating the cycle as incomplete, not OK."
      fi
    fi
  fi
fi

if (( HOLIDAY_HOLD )); then
  MODE="full cycle (holiday hold; no new session; state at last completed session)"
fi

# --- 3. Drift report ---------------------------------------------------------
log "cmd3: drift_persistence_report"
mark_run "3 drift"
# Capture the pre-pipe exit code: piping through `tail` would mask a failing
# step if pipefail were ever disabled, and the handoff must not read OK.
"$PY" research/drift_persistence_report.py > /tmp/cmd3.out 2>&1
cmd3_rc=$?
tail -8 /tmp/cmd3.out
record_rc "$cmd3_rc" "cmd3 drift"

# --- 4. Idempotency re-run ---------------------------------------------------
# NEXT_AGENT_TASK.md's acceptance criteria require the idempotency re-run to show
# "sessions extended: 0" and "no second state write". Previously only cmd4's exit
# code was recorded: a re-run that appended a duplicate session (or otherwise
# rewrote the state) while still exiting 0 would have produced "Status: OK", i.e.
# a durable record claiming idempotency that was never checked. Hash the state
# before and after the re-run and record a step failure if it changed.
if (( EXTEND_DISABLED )); then
  log "cmd4: SKIP idempotency re-extend (gate not released: $MODE)"
  mark_skipped "4 idempotent re-extend (gate not released)"
else
  log "cmd4: extend idempotency check"
  mark_run "4 idempotent re-extend"
  state_pre_cmd4="$(sha256sum "$STATE_FILE_PATH" 2>/dev/null | awk '{print $1}')"
  # Capture the pre-pipe exit code: piping through `tail` would mask a failing
  # step if pipefail were ever disabled, and the handoff must not read OK.
  "$PY" research/extend_paper_trading_state.py > /tmp/cmd4.out 2>&1
  cmd4_rc=$?
  tail -8 /tmp/cmd4.out
  state_post_cmd4="$(sha256sum "$STATE_FILE_PATH" 2>/dev/null | awk '{print $1}')"
  record_rc "$cmd4_rc" "cmd4 idempotency re-extend"
  if (( cmd4_rc == 0 )); then
    if [[ -n "$state_pre_cmd4" && "$state_pre_cmd4" == "$state_post_cmd4" ]]; then
      log "cmd4 idempotency verified: state sha unchanged ($state_pre_cmd4)"
    elif [[ -n "$state_pre_cmd4" ]]; then
      log "STEP FAILED (rc=1): cmd4 idempotent re-extend rewrote the state ($state_pre_cmd4 -> ${state_post_cmd4:-absent})"
      FAILED=1
    else
      log "cmd4 idempotency not verifiable: state file '$STATE_FILE_PATH' absent before the re-run"
    fi
  fi
fi

# --- 4b. Regenerate record-status artifacts (post-extend only) ---------------
# research/{reports,experiments}/paper_trading_record_status_001.md are derived
# snapshots (session count + last_run_date) of the paper-trading state. They were
# NOT regenerated by any step, so after cmd2 appends a session they go stale
# (e.g. 470/2026-11-16 while the state is 471/2026-11-17) and
# tests/test_paper_trading_record_status_audit.py -- which asserts the artifacts
# equal the state-derived output -- fails. That is the exact drift class that
# produced the 469/2026-11-13 staleness. Regenerate them here, after the extend
# has written the new state, so the durable human-readable record tracks it.
# Gated on EXTEND_DISABLED so --read-only and pre-gate runs stay side-effect free
# (their contract: they must never write a file).
if (( EXTEND_DISABLED )); then
  log "cmd4b: SKIP record-status regen (gate not released: $MODE)"
  mark_skipped "4b record-status regen (gate not released)"
else
  log "cmd4b: regenerate record-status artifacts"
  mark_run "4b record-status regen"
  "$PY" research/paper_trading_record_status_audit.py > /tmp/cmd4b.out 2>&1
  cmd4b_rc=$?
  tail -3 /tmp/cmd4b.out
  record_rc $cmd4b_rc "cmd4b record-status regen"
fi

# --- 4c. Regenerate derived tsmomentum reports (post-extend only) ------------
# research/{reports,experiments}/tsmomentum_{rolling63_weakness_diagnosis,
# same_session_vol_correction,vol_estimate_consolidation}_001.md are derived
# snapshots of the paper-trading state (session count, Sharpe, percentile,
# window, excluded-tail values). Like the record-status artifacts, NO cycle step
# regenerated them, so after cmd2 appends a session they go stale (e.g. 476
# sessions / last 2026-11-24 while the state is 477 / 2026-11-25) and their guard
# tests (test_committed_records_are_exactly_what_the_tool_renders in
# tests/test_tsmomentum_*.py) fail. The 476->477 extension left exactly this
# staleness; it was repaired manually but nothing prevented recurrence on the
# next extend. Regenerate them here, after the extend writes the new state, so
# the committed reports track it. The three tools are read-only w.r.t. state and
# data/config: each writes ONLY its own report/experiment files (and is
# byte-identical on re-run). Gated on EXTEND_DISABLED so --read-only and pre-gate
# runs stay side-effect free (their contract: they must never write a file). They
# are intentionally NOT added to RUFF4 (cmd8's extension-script lint list): they
# carry pre-existing style findings, the same exclusion the data-cost inventory
# scripts (cmd7a/7b) have.
if (( EXTEND_DISABLED )); then
  log "cmd4c: SKIP tsmomentum report regen (gate not released: $MODE)"
  mark_skipped "4c tsmomentum report regen (gate not released)"
else
  log "cmd4c: regenerate derived tsmomentum reports"
  mark_run "4c tsmomentum report regen"
  cmd4c_rc=0
  _tsm_installed=()
  for _tsm in tsmomentum_rolling63_weakness_diagnosis tsmomentum_same_session_vol_correction tsmomentum_vol_estimate_consolidation; do
    # Write each tool to /tmp and validate there first. Each tool's committed
    # report/experiment is itself inside the read-only guard's hash set, so
    # writing in place made the tool flag its own output (and the previous
    # tool's) as a "committed artifact modified" and exit 1 -- the 2026-12-18
    # cycle failed cmd4c this way and the controller then committed the FAIL
    # report, making the failure recurrent. Regenerating to scratch keeps the
    # guard meaningful (data/config and every other committed artifact must be
    # unchanged) and installs the refreshed report only after all three pass.
    _rep="${TSMOM_SCRATCH_DIR:-/tmp}/cmd4c_${_tsm}.md"
    _exp="${TSMOM_SCRATCH_DIR:-/tmp}/cmd4c_${_tsm}_experiment.md"
    "$PY" "research/${_tsm}.py" --report-out "$_rep" --experiment-out "$_exp" > "/tmp/cmd4c_${_tsm}.out" 2>&1
    _rc=$?
    tail -2 "/tmp/cmd4c_${_tsm}.out"
    if (( _rc != 0 )); then
      cmd4c_rc=$_rc
      log "STEP FAILED (rc=$_rc): cmd4c ${_tsm}"
    else
      _tsm_installed+=("${_tsm}|${_rep}|${_exp}")
    fi
  done
  if (( cmd4c_rc == 0 )); then
    for _entry in "${_tsm_installed[@]}"; do
      _name="${_entry%%|*}"
      _rest="${_entry#*|}"
      _rep="${_rest%%|*}"
      _exp="${_rest#*|}"
      _committed_rep="${TSMOM_ROOT:-.}/research/reports/${_name}_001.md"
      _committed_exp="${TSMOM_ROOT:-.}/research/experiments/${_name}_001.md"
      if [[ -f "$_rep" && -f "$_exp" ]]; then
        mkdir -p "$(dirname "$_committed_rep")" "$(dirname "$_committed_exp")"
        cp "$_rep" "$_committed_rep"
        cp "$_exp" "$_committed_exp"
        log "cmd4c: installed regenerated ${_committed_rep} and ${_committed_exp}"
      else
        log "STEP FAILED: cmd4c ${_tsm} produced no scratch outputs despite rc=0"
        cmd4c_rc=1
      fi
    done
  fi
  record_rc $cmd4c_rc "cmd4c tsmomentum report regen"
fi

# --- 4d. Regenerate the regime-lag counterfactual report (post-extend only) ---
# research/reports/regime_lag_record_counterfactual_001.md embeds the paper
# state's session counts, zero-exposure/missing counts, and a data/ digest, but
# neither cmd4b (record-status) nor cmd4c (tsmomentum) regenerates it, so after
# cmd2 appends a session it goes stale (496/2026-12-23 while the state becomes
# 497/2026-12-24) and tests/test_regime_lag_record_counterfactual_001.py's
# committed-report guard fails. Same recurrence class as 4b/4c: regenerate to a
# scratch path, let the tool validate data/config read-only and write the report,
# then install it only after a successful run. Gated on EXTEND_DISABLED so
# --read-only and pre-gate runs stay side-effect free. The tool is lint-clean and
# therefore belongs in RUFF4/cmd8 (unlike the tsmomentum generators, which carry
# pre-existing style findings and are intentionally excluded).
if (( EXTEND_DISABLED )); then
  log "cmd4d: SKIP regime-lag report regen (gate not released: $MODE)"
  mark_skipped "4d regime-lag report regen (gate not released)"
else
  log "cmd4d: regenerate regime-lag report"
  mark_run "4d regime-lag report regen"
  _regime_rep="${REGIME_LAG_SCRATCH_DIR:-${TMPDIR:-/tmp}/cmd4d}/cmd4d_regime_lag_record_counterfactual_001.md"
  "$PY" research/regime_lag_record_counterfactual_001.py --report-out "$_regime_rep" > /tmp/cmd4d.out 2>&1
  cmd4d_rc=$?
  tail -3 /tmp/cmd4d.out
  if (( cmd4d_rc != 0 )); then
    log "STEP FAILED (rc=$cmd4d_rc): cmd4d regime-lag report regen"
    FAILED=1
  elif [[ -f "$_regime_rep" ]]; then
    _regime_committed="${REGIME_LAG_ROOT:-.}/research/reports/regime_lag_record_counterfactual_001.md"
    mkdir -p "$(dirname "$_regime_committed")"
    cp "$_regime_rep" "$_regime_committed"
    log "cmd4d: installed regenerated $_regime_committed"
  else
    log "STEP FAILED: cmd4d produced no scratch report despite rc=0"
    cmd4d_rc=1
    FAILED=1
  fi
  record_rc $cmd4d_rc "cmd4d regime-lag report regen"
fi

# --- 5. 7-module pytest ------------------------------------------------------
log "cmd5: 7-module pytest"
mark_run "5 7-module pytest"
"$PY" -m pytest $PYTEST_GATE -q > /tmp/cmd5.out 2>&1
cmd5_rc=$?
tail -6 /tmp/cmd5.out
record_rc $cmd5_rc "cmd5 7-module pytest"

# --- 6. Git status -----------------------------------------------------------
log "cmd6: git status"
mark_run "6 git status"
git status --porcelain
record_rc $? "cmd6 git status"

# --- 7. Data-cost inventory (the waiter gap) ---------------------------------
# cmd7a/cmd7b/cmd7c capture the pre-pipe exit code rather than the pipeline's:
# piping through `tail` would mask a failing script (e.g. the
# data_cost_inventory_002 NO-GO gate) if pipefail were ever disabled, and a
# silent PASS here would write an OK handoff for a cycle whose inventory step
# failed. That is the recurring false-evidence defect class this orchestrator
# exists to prevent (cf. the Cycle-1258/1259/1260 fingerprint guards).
mark_run "7 data-cost inventory + tests"
log "cmd7a: data_cost_inventory_001"
"$PY" research/data_cost_inventory_001.py > /tmp/cmd7a.out 2>&1
cmd7a_rc=$?
tail -5 /tmp/cmd7a.out
record_rc $cmd7a_rc "cmd7a inventory 001"
log "cmd7b: data_cost_inventory_002"
"$PY" research/data_cost_inventory_002.py > /tmp/cmd7b.out 2>&1
cmd7b_rc=$?
tail -5 /tmp/cmd7b.out
record_rc $cmd7b_rc "cmd7b inventory 002"
log "cmd7c: inventory pytest"
"$PY" -m pytest $PYTEST7 -q > /tmp/cmd7c.out 2>&1
cmd7c_rc=$?
tail -6 /tmp/cmd7c.out
record_rc $cmd7c_rc "cmd7c inventory pytest"

# --- 8. Ruff -----------------------------------------------------------------
log "cmd8: ruff"
mark_run "8 ruff"
"$RUFF" check $RUFF4 > /tmp/cmd8.out 2>&1
cmd8_rc=$?
tail -4 /tmp/cmd8.out
record_rc $cmd8_rc "cmd8 ruff"

# --- 8b. Drift invariant check (read-only) -----------------------------------
# research/drift_invariant_check.py encodes the three falsification conditions
# from research/reports/drift_decision_20261118.md §7. Read-only: never writes
# state or artifacts. Runs in every mode (pre-gate, read-only, post-gate).
log "cmd8b: drift_invariant_check"
mark_run "8b drift invariant"
"$PY" research/drift_invariant_check.py > /tmp/cmd8b.out 2>&1
cmd8b_rc=$?
tail -6 /tmp/cmd8b.out
record_rc $cmd8b_rc "cmd8b drift invariant check"

# --- 8c. Paper-record vs committed raw-cache coverage audit (read-only) --------
# research/paper_record_raw_coverage_audit.py quantifies the reproducibility gap
# between the committed paper-trading record and the committed raw cache (the
# extension path never writes data/raw, so the six most recent sessions rest on
# the state file alone). It is the provenance check the research contract ranks
# first, and it was the ONLY cycle step that existed as a script with no
# orchestrator wiring: its exit code was never recorded, so a coverage/regression
# defect (malformed provider digest, non-reproducing stored Sharpe) would have
# surfaced only as a printed FAIL line in /tmp/cmd8c.out while the handoff still
# read "Status: OK" -- the recurring false-evidence class this orchestrator
# exists to prevent (cf. cmd8b's identical gap, closed in Cycle 1271).
log "cmd8c: paper_record_raw_coverage_audit"
mark_run "8c coverage audit"
COVERAGE_ARGS=()
if [[ -n "$EXTEND_BEFORE" ]]; then
  COVERAGE_ARGS=(--extend-before "$EXTEND_BEFORE")
fi
"$PY" research/paper_record_raw_coverage_audit.py ${COVERAGE_ARGS[@]+"${COVERAGE_ARGS[@]}"} > /tmp/cmd8c.out 2>&1
cmd8c_rc=$?
tail -6 /tmp/cmd8c.out
record_rc $cmd8c_rc "cmd8c coverage audit"

# --- 8d. Record <-> per-session artifact reconciliation (read-only) -----------
# research/paper_trading_artifact_reconciliation_audit.py is the only check that
# compares every run_history row with its four committed per-session parquet
# artifacts across the WHOLE record. audit_state_aggregates.py re-derives
# state-level fields from run_history only; drift_invariant_check.py checks the
# latest session's regime exposure; the coverage audit compares against
# data/raw. A dropped, duplicated, corrupted or wrongly reconstructed artifact
# (the 2026-11-02 repair defect it attests) would therefore pass every other
# step while the handoff read "Status: OK". Read-only: it writes only its own
# report and never the state, the artifacts or data/raw. A nonzero exit means an
# unattested mismatch -- record it as a step failure, do not hush it.
log "cmd8d: paper_trading_artifact_reconciliation_audit"
mark_run "8d artifact reconciliation"
"$PY" research/paper_trading_artifact_reconciliation_audit.py > /tmp/cmd8d.out 2>&1
cmd8d_rc=$?
tail -6 /tmp/cmd8d.out
record_rc $cmd8d_rc "cmd8d artifact reconciliation"

# --- 9. Durable handoff ------------------------------------------------------
log "writing durable handoff: $HANDOFF"
STATE_SHA="$("$PY" - <<'PY'
import hashlib, yaml
from pathlib import Path
p = Path("data/processed/paper_trading_state.yaml")
h = hashlib.sha256(p.read_bytes()).hexdigest()
s = yaml.safe_load(p.read_text()) or {}
print(f"{h} last_run={s.get('last_run_date')} nav={s.get('current_nav')} runs={len(s.get('run_history') or [])}")
PY
)"
# The State line is the evidence anchor for the whole cycle (hash + last_run +
# nav + run count): without it the handoff cannot prove which state the cycle
# ran against. A silent failure here (python error, missing yaml, missing
# dependency) produced an empty "- **State:** " while the script still reported
# "Status: OK" and exited 0 -- a false-assurance record that reads as a passing
# cycle. Fail the cycle instead (Cycle 1258).
record_rc $? "9 state fingerprint (State line)"
mark_run "9 state fingerprint"
# Evidence-integrity gap (Cycle 1259): the Cycle-1258 guard only caught the
# *empty* fingerprint (python error -> empty output -> rc!=0). A python that
# exits 0 but loads a state whose ``current_nav``/``last_run_date`` key is
# absent prints ``nav=None`` / ``last_run=None`` -- a syntactically present but
# semantically empty fingerprint that passed ``record_rc`` and yielded
# "Status: OK" with no verifiable NAV. Fail the cycle on a *malformed
# non-empty* fingerprint (missing/None nav, missing/None last_run, non-hex
# hash, non-integer run count). An empty fingerprint is left to record_rc's
# exit-code check so the 11 silent-success stubs (PYTHON=true, no output, exit
# 0) keep passing -- they are legitimately "no state to fingerprint" in tests,
# not a malformed production record.
# last_run is anchored to the YYYY-MM-DD session date, not a free string: the
# free `[^[:space:]]+` alternative accepted the literal token "None" (a state
# whose last_run_date key is absent prints last_run=None), which is exactly the
# semantically-empty fingerprint this guard exists to reject (Cycle 1260).
# nav allows an optional leading minus (nav=-?[0-9]+...): current_nav is a float
# and a paper account can legitimately fall below zero. The prior
# `[0-9]+...`-only pattern rejected a valid negative NAV as "malformed" and
# failed an otherwise-successful post-gate cycle with Status: FAILED, destroying
# the very success evidence this orchestrator exists to leave behind
# (test_negative_nav_fingerprint_is_not_malformed).
if [[ -n "$STATE_SHA" ]] \
   && ! [[ "$STATE_SHA" =~ ^[0-9a-fA-F]{64}\ last_run=20[0-9]{2}-[0-9]{2}-[0-9]{2}\ nav=-?[0-9]+\.?[0-9]*\ runs=[0-9]+$ ]]; then
  log "STEP FAILED (rc=1): 9 state fingerprint malformed (got: '$STATE_SHA')"
  FAILED=1
fi
if (( FAILED )); then
  STATUS="FAILED — one or more verification steps failed (see STEP FAILED lines above)"
else
  STATUS="OK — all verification steps passed"
fi
# A handoff that could not be written is NOT a successful cycle: the whole point
# of this script is to leave durable evidence in the repo (not /tmp, which is lost
# on runner teardown). Silently exiting 0 after a failed write would let a
# teardown kill erase the only record of the gate check.
NOTES_BLOCK=""
if [[ -n "$CYCLE_NOTES" ]]; then
  NOTES_BLOCK="- **Notes:**"$'\n'"$CYCLE_NOTES"
fi
if ! cat > "$HANDOFF" <<EOF
# Post-Gate Handoff — cycle for gate $GATE_HUMAN (orchestrator scripts/post_gate_orchestrator.sh)

- **Generated:** $(date -u +%FT%TZ) UTC
- **Status:** $STATUS
- **Mode:** $MODE
- **Gate state:** $GATE_STATE
- **State:** $STATE_SHA
- **Gate epoch:** $GATE_EPOCH ($GATE_HUMAN)
- **Orchestrator:** scripts/post_gate_orchestrator.sh (idempotent, restart-safe)
- **Cmds run:** ${CMDS_RUN:-none}
- **Cmds skipped:** ${CMDS_SKIPPED:-none}
$NOTES_BLOCK- **Waiter gap closed:** cmd7 now runs inside the cycle and the handoff is written into the repository (not /tmp).
EOF
then
  log "FATAL: could not write durable handoff to '$HANDOFF' (path unwritable?); refusing to report success"
  exit 1
fi
if (( FAILED )); then
  log "cycle complete WITH FAILURES; see handoff $HANDOFF"
  exit 1
fi
log "cycle complete"
exit 0