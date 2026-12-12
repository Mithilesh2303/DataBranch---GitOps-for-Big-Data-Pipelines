"""Quality gate rule loading and evaluation for DataBranch ETL."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import yaml

DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "rules.yaml"

EXPECTED_CURATED_SCHEMAS: dict[str, tuple[str, ...]] = {
    "hourly_trips": ("pickup_hour", "trips", "avg_fare", "avg_distance"),
    "revenue_by_payment_type": ("payment_type", "trips", "total_revenue"),
    "trip_distance_bins": ("bin_label", "trips"),
}


def load_rules(rules_path: str | Path | None = None) -> dict[str, Any]:
    """Load gate thresholds from YAML file, falling back to bundled rules.yaml."""
    candidate = Path(rules_path) if rules_path else DEFAULT_RULES_PATH
    if not candidate.exists():
        candidate = DEFAULT_RULES_PATH
    with candidate.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid gate rules YAML in {candidate}")
    return data


def _check_required_tables(
    curated_tables: dict[str, pa.Table],
    required: list[str],
) -> dict[str, Any]:
    present = [
        name
        for name in required
        if name in curated_tables and curated_tables[name].num_rows > 0
    ]
    passed = len(present) == len(required)
    return {
        "name": "required_curated_tables",
        "passed": passed,
        "value": present,
        "threshold": required,
    }


def _check_curated_schemas(
    curated_tables: dict[str, pa.Table],
    required: list[str],
) -> dict[str, Any]:
    mismatches: dict[str, list[str]] = {}
    for name in required:
        expected = EXPECTED_CURATED_SCHEMAS.get(name)
        if expected is None or name not in curated_tables:
            mismatches[name] = []
            continue
        actual = tuple(curated_tables[name].column_names)
        if actual != expected:
            mismatches[name] = list(actual)
    return {
        "name": "curated_schemas",
        "passed": len(mismatches) == 0,
        "value": "ok" if not mismatches else mismatches,
        "threshold": {k: list(v) for k, v in EXPECTED_CURATED_SCHEMAS.items()},
    }


def _check_rejected_ratio(metrics: dict[str, Any], max_ratio: float) -> dict[str, Any]:
    rows_raw = int(metrics.get("rows_raw") or 0)
    rows_rejected = int(metrics.get("rows_rejected") or 0)
    ratio = round(rows_rejected / rows_raw, 6) if rows_raw > 0 else 0.0
    return {
        "name": "max_rejected_ratio",
        "passed": ratio <= max_ratio,
        "value": ratio,
        "threshold": max_ratio,
    }


def _check_duplicate_ratio(metrics: dict[str, Any], max_ratio: float) -> dict[str, Any]:
    rows_clean = int(metrics.get("rows_clean") or 0)
    duplicates = int(metrics.get("duplicate_count") or 0)
    ratio = round(duplicates / rows_clean, 6) if rows_clean > 0 else 0.0
    return {
        "name": "max_duplicate_ratio",
        "passed": ratio <= max_ratio,
        "value": ratio,
        "threshold": max_ratio,
    }


def _check_min_fare(metrics: dict[str, Any], min_fare_threshold: float) -> dict[str, Any]:
    min_fare = metrics.get("min_fare")
    passed = min_fare is not None and float(min_fare) >= min_fare_threshold
    return {
        "name": "min_fare_amount",
        "passed": passed,
        "value": min_fare,
        "threshold": min_fare_threshold,
    }


def _check_max_distance(metrics: dict[str, Any], max_dist_threshold: float) -> dict[str, Any]:
    max_dist = metrics.get("max_distance")
    passed = max_dist is not None and float(max_dist) <= max_dist_threshold
    return {
        "name": "max_trip_distance",
        "passed": passed,
        "value": max_dist,
        "threshold": max_dist_threshold,
    }


def _check_bad_time_order(metrics: dict[str, Any], max_count: int) -> dict[str, Any]:
    bad_count = int(metrics.get("bad_time_order_count") or 0)
    return {
        "name": "max_bad_time_order_count",
        "passed": bad_count <= max_count,
        "value": bad_count,
        "threshold": max_count,
    }


def _table_trip_total(table: pa.Table) -> int:
    if "trips" in table.column_names:
        return sum(int(x or 0) for x in table.column("trips").to_pylist())
    return table.num_rows


def _check_table_shrink_ratio(
    curated_tables: dict[str, pa.Table],
    main_baseline: dict[str, int] | None,
    max_shrink_ratio: float,
) -> dict[str, Any]:
    if not main_baseline:
        return {
            "name": "max_table_shrink_ratio",
            "passed": True,
            "value": 0.0,
            "threshold": max_shrink_ratio,
            "skipped": True,
        }

    worst_shrink = 0.0
    for name, prev_count in main_baseline.items():
        if prev_count <= 0:
            continue
        curr_count = _table_trip_total(curated_tables[name]) if name in curated_tables else 0
        shrink = max(0.0, (prev_count - curr_count) / prev_count)
        if shrink > worst_shrink:
            worst_shrink = shrink

    worst_shrink = round(worst_shrink, 6)
    return {
        "name": "max_table_shrink_ratio",
        "passed": worst_shrink <= max_shrink_ratio,
        "value": worst_shrink,
        "threshold": max_shrink_ratio,
    }


def evaluate_gate(
    curated_tables: dict[str, pa.Table],
    metrics: dict[str, Any],
    rules: dict[str, Any],
    main_baseline: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Evaluate all data quality gate checks and return a structured report."""
    required = list(rules.get("required_curated_tables", list(EXPECTED_CURATED_SCHEMAS)))
    checks = [
        _check_required_tables(curated_tables, required),
        _check_curated_schemas(curated_tables, required),
        _check_rejected_ratio(metrics, float(rules.get("max_rejected_ratio", 0.05))),
        _check_duplicate_ratio(metrics, float(rules.get("max_duplicate_ratio", 0.01))),
        _check_min_fare(metrics, float(rules.get("min_fare_amount", 0))),
        _check_max_distance(metrics, float(rules.get("max_trip_distance", 200))),
        _check_bad_time_order(metrics, int(rules.get("max_bad_time_order_count", 0))),
        _check_table_shrink_ratio(
            curated_tables,
            main_baseline,
            float(rules.get("max_table_shrink_ratio", 0.20)),
        ),
    ]
    failed_rules = [c["name"] for c in checks if not c["passed"]]
    return {
        "passed": len(failed_rules) == 0,
        "failed_rules": failed_rules,
        "checks": checks,
    }
