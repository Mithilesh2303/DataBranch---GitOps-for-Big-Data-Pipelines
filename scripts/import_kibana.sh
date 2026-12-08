#!/usr/bin/env bash
set -euo pipefail

KIBANA_URL="${KIBANA_URL:-}"
PF_PID=""
cleanup() {
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ -z "${KIBANA_URL}" ]]; then
  kubectl -n platform port-forward svc/kibana 15601:5601 >/dev/null 2>&1 &
  PF_PID=$!
  sleep 3
  KIBANA_URL="http://127.0.0.1:15601"
fi

curl -fsS -X POST "${KIBANA_URL}/api/data_views/data_view" \
  -H "kbn-xsrf: true" \
  -H "Content-Type: application/json" \
  -d '{"data_view":{"title":"databranch-logs-*","timeFieldName":"@timestamp","name":"databranch-logs"}}' \
  >/dev/null 2>&1 || true

DASHBOARD_FILE="observability/kibana/dashboards.ndjson"
if [[ -f "${DASHBOARD_FILE}" ]]; then
  curl -fsS -X POST "${KIBANA_URL}/api/saved_objects/_import?overwrite=true" \
    -H "kbn-xsrf: true" \
    -F "file=@${DASHBOARD_FILE}"
  echo "Imported ${DASHBOARD_FILE} into Kibana."
else
  echo "No ${DASHBOARD_FILE} found; data view ensured."
fi
