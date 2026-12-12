#!/usr/bin/env bash
set -euo pipefail

# Demonstrates a bad code commit (removing the fare_amount >= 0 filter in clean.py).
# Runs safely against an isolated temp copy so the main working tree is never altered.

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

TMP_DIR="$(mktemp -d)"
PF_PID=""
cleanup() {
  rm -rf "${TMP_DIR}"
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ -z "${LAKEFS_ENDPOINT:-}" ]]; then
  kubectl -n platform port-forward svc/lakefs 18003:8000 >/dev/null 2>&1 &
  PF_PID=$!
  sleep 2
  export LAKEFS_ENDPOINT="http://127.0.0.1:18003"
fi

export LAKEFS_ACCESS_KEY="${LAKEFS_ACCESS_KEY:-AKIAIOSFOLKFSSAMPLES}"
export LAKEFS_SECRET_KEY="${LAKEFS_SECRET_KEY:-wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY}"
export LAKEFS_REPO="${LAKEFS_REPO:-databranch}"

cp -R "${REPO_ROOT}/services" "${TMP_DIR}/services"
CLEAN_PY="${TMP_DIR}/services/etl/src/transforms/clean.py"

"${PYTHON_BIN}" - <<PY
from pathlib import Path

path = Path("${CLEAN_PY}")
text = path.read_text(encoding="utf-8")
old = "AND fare_amount IS NOT NULL\n          AND fare_amount >= 0"
new = "AND fare_amount IS NOT NULL"
if old not in text:
    raise SystemExit("Could not locate fare_amount filter in clean.py")
path.write_text(text.replace(old, new, 1), encoding="utf-8")
print("Removed fare_amount >= 0 filter in isolated copy:", path)
PY

BRANCH_NAME="demo-bad-commit-$(date -u +%Y%m%d%H%M%S)"
REPORT_PATH="${REPO_ROOT}/reports/demo-bad-commit.json"
mkdir -p "${REPO_ROOT}/reports"

export PYTHONPATH="${TMP_DIR}/services"

"${PYTHON_BIN}" - <<PY
from common import lakefs_utils
lakefs_utils.commit("main", "pre-demo snapshot")
lakefs_utils.create_branch("${BRANCH_NAME}", source="main", exist_ok=True)
PY

MAIN_BEFORE="$("${PYTHON_BIN}" -c "from common import lakefs_utils; print(lakefs_utils.head_commit_id('main'))")"
echo "lakeFS main commit before bad ETL run: ${MAIN_BEFORE}"

set +e
"${PYTHON_BIN}" -m etl.src.run_etl \
  --branch "${BRANCH_NAME}" \
  --merge-if-pass \
  --report-path "${REPORT_PATH}"
ETL_RC=$?
set -e

MAIN_AFTER="$("${PYTHON_BIN}" -c "from common import lakefs_utils; print(lakefs_utils.head_commit_id('main'))")"
echo "lakeFS main commit after bad ETL run : ${MAIN_AFTER}"
echo "ETL exit code: ${ETL_RC}"
echo "Gate report (${REPORT_PATH}):"
cat "${REPORT_PATH}"
echo ""

if [[ "${ETL_RC}" -ne 2 ]]; then
  echo "FAIL: expected exit code 2 on gate failure, got ${ETL_RC}"
  exit 1
fi
if [[ "${MAIN_BEFORE}" != "${MAIN_AFTER}" ]]; then
  echo "FAIL: main commit changed despite gate failure!"
  exit 1
fi

echo "DEMO PASSED: Bad ETL commit exited 2 (min_fare_amount failed) and left main unchanged."
