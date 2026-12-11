#!/usr/bin/env bash
set -euo pipefail

RATE="${1:-4000}"
DURATION="${2:-90}"
BASELINE_RATE="${BASELINE_RATE:-200}"
NAMESPACE="${NAMESPACE:-databranch}"

cleanup() {
  echo "Restoring producer rate to ${BASELINE_RATE} rows/sec..."
  kubectl -n "${NAMESPACE}" patch configmap producer-config \
    --type merge -p "{\"data\":{\"rate\":\"${BASELINE_RATE}\"}}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "Setting producer rate to ${RATE} rows/sec via ConfigMap producer-config..."
kubectl -n "${NAMESPACE}" patch configmap producer-config \
  --type merge -p "{\"data\":{\"rate\":\"${RATE}\"}}"

ELAPSED=0
MAX_REPLICAS_SEEN=1
while [[ "${ELAPSED}" -lt "${DURATION}" ]]; do
  READY_REPLICAS="$(kubectl -n "${NAMESPACE}" get deploy ingest-worker -o jsonpath='{.status.replicas}' 2>/dev/null || echo 1)"
  READY_REPLICAS="${READY_REPLICAS:-1}"
  if [[ "${READY_REPLICAS}" -gt "${MAX_REPLICAS_SEEN}" ]]; then
    MAX_REPLICAS_SEEN="${READY_REPLICAS}"
  fi
  echo "[${ELAPSED}s/${DURATION}s] ingest-worker replicas=${READY_REPLICAS}"
  kubectl -n "${NAMESPACE}" get hpa || true
  if [[ "${READY_REPLICAS}" -gt 1 && "${ELAPSED}" -ge 30 ]]; then
    echo "Observed scale-up to ${READY_REPLICAS} replicas under load."
    break
  fi
  sleep 10
  ELAPSED=$((ELAPSED + 10))
done

cleanup
trap - EXIT

echo "Waiting for ingest-worker to scale back down to 1..."
for attempt in $(seq 1 36); do
  CURR="$(kubectl -n "${NAMESPACE}" get deploy ingest-worker -o jsonpath='{.status.replicas}' 2>/dev/null || echo 1)"
  echo "[scale-down ${attempt}/36] ingest-worker replicas=${CURR:-1}"
  if [[ "${CURR:-1}" -le 1 ]]; then
    echo "Load test complete (peak replicas seen: ${MAX_REPLICAS_SEEN})."
    exit 0
  fi
  sleep 10
done

echo "Warning: ingest-worker has not yet scaled down to 1 within timeout (peak: ${MAX_REPLICAS_SEEN})."
