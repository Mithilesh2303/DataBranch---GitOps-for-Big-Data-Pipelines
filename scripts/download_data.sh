#!/usr/bin/env bash
set -euo pipefail

# Official NYC TLC trip record Parquet files:
#   https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
# Override MONTHS to download 24-36 consecutive months, e.g.:
#   MONTHS="2023-01 2023-02 ... 2024-12" ./scripts/download_data.sh
DEFAULT_MONTHS="2024-01"
MONTHS="${MONTHS:-${DEFAULT_MONTHS}}"
BASE_URL="${TLC_BASE_URL:-https://d37ci6vzurychx.cloudfront.net/trip-data}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${DATA_DIR:-${SCRIPT_DIR}/../data/yellow}"
mkdir -p "${DATA_DIR}"

for ym in ${MONTHS}; do
  file="yellow_tripdata_${ym}.parquet"
  dest="${DATA_DIR}/${file}"
  if [[ -s "${dest}" ]]; then
    echo "[SKIP] ${dest} already exists."
    continue
  fi
  echo "Downloading ${BASE_URL}/${file} -> ${dest}..."
  curl -fSL "${BASE_URL}/${file}" -o "${dest}"
done

echo "Dataset files in ${DATA_DIR}:"
ls -lh "${DATA_DIR}"
