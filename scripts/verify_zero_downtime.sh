#!/usr/bin/env bash
set -euo pipefail

# Continuously probe the dashboard Service during a RollingUpdate rollout and verify 0 failed requests.
# Usage:
#   ./scripts/verify_zero_downtime.sh [image_tag] [dockerhub_user]
# If image_tag and dockerhub_user are provided, runs ansible/deploy.yml; otherwise restarts deployment/dashboard.

IMAGE_TAG="${1:-${IMAGE_TAG:-}}"
DOCKERHUB_USER="${2:-${DOCKERHUB_USER:-}}"
NAMESPACE="${NAMESPACE:-databranch}"
NODEPORT="${DASHBOARD_NODEPORT:-30808}"
INTERVAL_S="${PROBE_INTERVAL_S:-0.2}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="python3"
fi

BASE_URL="${DASHBOARD_URL:-}"
PROBE_MODE="local"
PF_PID=""
PROBE_PID=""
STOP_FILE="$(mktemp -u)"
STATS_FILE="$(mktemp)"

cleanup() {
  touch "${STOP_FILE}" >/dev/null 2>&1 || true
  docker exec minikube rm -f /tmp/zd_stop >/dev/null 2>&1 || true
  if [[ -n "${PROBE_PID}" ]]; then
    wait "${PROBE_PID}" >/dev/null 2>&1 || true
  fi
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
  rm -f "${STOP_FILE}" "${STATS_FILE}"
}
trap cleanup EXIT

if [[ -z "${BASE_URL}" ]]; then
  MINIKUBE_IP="$(minikube ip 2>/dev/null || true)"
  if [[ -n "${MINIKUBE_IP}" ]] && curl -fsS -m 2 "http://${MINIKUBE_IP}:${NODEPORT}/health" >/dev/null 2>&1; then
    BASE_URL="http://${MINIKUBE_IP}:${NODEPORT}"
  elif docker exec minikube curl -fsS -m 2 "http://127.0.0.1:${NODEPORT}/health" >/dev/null 2>&1; then
    PROBE_MODE="minikube_exec"
    BASE_URL="http://127.0.0.1:${NODEPORT}"
  else
    kubectl -n "${NAMESPACE}" port-forward svc/dashboard 18081:8080 >/dev/null 2>&1 &
    PF_PID=$!
    sleep 2
    BASE_URL="http://127.0.0.1:18081"
  fi
fi

echo "Starting continuous HTTP prober (${PROBE_MODE} -> ${BASE_URL}, interval=${INTERVAL_S}s)..."
if [[ "${PROBE_MODE}" == "minikube_exec" ]]; then
  docker exec minikube rm -f /tmp/zd_stop /tmp/zd_stats >/dev/null 2>&1 || true
  docker exec minikube sh -c "
    total=0; failed=0
    while [ ! -f /tmp/zd_stop ]; do
      total=\$((total + 1))
      code=\$(curl -sS -m 2 -o /dev/null -w '%{http_code}' '${BASE_URL}/health' || echo 000)
      if [ \"\$code\" != '200' ]; then
        failed=\$((failed + 1))
      fi
      sleep ${INTERVAL_S}
    done
    printf '{\"total\": %d, \"failed\": %d}\n' \"\$total\" \"\$failed\" > /tmp/zd_stats
  " &
  PROBE_PID=$!
else
  "${PYTHON_BIN}" - "${BASE_URL}" "${INTERVAL_S}" "${STOP_FILE}" "${STATS_FILE}" <<'PY' &
import json
import sys
import time
import urllib.request
from pathlib import Path

base_url, interval_s, stop_path, stats_path = (
    sys.argv[1],
    float(sys.argv[2]),
    Path(sys.argv[3]),
    Path(sys.argv[4]),
)

total = 0
failed = 0
tags: list[str] = []
errors: list[str] = []

while not stop_path.exists():
    total += 1
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=2.0) as resp:
            if resp.status != 200:
                failed += 1
                errors.append(f"/health HTTP {resp.status}")
        with urllib.request.urlopen(f"{base_url}/version", timeout=2.0) as resp:
            if resp.status != 200:
                failed += 1
                errors.append(f"/version HTTP {resp.status}")
            else:
                body = json.loads(resp.read().decode("utf-8"))
                tag = str(body.get("image_tag", ""))
                if tag and tag not in tags:
                    tags.append(tag)
    except Exception as exc:
        failed += 1
        errors.append(str(exc))
    time.sleep(interval_s)

stats_path.write_text(
    json.dumps({"total": total, "failed": failed, "tags_seen": tags, "errors": errors[:10]}, indent=2),
    encoding="utf-8",
)
PY
  PROBE_PID=$!
fi

sleep 1
if [[ -n "${IMAGE_TAG}" && -n "${DOCKERHUB_USER}" ]]; then
  echo "Running ansible/deploy.yml rollout for image_tag=${IMAGE_TAG}..."
  ANSIBLE_CONFIG="${REPO_ROOT}/ansible/ansible.cfg" ansible-playbook \
    -i "${REPO_ROOT}/ansible/inventory/hosts.yml" "${REPO_ROOT}/ansible/deploy.yml" \
    -e "image_tag=${IMAGE_TAG}" \
    -e "dockerhub_user=${DOCKERHUB_USER}"
else
  echo "Restarting deployment/dashboard and waiting for RollingUpdate..."
  kubectl -n "${NAMESPACE}" rollout restart deployment/dashboard
  kubectl -n "${NAMESPACE}" rollout status deployment/dashboard --timeout=180s
fi
sleep 1

if [[ "${PROBE_MODE}" == "minikube_exec" ]]; then
  docker exec minikube touch /tmp/zd_stop
  wait "${PROBE_PID}"
  PROBE_PID=""
  docker exec minikube cat /tmp/zd_stats > "${STATS_FILE}"
else
  touch "${STOP_FILE}"
  wait "${PROBE_PID}"
  PROBE_PID=""
fi

echo "Zero-downtime rollout probe results:"
cat "${STATS_FILE}"
echo ""

FAILED_COUNT="$("${PYTHON_BIN}" -c "import json; print(json.load(open('${STATS_FILE}'))['failed'])")"
if [[ "${FAILED_COUNT}" -ne 0 ]]; then
  echo "FAIL: observed ${FAILED_COUNT} failed request(s) during rollout."
  exit 1
fi

echo "PASS: 0 failed requests during dashboard RollingUpdate."

