#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DATA_DIR="${DATA_DIR:-${REPO_ROOT}/data/yellow}"
NAMESPACE="${NAMESPACE:-platform}"
BUCKET="${DATASET_BUCKET:-dataset}"

if ! ls "${DATA_DIR}"/*.parquet >/dev/null 2>&1; then
  echo "No .parquet files found in ${DATA_DIR}. Run ./scripts/download_data.sh first."
  exit 1
fi

PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="python3"
fi

# Resolve MinIO credentials from ansible/secrets.local.yml or env
if [[ -z "${MINIO_ACCESS_KEY:-}" && -f "${REPO_ROOT}/ansible/secrets.local.yml" ]]; then
  MINIO_ACCESS_KEY="$(awk -F': ' '/^minio_access_key:/ {gsub(/["'\'' ]/, "", $2); print $2}' "${REPO_ROOT}/ansible/secrets.local.yml")"
  MINIO_SECRET_KEY="$(awk -F': ' '/^minio_secret_key:/ {gsub(/["'\'' ]/, "", $2); print $2}' "${REPO_ROOT}/ansible/secrets.local.yml")"
fi
MINIO_ACCESS_KEY="${MINIO_ACCESS_KEY:-minioadmin}"
MINIO_SECRET_KEY="${MINIO_SECRET_KEY:-minioadmin}"

PF_PID=""
cleanup() {
  if [[ -n "${PF_PID}" ]]; then
    kill "${PF_PID}" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

kubectl -n "${NAMESPACE}" port-forward svc/minio 19099:9000 >/dev/null 2>&1 &
PF_PID=$!
sleep 2

S3_ENDPOINT="http://127.0.0.1:19099" \
MINIO_ACCESS_KEY="${MINIO_ACCESS_KEY}" \
MINIO_SECRET_KEY="${MINIO_SECRET_KEY}" \
DATASET_BUCKET="${BUCKET}" \
DATA_DIR="${DATA_DIR}" \
"${PYTHON_BIN}" - <<'PY'
import os
from pathlib import Path
import boto3
from botocore.config import Config

s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["S3_ENDPOINT"],
    aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
    aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
    region_name="us-east-1",
    config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
)
bucket = os.environ["DATASET_BUCKET"]
for path in sorted(Path(os.environ["DATA_DIR"]).glob("*.parquet")):
    key = f"yellow/{path.name}"
    print(f"Uploading {path.name} -> s3://{bucket}/{key}...")
    s3.upload_file(str(path), bucket, key)
print("Upload complete.")
PY
