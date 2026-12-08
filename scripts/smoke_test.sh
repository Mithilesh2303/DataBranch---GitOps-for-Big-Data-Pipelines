#!/usr/bin/env bash
set -euo pipefail

EXPECTED_TAG="${1:?Usage: smoke_test.sh <image_tag>}"
NAMESPACE="${NAMESPACE:-databranch}"
NODEPORT="${DASHBOARD_NODEPORT:-30808}"

echo "Waiting for dashboard rollout in namespace ${NAMESPACE}..."
kubectl -n "${NAMESPACE}" rollout status deployment/dashboard --timeout=120s

BASE_URL="${DASHBOARD_URL:-}"
PF_PID=""
cleanup() {
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ -z "${BASE_URL}" ]]; then
  MINIKUBE_IP="$(minikube ip 2>/dev/null || true)"
  if [[ -n "${MINIKUBE_IP}" ]] && curl -fsS -m 2 "http://${MINIKUBE_IP}:${NODEPORT}/health" >/dev/null 2>&1; then
    BASE_URL="http://${MINIKUBE_IP}:${NODEPORT}"
  else
    kubectl -n "${NAMESPACE}" port-forward svc/dashboard 18080:8080 >/dev/null 2>&1 &
    PF_PID=$!
    sleep 2
    BASE_URL="http://127.0.0.1:18080"
  fi
fi

echo "Smoke testing ${BASE_URL} (expecting tag ${EXPECTED_TAG})..."
for attempt in $(seq 1 15); do
  if curl -fsS -m 5 "${BASE_URL}/health" | grep -q '"ok"'; then
    VERSION_JSON="$(curl -fsS -m 5 "${BASE_URL}/version")"
    echo "Version response: ${VERSION_JSON}"
    if echo "${VERSION_JSON}" | grep -q "\"${EXPECTED_TAG}\""; then
      echo "Smoke test PASSED for tag ${EXPECTED_TAG}."
      exit 0
    fi
  fi
  sleep 2
done

echo "Smoke test FAILED: /health or /version did not match tag ${EXPECTED_TAG}."
exit 1
