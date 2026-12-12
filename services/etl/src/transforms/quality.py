"""Independent quality metrics computed from the cleaned relation."""

from __future__ import annotations

from typing import Any

import duckdb

from etl.src.transforms.clean import CleanResult


def compute_quality_metrics(
    con: duckdb.DuckDBPyConnection,
    clean_result: CleanResult,
    clean_relation: str = "clean_trips",
) -> dict[str, Any]:
    """Compute independent quality metrics over clean_trips for gate evaluation."""
    sql = f"""
        SELECT
            COUNT(*)::BIGINT AS rows_clean,
            MIN(fare_amount)::DOUBLE AS min_fare,
            MAX(trip_distance)::DOUBLE AS max_distance,
            COUNT(*) FILTER (
                WHERE tpep_pickup_datetime IS NULL
                   OR tpep_dropoff_datetime IS NULL
                   OR tpep_pickup_datetime >= tpep_dropoff_datetime
            )::BIGINT AS bad_time_order_count,
            (
                COUNT(*) - COUNT(DISTINCT (
                    tpep_pickup_datetime,
                    tpep_dropoff_datetime,
                    pulocationid,
                    dolocationid,
                    fare_amount,
                    total_amount
                ))
            )::BIGINT AS duplicate_count
        FROM {clean_relation}
    """
    row = con.execute(sql).fetchall()[0]
    rows_clean = int(row[0])
    rows_rejected = max(0, clean_result.rows_raw - rows_clean)

    return {
        "rows_raw": clean_result.rows_raw,
        "rows_clean": rows_clean,
        "rows_rejected": rows_rejected,
        "rejected_by_reason": clean_result.rejected_by_reason,
        "min_fare": float(row[1]) if row[1] is not None else None,
        "max_distance": float(row[2]) if row[2] is not None else None,
        "bad_time_order_count": int(row[3]),
        "duplicate_count": int(row[4]),
    }
