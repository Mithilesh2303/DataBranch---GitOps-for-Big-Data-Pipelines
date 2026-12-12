"""Cleaning rules applied to raw trip rows in DuckDB."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import duckdb

MIN_VALID_YEAR = 2009


@dataclass(frozen=True)
class CleanResult:
    """Summary counts produced by cleaning raw trip records."""

    rows_raw: int
    rows_clean: int
    rejected_by_reason: dict[str, int]


def clean_trips(
    con: duckdb.DuckDBPyConnection,
    source_relation: str = "raw_trips",
    target_table: str = "clean_trips",
    max_year: int | None = None,
) -> CleanResult:
    """Apply cleaning predicates, count rejects per reason, and materialize clean rows."""
    upper_year = max_year or (datetime.now(UTC).year + 1)

    stats_sql = f"""
        SELECT
            COUNT(*)::BIGINT AS rows_raw,
            COUNT(*) FILTER (
                WHERE tpep_pickup_datetime IS NULL
                   OR tpep_dropoff_datetime IS NULL
                   OR tpep_pickup_datetime >= tpep_dropoff_datetime
            )::BIGINT AS bad_time_order,
            COUNT(*) FILTER (
                WHERE fare_amount IS NULL OR fare_amount < 0
            )::BIGINT AS negative_fare,
            COUNT(*) FILTER (
                WHERE trip_distance IS NULL OR trip_distance <= 0 OR trip_distance > 200
            )::BIGINT AS bad_distance,
            COUNT(*) FILTER (
                WHERE passenger_count IS NULL
            )::BIGINT AS null_passenger_count,
            COUNT(*) FILTER (
                WHERE tpep_pickup_datetime IS NOT NULL
                  AND tpep_dropoff_datetime IS NOT NULL
                  AND (
                      EXTRACT(YEAR FROM tpep_pickup_datetime) < {MIN_VALID_YEAR}
                      OR EXTRACT(YEAR FROM tpep_pickup_datetime) > {upper_year}
                      OR EXTRACT(YEAR FROM tpep_dropoff_datetime) < {MIN_VALID_YEAR}
                      OR EXTRACT(YEAR FROM tpep_dropoff_datetime) > {upper_year}
                  )
            )::BIGINT AS bad_timestamp_range
        FROM {source_relation}
    """
    row = con.execute(stats_sql).fetchall()[0]
    rows_raw = int(row[0])
    rejected_by_reason = {
        "bad_time_order": int(row[1]),
        "negative_fare": int(row[2]),
        "bad_distance": int(row[3]),
        "null_passenger_count": int(row[4]),
        "bad_timestamp_range": int(row[5]),
    }

    clean_sql = f"""
        CREATE OR REPLACE TEMP TABLE {target_table} AS
        SELECT *
        FROM {source_relation}
        WHERE tpep_pickup_datetime IS NOT NULL
          AND tpep_dropoff_datetime IS NOT NULL
          AND tpep_pickup_datetime < tpep_dropoff_datetime
          AND fare_amount IS NOT NULL
          AND fare_amount >= 0
          AND trip_distance IS NOT NULL
          AND trip_distance > 0
          AND trip_distance <= 200
          AND passenger_count IS NOT NULL
          AND EXTRACT(YEAR FROM tpep_pickup_datetime) BETWEEN {MIN_VALID_YEAR} AND {upper_year}
          AND EXTRACT(YEAR FROM tpep_dropoff_datetime) BETWEEN {MIN_VALID_YEAR} AND {upper_year}
    """
    con.execute(clean_sql)

    clean_count_row = con.execute(f"SELECT COUNT(*)::BIGINT FROM {target_table}").fetchall()
    rows_clean = int(clean_count_row[0][0]) if clean_count_row else 0

    return CleanResult(
        rows_raw=rows_raw,
        rows_clean=rows_clean,
        rejected_by_reason=rejected_by_reason,
    )
