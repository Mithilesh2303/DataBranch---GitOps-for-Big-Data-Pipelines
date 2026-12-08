#!/usr/bin/env bash
set -euo pipefail

OUT="${1:-jenkins/kubeconfig}"
MINIKUBE_IP="$(minikube ip)"

kubectl config view --raw --flatten --minify > "${OUT}"
python3 - "${OUT}" "${MINIKUBE_IP}" <<'PY'
import re, sys
path, ip = sys.argv[1], sys.argv[2]
text = open(path, encoding="utf-8").read()
text = re.sub(r"server:\s*https://[^\s]+", f"server: https://{ip}:8443", text)
open(path, "w", encoding="utf-8").write(text)
PY
chmod 644 "${OUT}"
echo "Wrote Jenkins kubeconfig pointing to https://${MINIKUBE_IP}:8443 -> ${OUT}"
