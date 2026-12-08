#!/usr/bin/env bash
set -uo pipefail

EVENT="${1:-unknown}"
STATUS="${2:-unknown}"
shift 2 || true

LOGSTASH_URL="${LOGSTASH_URL:-}"
if [[ -z "$LOGSTASH_URL" ]]; then
  exit 0
fi

EXTRA_JSON=""
for kv in "$@"; do
  key="${kv%%=*}"
  val="${kv#*=}"
  EXTRA_JSON="${EXTRA_JSON},\"${key}\":\"${val}\""
done

TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
PAYLOAD=$(cat <<EOF
{"timestamp":"${TS}","service":"jenkins","level":"INFO","event":"${EVENT}","status":"${STATUS}","job":"${JOB_NAME:-local}","branch":"${BRANCH_NAME:-main}","build_number":"${BUILD_NUMBER:-0}","sha":"${GIT_COMMIT:-dev}"${EXTRA_JSON}}
EOF
)

curl -sS -m 3 -X POST -H "Content-Type: application/json" -d "$PAYLOAD" "$LOGSTASH_URL" >/dev/null 2>&1 || true
