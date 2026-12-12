#!/usr/bin/env bash
set -euo pipefail

# Demonstrates injecting dirty rows onto a branch so max_rejected_ratio (> 0.05) fails the gate
# and leaves main's commit unchanged.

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
  kubectl -n platform port-forward svc/lakefs 18004:8000 >/dev/null 2>&1 &
  PF_PID=$!
  sleep 2
  export LAKEFS_ENDPOINT="http://127.0.0.1:18004"
fi

export LAKEFS_ACCESS_KEY="${LAKEFS_ACCESS_KEY:-AKIAIOSFOLKFSSAMPLES}"
export LAKEFS_SECRET_KEY="${LAKEFS_SECRET_KEY:-wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY}"
export LAKEFS_REPO="${LAKEFS_REPO:-databranch}"
export PYTHONPATH="${REPO_ROOT}/services"

BRANCH_NAME="demo-bad-data-$(date -u +%Y%m%d%H%M%S)"
REPORT_PATH="${REPO_ROOT}/reports/demo-bad-data.json"
mkdir -p "${REPO_ROOT}/reports"

MAIN_BEFORE="$("${PYTHON_BIN}" -c "from common import lakefs_utils; print(lakefs_utils.head_commit_id('main'))")"
echo "lakeFS main commit before bad data injection: ${MAIN_BEFORE}"

"${PYTHON_BIN}" - <<PY
import json
from datetime import UTC, datetime
import pyarrow as pa
from common import lakefs_utils, storage
from common.schema import TRIP_SCHEMA

branch = "${BRANCH_NAME}"
repo = "${LAKEFS_REPO}"
s3 = storage.get_lakefs_s3_client()

baseline_raw = 1000
if storage.object_exists(repo, "main/curated/_quality/metrics.json", client=s3):
    m = json.loads(storage.get_bytes(repo, "main/curated/_quality/metrics.json", client=s3))
    baseline_raw = max(1000, int(m.get("rows_raw") or 1000))
else:
    raw_objs = [
        k for k in storage.list_keys(prefix="main/raw/", bucket=repo, client=s3) if k.endswith(".parquet")
    ]
    baseline_raw = max(1000, len(raw_objs) * 7000)

bad_count = max(5000, int(baseline_raw * 0.15))
print(f"Creating branch {branch} from main and injecting {bad_count} bad rows...")
lakefs_utils.create_branch(branch, source="main", exist_ok=True, repo_name=repo)

t0 = datetime(2024, 1, 15, 10, 0, tzinfo=UTC)
t1 = datetime(2024, 1, 15, 10, 15, tzinfo=UTC)
bad_table = pa.table(
    {
        "tpep_pickup_datetime": pa.array([t0] * bad_count, type=pa.timestamp("us", tz="UTC")),
        "tpep_dropoff_datetime": pa.array([t1] * bad_count, type=pa.timestamp("us", tz="UTC")),
        "passenger_count": pa.array([1] * bad_count, type=pa.int64()),
        "trip_distance": pa.array([-5.0] * bad_count, type=pa.float64()),
        "pulocationid": pa.array([100] * bad_count, type=pa.int64()),
        "dolocationid": pa.array([110] * bad_count, type=pa.int64()),
        "payment_type": pa.array([1] * bad_count, type=pa.int64()),
        "fare_amount": pa.array([-25.0] * bad_count, type=pa.float64()),
        "total_amount": pa.array([-25.0] * bad_count, type=pa.float64()),
    },
    schema=TRIP_SCHEMA,
)
storage.put_parquet(
    bad_table,
    bucket=repo,
    key=f"{branch}/raw/dt=2024-01-15/part-bad-data.parquet",
    client=s3,
)
lakefs_utils.commit(branch, "Inject bad rows for gate failure demo", repo_name=repo)
PY

set +e
"${PYTHON_BIN}" -m etl.src.run_etl \
  --branch "${BRANCH_NAME}" \
  --merge-if-pass \
  --report-path "${REPORT_PATH}"
ETL_RC=$?
set -e

MAIN_AFTER="$("${PYTHON_BIN}" -c "from common import lakefs_utils; print(lakefs_utils.head_commit_id('main'))")"
echo "lakeFS main commit after bad data run : ${MAIN_AFTER}"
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

echo "DEMO PASSED: Bad data exited 2 (max_rejected_ratio failed) and left main unchanged."
