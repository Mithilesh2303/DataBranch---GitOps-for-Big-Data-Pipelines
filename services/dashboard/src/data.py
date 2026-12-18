"""Data access, branch inspection, and quality gate helpers for the DataBranch dashboard."""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import duckdb

from common import lakefs_utils, storage
from common.config import Settings, get_settings

CACHE_TTL_SECONDS = 15.0
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._-]+$")

SAMPLE_HOURLY_TRIPS: list[dict[str, Any]] = [
    {"pickup_hour": 0, "trips": 420, "avg_fare": 16.4, "avg_distance": 3.8},
    {"pickup_hour": 4, "trips": 190, "avg_fare": 18.1, "avg_distance": 4.9},
    {"pickup_hour": 8, "trips": 980, "avg_fare": 14.9, "avg_distance": 2.7},
    {"pickup_hour": 12, "trips": 1120, "avg_fare": 15.2, "avg_distance": 2.5},
    {"pickup_hour": 16, "trips": 1250, "avg_fare": 16.8, "avg_distance": 2.9},
    {"pickup_hour": 20, "trips": 1040, "avg_fare": 15.7, "avg_distance": 3.1},
]

SAMPLE_REVENUE_BY_PAYMENT: list[dict[str, Any]] = [
    {"payment_type": "Credit Card", "trips": 3850, "total_revenue": 64120.50},
    {"payment_type": "Cash", "trips": 1050, "total_revenue": 15280.00},
    {"payment_type": "No Charge", "trips": 65, "total_revenue": 0.00},
    {"payment_type": "Dispute", "trips": 35, "total_revenue": 410.25},
]

SAMPLE_DISTANCE_BINS: list[dict[str, Any]] = [
    {"bin_label": "0-1 mi", "trips": 1340},
    {"bin_label": "1-3 mi", "trips": 2110},
    {"bin_label": "3-5 mi", "trips": 890},
    {"bin_label": "5-10 mi", "trips": 480},
    {"bin_label": "10+ mi", "trips": 180},
]

SAMPLE_QUALITY_METRICS: dict[str, Any] = {
    "rows_raw": 5080,
    "rows_clean": 5000,
    "rows_rejected": 80,
    "rejected_by_reason": {
        "bad_time_order": 5,
        "negative_fare": 32,
        "bad_distance": 41,
        "null_passenger_count": 2,
        "bad_timestamp_range": 0,
    },
    "min_fare": 2.5,
    "max_distance": 38.4,
    "bad_time_order_count": 0,
    "duplicate_count": 0,
}

GATE_THRESHOLDS: dict[str, Any] = {
    "required_curated_tables": ["hourly_trips", "revenue_by_payment_type", "trip_distance_bins"],
    "max_rejected_ratio": 0.05,
    "max_duplicate_ratio": 0.01,
    "min_fare_amount": 0.0,
    "max_trip_distance": 200.0,
    "max_bad_time_order_count": 0,
    "max_table_shrink_ratio": 0.20,
}

_cache_lock = threading.Lock()
_cache: dict[tuple[str, str, str], tuple[float, list[dict[str, Any]]]] = {}
_metrics_cache: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}


def clear_cache() -> None:
    """Clear the curated-table and metrics query caches (useful in tests)."""
    with _cache_lock:
        _cache.clear()
        _metrics_cache.clear()


def _sanitize_branch(branch: str | None) -> str:
    candidate = (branch or "main").strip()
    if not candidate or not _BRANCH_RE.fullmatch(candidate):
        raise ValueError(f"Invalid branch name: {branch!r}")
    return candidate


def _lakefs_enabled(cfg: Settings) -> bool:
    return bool(cfg.lakefs_access_key and cfg.lakefs_secret_key)


def is_ready(settings: Settings | None = None) -> tuple[bool, str]:
    """Verify lakeFS connectivity when credentials are configured."""
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return True, "sample"
    try:
        lakefs_utils.head_commit_id("main", repo_name=cfg.lakefs_repo)
        return True, "lakefs"
    except Exception:
        return False, "lakefs_unreachable"


