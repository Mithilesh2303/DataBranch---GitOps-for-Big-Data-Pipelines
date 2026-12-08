#!/usr/bin/env bash
set -euo pipefail

STRICT=0
if [[ "${1:-}" == "--strict" ]]; then
  STRICT=1
fi

missing=0

check_cmd() {
  local label="$1"
  shift
  if "$@" >/dev/null 2>&1; then
    printf "  [OK]      %s\n" "$label"
  else
    printf "  [MISSING] %s\n" "$label"
    missing=$((missing + 1))
  fi
}

echo "Checking DataBranch prerequisites..."
check_cmd "docker" command -v docker
check_cmd "docker compose" docker compose version
check_cmd "kubectl" command -v kubectl
check_cmd "helm" command -v helm
check_cmd "minikube" command -v minikube
check_cmd "ansible" command -v ansible
check_cmd "python3.11" command -v python3.11
check_cmd "git" command -v git

if [[ "$missing" -gt 0 ]]; then
  echo "Warning: $missing prerequisite(s) missing on host (needed for later milestones)."
  if [[ "$STRICT" -eq 1 ]]; then
    exit 1
  fi
else
  echo "All prerequisites present."
fi
