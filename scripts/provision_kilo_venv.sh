#!/usr/bin/env bash
# Provision (or verify) the isolated interpreter environment used by the
# post-gate cycle. /tmp/kilo-venv is ephemeral and the workflow controller does
# not create it, so a fresh container otherwise reaches the gate with no
# runnable interpreter and the cycle aborts before its first step.
set -Eeuo pipefail

VENV_DIR="${VENV_DIR:-/tmp/kilo-venv}"
REQUIREMENTS="${REQUIREMENTS:-}"
CHECK=0
MINIMAL_PKGS=(numpy pandas scipy statsmodels arch yfinance pyarrow pyyaml pytest ruff)

# --- argument parsing -------------------------------------------------------
while (( $# > 0 )); do
  case "$1" in
    --venv) shift; VENV_DIR="$1"; shift ;;
    --requirements) shift; REQUIREMENTS="$1"; shift ;;
    --check) CHECK=1; shift ;;
    -h|--help)
      printf 'usage: provision_kilo_venv.sh [--venv DIR] [--requirements FILE] [--check]\n'
      exit 0 ;;
    *) printf '[provision] FATAL: unknown argument %s\n' "$1" >&2; exit 2 ;;
  esac
done

log() { printf '[provision] %s\n' "$*"; }
die() { printf '[provision] FATAL: %s\n' "$*" >&2; exit 1; }

_imports_ok() {
  "$VENV_DIR/bin/python" -c 'import numpy, pandas, scipy, statsmodels, arch, yfinance, yaml, pyarrow, pytest' >/dev/null 2>&1
}

_ruff_ok() {
  "$VENV_DIR/bin/ruff" --version >/dev/null 2>&1
}

if (( CHECK )); then
  if _imports_ok && _ruff_ok; then
    log "ready: $VENV_DIR"
    exit 0
  fi
  log "incomplete: $VENV_DIR (missing required modules or ruff)"
  exit 1
fi

if [[ -x "$VENV_DIR/bin/python" && -x "$VENV_DIR/bin/ruff" ]] && _imports_ok && _ruff_ok; then
  log "already provisioned: $VENV_DIR ($("$VENV_DIR/bin/python" --version 2>&1), ruff $("$VENV_DIR/bin/ruff" --version 2>&1))"
  exit 0
fi

log "provisioning $VENV_DIR (missing or incomplete environment)"
command -v python3 >/dev/null 2>&1 || die "python3 not found on PATH; cannot create $VENV_DIR"
python3 -m venv "$VENV_DIR" || die "python3 -m venv $VENV_DIR failed"
"$VENV_DIR/bin/python" -m pip install --no-cache-dir --quiet --upgrade pip >/dev/null 2>&1 || true

if [[ -n "$REQUIREMENTS" ]]; then
  [[ -f "$REQUIREMENTS" ]] || die "requirements file not found: $REQUIREMENTS"
  PIP_ARGS=(-r "$REQUIREMENTS")
else
  PIP_ARGS=("${MINIMAL_PKGS[@]}")
fi

"$VENV_DIR/bin/python" -m pip install --no-cache-dir "${PIP_ARGS[@]}" || die "pip install failed for $VENV_DIR"

_imports_ok || die "provisioned environment is missing required modules: $VENV_DIR"
_ruff_ok || die "provisioned environment is missing a working ruff: $VENV_DIR"
log "provisioned OK: $VENV_DIR ($("$VENV_DIR/bin/python" --version 2>&1), ruff $("$VENV_DIR/bin/ruff" --version 2>&1))"