def get_data_commit_id(settings: Settings | None = None, ref: str = "main") -> str:
    """Return current lakeFS ref commit ID ('n/a' when lakeFS is not configured)."""
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return "n/a"
    try:
        safe_ref = _sanitize_branch(ref)
        return lakefs_utils.head_commit_id(safe_ref, repo_name=cfg.lakefs_repo)
    except Exception:
        return "unavailable"


def _query_curated_table(
    table_name: str,
    fallback: list[dict[str, Any]],
    branch: str = "main",
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    safe_branch = _sanitize_branch(branch)
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return fallback

    commit_id = get_data_commit_id(settings=cfg, ref=safe_branch)
    cache_key = (safe_branch, table_name, commit_id)
    now = time.monotonic()

    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1]

    s3 = storage.get_lakefs_s3_client(cfg)
    key = f"{safe_branch}/curated/{table_name}/data.parquet"
    if not storage.object_exists(cfg.lakefs_repo, key, client=s3):
        return []

    con = duckdb.connect()
    try:
        storage.configure_duckdb_lakefs(con, cfg)
        s3_uri = f"s3://{cfg.lakefs_repo}/{key}"
        rows = con.sql(f"SELECT * FROM read_parquet('{s3_uri}')").to_arrow_table().to_pylist()
    finally:
        con.close()

    with _cache_lock:
        _cache[cache_key] = (now, rows)
    return rows


