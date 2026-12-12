#!/usr/bin/env bash
set -euo pipefail

BRANCH_NAME="${1:?Usage: run_etl_job.sh <branch> <merge|nomerge> <image_tag> <namespace>}"
MERGE_MODE="${2:?Usage: run_etl_job.sh <branch> <merge|nomerge> <image_tag> <namespace>}"
IMAGE_TAG="${3:?Usage: run_etl_job.sh <branch> <merge|nomerge> <image_tag> <namespace>}"
NAMESPACE="${4:-databranch}"
DOCKERHUB_USER="${DOCKERHUB_USER:?DOCKERHUB_USER must be set}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

SAFE_BRANCH="$(printf '%s' "${BRANCH_NAME}" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9-]/-/g; s/^-*//; s/-*$//' | cut -c1-40)"
if [[ -z "${SAFE_BRANCH}" ]]; then
  SAFE_BRANCH="etl"
fi

export BRANCH_NAME
export SAFE_BRANCH
export NAMESPACE
export JOB_NAME="etl-${SAFE_BRANCH}-$(date -u +%H%M%S)"
export ETL_IMAGE="${DOCKERHUB_USER}/databranch-etl:${IMAGE_TAG}"
if [[ "${MERGE_MODE}" == "merge" ]]; then
  export MERGE_FLAG="--merge-if-pass"
else
  export MERGE_FLAG=""
fi

mkdir -p "${REPO_ROOT}/reports"
REPORT_FILE="${REPO_ROOT}/reports/gate-report-${SAFE_BRANCH}.json"

echo "Submitting ETL Job ${JOB_NAME} (${ETL_IMAGE}) in namespace ${NAMESPACE}..."
envsubst '${JOB_NAME} ${NAMESPACE} ${SAFE_BRANCH} ${ETL_IMAGE} ${BRANCH_NAME} ${MERGE_FLAG}' \
  < "${SCRIPT_DIR}/etl-job.yaml.tmpl" | kubectl apply -f -

SUCCEEDED=0
FAILED=0
for _ in $(seq 1 240); do
  SUCCEEDED="$(kubectl -n "${NAMESPACE}" get job "${JOB_NAME}" -o jsonpath='{.status.succeeded}' 2>/dev/null || echo 0)"
  FAILED="$(kubectl -n "${NAMESPACE}" get job "${JOB_NAME}" -o jsonpath='{.status.failed}' 2>/dev/null || echo 0)"
  if [[ "${SUCCEEDED:-0}" -ge 1 || "${FAILED:-0}" -ge 1 ]]; then
    break
  fi
  sleep 2
done

echo "--- Logs for job/${JOB_NAME} ---"
LOGS="$(kubectl -n "${NAMESPACE}" logs "job/${JOB_NAME}" || true)"
printf '%s\n' "${LOGS}"
echo "---------------------------------"

GATE_LINE="$(printf '%s\n' "${LOGS}" | grep '"event": "gate_result"' | tail -n 1 || true)"
if [[ -n "${GATE_LINE}" ]]; then
  printf '%s\n' "${GATE_LINE}" > "${REPORT_FILE}"
  echo "Wrote gate report to ${REPORT_FILE}"
fi

if [[ "${SUCCEEDED:-0}" -ge 1 ]]; then
  echo "ETL Job ${JOB_NAME} succeeded."
  exit 0
fi

POD_EXIT="$(kubectl -n "${NAMESPACE}" get pods -l "job-name=${JOB_NAME}" -o jsonpath='{.items[0].status.containerStatuses[0].state.terminated.exitCode}' 2>/dev/null || echo 1)"
echo "ETL Job ${JOB_NAME} failed (exit code ${POD_EXIT:-1})."
exit "${POD_EXIT:-1}"
