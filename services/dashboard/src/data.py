"""Data access helpers for the dashboard (sample mode without lakeFS, DuckDB/lakeFS in M3+)."""

from __future__ import annotations

import threading
import time
from typing import Any

import duckdb

from common import lakefs_utils, storage
from common.config import Settings, get_settings

CACHE_TTL_SECONDS = 15.0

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

_cache_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def clear_cache() -> None:
    """Clear the curated-table query cache (useful in tests)."""
    with _cache_lock:
        _cache.clear()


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


def get_data_commit_id(settings: Settings | None = None) -> str:
    """Return current lakeFS main commit ID ('n/a' when lakeFS is not configured)."""
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return "n/a"
    try:
        return lakefs_utils.head_commit_id("main", repo_name=cfg.lakefs_repo)
    except Exception:
        return "unavailable"


def _query_curated_table(
    table_name: str,
    fallback: list[dict[str, Any]],
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    cfg = settings or get_settings()
    if not _lakefs_enabled(cfg):
        return fallback

    commit_id = get_data_commit_id(cfg)
    cache_key = (table_name, commit_id)
    now = time.monotonic()

    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1]

    s3 = storage.get_lakefs_s3_client(cfg)
    key = f"main/curated/{table_name}/data.parquet"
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


def get_hourly_trips(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return hourly trip metrics from lakeFS main or sample fallback."""
    return _query_curated_table("hourly_trips", SAMPLE_HOURLY_TRIPS, settings=settings)


def get_revenue_by_payment_type(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return revenue grouped by payment type from lakeFS main or sample fallback."""
    return _query_curated_table(
        "revenue_by_payment_type", SAMPLE_REVENUE_BY_PAYMENT, settings=settings
    )


def get_trip_distance_bins(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return trip counts bucketed by distance from lakeFS main or sample fallback."""
    return _query_curated_table("trip_distance_bins", SAMPLE_DISTANCE_BINS, settings=settings)