def get_hourly_trips(
    branch: str = "main", settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Return hourly trip metrics from lakeFS branch or sample fallback."""
    return _query_curated_table(
        "hourly_trips", SAMPLE_HOURLY_TRIPS, branch=branch, settings=settings
    )


def get_revenue_by_payment_type(
    branch: str = "main", settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Return revenue grouped by payment type from lakeFS branch or sample fallback."""
    return _query_curated_table(
        "revenue_by_payment_type", SAMPLE_REVENUE_BY_PAYMENT, branch=branch, settings=settings
    )


def get_trip_distance_bins(
    branch: str = "main", settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Return trip counts bucketed by distance from lakeFS branch or sample fallback."""
    return _query_curated_table(
        "trip_distance_bins", SAMPLE_DISTANCE_BINS, branch=branch, settings=settings
    )


def get_quality_metrics(
    branch: str = "main", settings: Settings | None = None
) -> dict[str, Any] | None:
    """Fetch curated _quality/metrics.json for a lakeFS branch, or sample metrics."""
    safe_branch = _sanitize_branch(branch)
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return SAMPLE_QUALITY_METRICS

    commit_id = get_data_commit_id(settings=cfg, ref=safe_branch)
    cache_key = (safe_branch, commit_id)
    now = time.monotonic()
    with _cache_lock:
        cached = _metrics_cache.get(cache_key)
        if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1]

    s3 = storage.get_lakefs_s3_client(cfg)
    key = f"{safe_branch}/curated/_quality/metrics.json"
    metrics: dict[str, Any] | None = None
    if storage.object_exists(cfg.lakefs_repo, key, client=s3):
        raw = storage.get_bytes(cfg.lakefs_repo, key, client=s3)
        parsed = json.loads(raw.decode("utf-8"))
        if isinstance(parsed, dict):
            metrics = parsed

    with _cache_lock:
        _metrics_cache[cache_key] = (now, metrics)
    return metrics


def evaluate_metrics_gate(
    metrics: dict[str, Any] | None,
    present_tables: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate gate thresholds against a branch's quality metrics for UI display."""
    if not metrics:
        return {
            "status": "pending",
            "passed": None,
            "failed_rules": [],
            "checks": [],
        }

    rows_raw = int(metrics.get("rows_raw") or 0)
    rows_clean = int(metrics.get("rows_clean") or 0)
    rows_rejected = int(metrics.get("rows_rejected") or 0)
    duplicates = int(metrics.get("duplicate_count") or 0)
    min_fare = metrics.get("min_fare")
    max_dist = metrics.get("max_distance")
    bad_time = int(metrics.get("bad_time_order_count") or 0)

    rejected_ratio = round(rows_rejected / rows_raw, 6) if rows_raw > 0 else 0.0
    duplicate_ratio = round(duplicates / rows_clean, 6) if rows_clean > 0 else 0.0

    required_tables = GATE_THRESHOLDS["required_curated_tables"]
    checks: list[dict[str, Any]] = []
    if present_tables is not None:
        checks.append(
            {
                "name": "required_curated_tables",
                "passed": all(t in present_tables for t in required_tables),
                "value": present_tables,
                "threshold": required_tables,
            }
        )

    checks.extend(
        [
            {
                "name": "max_rejected_ratio",
                "passed": rejected_ratio <= GATE_THRESHOLDS["max_rejected_ratio"],
                "value": rejected_ratio,
                "threshold": GATE_THRESHOLDS["max_rejected_ratio"],
            },
            {
                "name": "max_duplicate_ratio",
                "passed": duplicate_ratio <= GATE_THRESHOLDS["max_duplicate_ratio"],
                "value": duplicate_ratio,
                "threshold": GATE_THRESHOLDS["max_duplicate_ratio"],
            },
            {
                "name": "min_fare_amount",
                "passed": min_fare is not None
                and float(min_fare) >= GATE_THRESHOLDS["min_fare_amount"],
                "value": min_fare,
                "threshold": GATE_THRESHOLDS["min_fare_amount"],
            },
            {
                "name": "max_trip_distance",
                "passed": max_dist is not None
                and float(max_dist) <= GATE_THRESHOLDS["max_trip_distance"],
                "value": max_dist,
                "threshold": GATE_THRESHOLDS["max_trip_distance"],
            },
            {
                "name": "max_bad_time_order_count",
                "passed": bad_time <= GATE_THRESHOLDS["max_bad_time_order_count"],
                "value": bad_time,
                "threshold": GATE_THRESHOLDS["max_bad_time_order_count"],
            },
        ]
    )

    failed_rules = [c["name"] for c in checks if not c["passed"]]
    passed = len(failed_rules) == 0
    return {
        "status": "passed" if passed else "failed",
        "passed": passed,
        "failed_rules": failed_rules,
        "checks": checks,
    }


def get_overview(branch: str = "main", settings: Settings | None = None) -> dict[str, Any]:
    """Return aggregated KPIs, build provenance, quality metrics, and gate status."""
    safe_branch = _sanitize_branch(branch)
    cfg = settings or get_settings()
    lakefs_on = _lakefs_enabled(cfg)

    hourly = get_hourly_trips(branch=safe_branch, settings=cfg)
    revenue = get_revenue_by_payment_type(branch=safe_branch, settings=cfg)
    bins = get_trip_distance_bins(branch=safe_branch, settings=cfg)
    metrics = get_quality_metrics(branch=safe_branch, settings=cfg)

    present_tables = [
        name
        for name, data in (
            ("hourly_trips", hourly),
            ("revenue_by_payment_type", revenue),
            ("trip_distance_bins", bins),
        )
        if len(data) > 0
    ]

    total_trips = sum(int(r.get("trips") or 0) for r in revenue) or sum(
        int(r.get("trips") or 0) for r in hourly
    )
    total_revenue = round(sum(float(r.get("total_revenue") or 0.0) for r in revenue), 2)

    weighted_fare_sum = sum(
        float(r.get("avg_fare") or 0.0) * int(r.get("trips") or 0) for r in hourly
    )
    weighted_dist_sum = sum(
        float(r.get("avg_distance") or 0.0) * int(r.get("trips") or 0) for r in hourly
    )
    hourly_trips_sum = sum(int(r.get("trips") or 0) for r in hourly)
    avg_fare = round(weighted_fare_sum / hourly_trips_sum, 2) if hourly_trips_sum > 0 else 0.0
    avg_distance = round(weighted_dist_sum / hourly_trips_sum, 2) if hourly_trips_sum > 0 else 0.0

    commit_id = get_data_commit_id(settings=cfg, ref=safe_branch)
    main_commit_id = (
        get_data_commit_id(settings=cfg, ref="main") if safe_branch != "main" else commit_id
    )
    gate = evaluate_metrics_gate(metrics, present_tables=present_tables)

    return {
        "branch": safe_branch,
        "mode": "lakefs" if lakefs_on else "sample",
        "pod_name": socket.gethostname(),
        "git_sha": cfg.git_sha,
        "image_tag": cfg.image_tag,
        "built_at": cfg.built_at,
        "lakefs_repo": cfg.lakefs_repo,
        "data_commit_id": commit_id,
        "main_commit_id": main_commit_id,
        "kpis": {
            "total_trips": total_trips,
            "total_revenue": total_revenue,
            "avg_fare": avg_fare,
            "avg_distance": avg_distance,
        },
        "charts": {
            "hourly_trips": hourly,
            "revenue_by_payment_type": revenue,
            "trip_distance_bins": bins,
        },
        "quality_metrics": metrics,
        "gate": gate,
    }


def _summarize_branch(br: Any, cfg: Settings) -> dict[str, Any]:
    commit_id = "unavailable"
    message = ""
    creation_date: int | None = None
    try:
        commit_obj = br.get_commit()
        commit_id = commit_obj.id
        message = getattr(commit_obj, "message", "") or ""
        creation_date = getattr(commit_obj, "creation_date", None)
    except Exception:
        pass

    metrics = None
    try:
        metrics = get_quality_metrics(branch=br.id, settings=cfg)
    except Exception:
        metrics = None

    gate = evaluate_metrics_gate(metrics)
    return {
        "name": br.id,
        "commit_id": commit_id,
        "message": message,
        "creation_date": creation_date,
        "is_main": br.id == "main",
        "quality_metrics": metrics,
        "gate": gate,
    }


def list_branches_summary(
    limit: int = 10, settings: Settings | None = None
) -> dict[str, Any]:
    """List lakeFS branches with commit metadata and quality gate status."""
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return {
            "mode": "sample",
            "repo": cfg.lakefs_repo,
            "main_commit_id": "n/a",
            "branches": [
                {
                    "name": "main",
                    "commit_id": "sample-main",
                    "message": "Sample curated baseline",
                    "creation_date": None,
                    "is_main": True,
                    "quality_metrics": SAMPLE_QUALITY_METRICS,
                    "gate": evaluate_metrics_gate(
                        SAMPLE_QUALITY_METRICS,
                        present_tables=GATE_THRESHOLDS["required_curated_tables"],
                    ),
                }
            ],
        }

    client = lakefs_utils.get_lakefs_client(cfg)
    repo = lakefs_utils._get_repo(repo_name=cfg.lakefs_repo, client=client)[0]

    branches_raw = list(repo.branches())
    # Put 'main' first, then newest branches first (reverse creation/name order).
    main_items = [b for b in branches_raw if b.id == "main"]
    other_items = sorted(
        (b for b in branches_raw if b.id != "main"),
        key=lambda b: b.id,
        reverse=True,
    )
    selected = (main_items + other_items)[:limit]

    with ThreadPoolExecutor(max_workers=4) as pool:
        summaries = list(pool.map(lambda b: _summarize_branch(b, cfg), selected))

    main_commit_id = next(
        (s["commit_id"] for s in summaries if s["is_main"]),
        "unavailable",
    )

    return {
        "mode": "lakefs",
        "repo": cfg.lakefs_repo,
        "main_commit_id": main_commit_id,
        "branches": summaries,
    }
