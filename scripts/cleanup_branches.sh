#!/usr/bin/env bash
set -euo pipefail

DRY_RUN=false
PREFIX=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=true
      shift
      ;;
    --prefix)
      PREFIX="${2:?--prefix requires a value}"
      shift 2
      ;;
    *)
      echo "Usage: cleanup_branches.sh [--dry-run] [--prefix PREFIX]"
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="python3"
fi

if [[ -z "${LAKEFS_ACCESS_KEY:-}" && -f "${REPO_ROOT}/ansible/secrets.local.yml" ]]; then
  LAKEFS_ACCESS_KEY="$(awk -F': ' '/^lakefs_access_key:/ {gsub(/["'\'' ]/, "", $2); print $2}' "${REPO_ROOT}/ansible/secrets.local.yml")"
  LAKEFS_SECRET_KEY="$(awk -F': ' '/^lakefs_secret_key:/ {gsub(/["'\'' ]/, "", $2); print $2}' "${REPO_ROOT}/ansible/secrets.local.yml")"
fi

PF_PID=""
cleanup() {
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ -z "${LAKEFS_ENDPOINT:-}" ]]; then
  kubectl -n platform port-forward svc/lakefs 18002:8000 >/dev/null 2>&1 &
  PF_PID=$!
  sleep 2
  export LAKEFS_ENDPOINT="http://127.0.0.1:18002"
fi

export LAKEFS_ACCESS_KEY="${LAKEFS_ACCESS_KEY:-AKIAIOSFOLKFSSAMPLES}"
export LAKEFS_SECRET_KEY="${LAKEFS_SECRET_KEY:-wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY}"
export PYTHONPATH="${REPO_ROOT}/services"
export DRY_RUN
export PREFIX

"${PYTHON_BIN}" - <<'PY'
import os
from common import lakefs_utils

dry_run = os.environ["DRY_RUN"] == "true"
prefix = os.environ["PREFIX"] or None
branches = lakefs_utils.list_branches(prefix=prefix)
candidates = [b for b in branches if b != "main"]

if not candidates:
    print("No non-main lakeFS branches found.")
else:
    for br in candidates:
        if dry_run:
            print(f"[DRY-RUN] Would delete branch: {br}")
        else:
            lakefs_utils.delete_branch(br)
            print(f"Deleted branch: {br}")
PY
