"""Kubernetes, platform service health, and Elasticsearch log telemetry helpers."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from common.config import Settings, get_settings

K8S_SA_TOKEN_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
K8S_SA_CA_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
_CLUSTER_CACHE_LOCK = threading.Lock()
_CLUSTER_CACHE: tuple[float, dict[str, Any]] | None = None
_CLUSTER_CACHE_TTL_S = 3.0


def _k8s_client() -> tuple[str, dict[str, str], str | bool] | None:
    host = os.getenv("KUBERNETES_SERVICE_HOST")
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
    if not host or not K8S_SA_TOKEN_PATH.exists():
        return None
    token = K8S_SA_TOKEN_PATH.read_text(encoding="utf-8").strip()
    verify: str | bool = str(K8S_SA_CA_PATH) if K8S_SA_CA_PATH.exists() else False
    return f"https://{host}:{port}", {"Authorization": f"Bearer {token}"}, verify


def _k8s_get(
    client: httpx.Client, base_url: str, headers: dict[str, str], path: str
) -> dict[str, Any] | None:
    try:
        resp = client.get(f"{base_url}{path}", headers=headers)
        if resp.status_code == 200:
            data = resp.json()
            return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def _probe_http_health(url: str, ok_codes: tuple[int, ...] = (200,)) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(url)
            healthy = resp.status_code in ok_codes
            return {"status": "healthy" if healthy else "degraded", "http_code": resp.status_code}
    except Exception as exc:
        return {"status": "unreachable", "error": type(exc).__name__}


def _platform_health(cfg: Settings) -> dict[str, Any]:
    es_url = os.getenv("ELASTICSEARCH_URL", "").strip()
    vault_addr = os.getenv("VAULT_ADDR", "").strip()

    targets: list[tuple[str, str, tuple[int, ...]]] = [
        ("lakefs", f"{cfg.lakefs_endpoint.rstrip('/')}/api/v1/healthcheck", (200,)),
        ("minio", f"{cfg.s3_endpoint.rstrip('/')}/minio/health/live", (200,)),
    ]
    if es_url:
        targets.append(("elasticsearch", f"{es_url.rstrip('/')}/_cluster/health", (200,)))
    if vault_addr:
        targets.append(
            ("vault", f"{vault_addr.rstrip('/')}/v1/sys/health?standbyok=true", (200, 429))
        )

    checks: dict[str, Any] = {
        "elasticsearch": {"status": "unconfigured"},
        "vault": {"status": "unconfigured"},
    }
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(lambda t: (t[0], _probe_http_health(t[1], t[2])), targets))
    for name, res in results:
        checks[name] = res
    return checks


def get_cluster_status(settings: Settings | None = None) -> dict[str, Any]:
    """Return live Kubernetes workloads, KEDA HPA lag, ConfigMap rate, and platform health."""
    global _CLUSTER_CACHE
    cfg = settings or get_settings()
    app_ns = os.getenv("K8S_NAMESPACE", "databranch")
    preview_ns = os.getenv("K8S_PREVIEW_NAMESPACE", "databranch-preview")

    k8s_info = _k8s_client()
    if k8s_info is None:
        return {
            "k8s_available": False,
            "namespace": app_ns,
            "preview_namespace": preview_ns,
            "producer_rate": cfg.rate_per_sec,
            "hpa": None,
            "deployments": {},
            "pods": [],
            "jobs": [],
            "platform": _platform_health(cfg),
        }

    now = time.monotonic()
    with _CLUSTER_CACHE_LOCK:
        if _CLUSTER_CACHE is not None and (now - _CLUSTER_CACHE[0]) < _CLUSTER_CACHE_TTL_S:
            return _CLUSTER_CACHE[1]

    platform = _platform_health(cfg)

    base_url, headers, verify = k8s_info
    with httpx.Client(verify=verify, timeout=2.5) as client:
        pods_data = _k8s_get(client, base_url, headers, f"/api/v1/namespaces/{app_ns}/pods")
        cm_data = _k8s_get(
            client, base_url, headers, f"/api/v1/namespaces/{app_ns}/configmaps/producer-config"
        )
        hpa_data = _k8s_get(
            client,
            base_url,
            headers,
            f"/apis/autoscaling/v2/namespaces/{app_ns}/horizontalpodautoscalers/keda-hpa-ingest-worker-scaler",
        )
        deploys_data = _k8s_get(
            client, base_url, headers, f"/apis/apps/v1/namespaces/{app_ns}/deployments"
        )
        jobs_data = _k8s_get(client, base_url, headers, f"/apis/batch/v1/namespaces/{app_ns}/jobs")
        preview_jobs_data = _k8s_get(
            client, base_url, headers, f"/apis/batch/v1/namespaces/{preview_ns}/jobs"
        )

    producer_rate: int | str = cfg.rate_per_sec
    if cm_data and isinstance(cm_data.get("data"), dict):
        raw_rate = cm_data["data"].get("rate")
        if raw_rate is not None:
            try:
                producer_rate = int(raw_rate)
            except ValueError:
                producer_rate = str(raw_rate)

    deployments: dict[str, dict[str, Any]] = {}
    for item in (deploys_data or {}).get("items", []):
        name = item.get("metadata", {}).get("name")
        if not name:
            continue
        spec = item.get("spec", {})
        status = item.get("status", {})
        deployments[name] = {
            "desired": spec.get("replicas", 0),
            "replicas": status.get("replicas", 0),
            "ready": status.get("readyReplicas", 0),
            "updated": status.get("updatedReplicas", 0),
            "available": status.get("availableReplicas", 0),
        }

    hpa_summary: dict[str, Any] | None = None
    if hpa_data:
        hpa_spec = hpa_data.get("spec", {})
        hpa_status = hpa_data.get("status", {})
        current_val = None
        target_val = None
        metric_name = "kafka_lag"

        for spec_m in hpa_spec.get("metrics", []):
            ext = spec_m.get("external") or {}
            if ext:
                metric_name = ext.get("metric", {}).get("name", metric_name)
                target_val = ext.get("target", {}).get("averageValue") or ext.get("target", {}).get(
                    "value"
                )
        for curr_m in hpa_status.get("currentMetrics", []):
            ext = curr_m.get("external") or {}
            if ext:
                current_val = ext.get("current", {}).get("averageValue") or ext.get(
                    "current", {}
                ).get("value")

        hpa_summary = {
            "name": hpa_data.get("metadata", {}).get("name"),
            "min_replicas": hpa_spec.get("minReplicas", 1),
            "max_replicas": hpa_spec.get("maxReplicas", 5),
            "current_replicas": hpa_status.get("currentReplicas", 0),
            "desired_replicas": hpa_status.get("desiredReplicas", 0),
            "metric_name": metric_name,
            "current_lag": current_val,
            "target_lag": target_val or "5000",
        }

    pods: list[dict[str, Any]] = []
    for item in (pods_data or {}).get("items", []):
        meta = item.get("metadata", {})
        status = item.get("status", {})
        c_statuses = status.get("containerStatuses") or []
        ready_count = sum(1 for c in c_statuses if c.get("ready"))
        restarts = sum(int(c.get("restartCount") or 0) for c in c_statuses)
        image = ""
        containers = item.get("spec", {}).get("containers") or []
        if containers:
            image = containers[0].get("image", "")
        pods.append(
            {
                "name": meta.get("name"),
                "app": meta.get("labels", {}).get("app", "other"),
                "phase": status.get("phase", "Unknown"),
                "ready": f"{ready_count}/{len(c_statuses) or 1}",
                "restarts": restarts,
                "pod_ip": status.get("podIP", ""),
                "start_time": status.get("startTime", ""),
                "image": image,
            }
        )
    pods.sort(key=lambda p: (p["app"], p["start_time"] or "", p["name"] or ""), reverse=True)

    jobs: list[dict[str, Any]] = []
    for ns, jdata in ((app_ns, jobs_data), (preview_ns, preview_jobs_data)):
        for item in (jdata or {}).get("items", []):
            meta = item.get("metadata", {})
            status = item.get("status", {})
            succeeded = int(status.get("succeeded") or 0)
            failed = int(status.get("failed") or 0)
            active = int(status.get("active") or 0)
            if active > 0:
                state = "Running"
            elif failed > 0:
                state = "Failed"
            elif succeeded > 0:
                state = "Succeeded"
            else:
                state = "Pending"
            jobs.append(
                {
                    "name": meta.get("name"),
                    "namespace": ns,
                    "state": state,
                    "start_time": status.get("startTime", ""),
                    "completion_time": status.get("completionTime", ""),
                }
            )
    jobs.sort(key=lambda j: j["start_time"] or "", reverse=True)

    result = {
        "k8s_available": True,
        "namespace": app_ns,
        "preview_namespace": preview_ns,
        "producer_rate": producer_rate,
        "hpa": hpa_summary,
        "deployments": deployments,
        "pods": pods[:30],
        "jobs": jobs[:12],
        "platform": platform,
    }
    with _CLUSTER_CACHE_LOCK:
        _CLUSTER_CACHE = (time.monotonic(), result)
    return result


def get_recent_logs(
    service: str | None = None,
    event: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Query recent structured logs from Elasticsearch databranch-logs-* indices."""
    es_url = os.getenv("ELASTICSEARCH_URL", "").strip()
    if not es_url:
        return {"available": False, "reason": "ELASTICSEARCH_URL not configured", "logs": []}

    must_clauses: list[dict[str, Any]] = []
    if service:
        if service == "jenkins":
            must_clauses.append({"term": {"source.keyword": "jenkins"}})
        else:
            must_clauses.append({"term": {"service.keyword": service}})
    if event:
        must_clauses.append({"term": {"event.keyword": event}})

    query: dict[str, Any] = (
        {"bool": {"filter": must_clauses}} if must_clauses else {"match_all": {}}
    )
    payload = {
        "size": max(1, min(limit, 100)),
        "sort": [{"@timestamp": {"order": "desc"}}],
        "query": query,
    }

    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.post(
                f"{es_url.rstrip('/')}/databranch-logs-*/_search",
                json=payload,
            )
            if resp.status_code != 200:
                return {
                    "available": False,
                    "reason": f"Elasticsearch HTTP {resp.status_code}",
                    "logs": [],
                }
            data = resp.json()
    except Exception as exc:
        return {"available": False, "reason": type(exc).__name__, "logs": []}

    hits = data.get("hits", {}).get("hits", [])
    logs: list[dict[str, Any]] = []
    for hit in hits:
        src = hit.get("_source", {})
        pod_name = None
        k8s_meta = src.get("kubernetes")
        if isinstance(k8s_meta, dict):
            pod_name = (k8s_meta.get("pod") or {}).get("name")

        logs.append(
            {
                "timestamp": src.get("@timestamp") or src.get("timestamp"),
                "service": src.get("service") or src.get("source") or "unknown",
                "level": src.get("level", "INFO"),
                "event": src.get("event", ""),
                "pod": pod_name,
                "branch": src.get("branch"),
                "rows": src.get("rows") or src.get("rows_sent"),
                "rows_raw": src.get("rows_raw"),
                "rows_clean": src.get("rows_clean"),
                "passed": src.get("passed"),
                "status": src.get("status"),
                "duration_s": src.get("duration_s"),
                "image_tag": src.get("image_tag"),
                "lag": src.get("lag"),
            }
        )

    return {
        "available": True,
        "total": data.get("hits", {}).get("total", {}).get("value", len(logs)),
        "logs": logs,
    }
