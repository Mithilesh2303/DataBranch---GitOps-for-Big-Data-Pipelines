"""Curated analytics table builders over cleaned trip data in DuckDB."""

from __future__ import annotations

import duckdb
import pyarrow as pa


def build_curated_tables(
    con: duckdb.DuckDBPyConnection,
    clean_relation: str = "clean_trips",
) -> dict[str, pa.Table]:
    """Compute the three curated Parquet tables from clean_trips."""
    hourly_sql = f"""
        SELECT
            CAST(EXTRACT(HOUR FROM tpep_pickup_datetime) AS INTEGER) AS pickup_hour,
            CAST(COUNT(*) AS BIGINT) AS trips,
            ROUND(AVG(fare_amount), 2)::DOUBLE AS avg_fare,
            ROUND(AVG(trip_distance), 2)::DOUBLE AS avg_distance
        FROM {clean_relation}
        GROUP BY 1
        ORDER BY 1
    """

    payment_sql = f"""
        SELECT
            CASE payment_type
                WHEN 1 THEN 'Credit Card'
                WHEN 2 THEN 'Cash'
                WHEN 3 THEN 'No Charge'
                WHEN 4 THEN 'Dispute'
                WHEN 5 THEN 'Unknown'
                WHEN 6 THEN 'Voided Trip'
                ELSE 'Other (' || COALESCE(CAST(payment_type AS VARCHAR), 'null') || ')'
            END AS payment_type,
            CAST(COUNT(*) AS BIGINT) AS trips,
            ROUND(SUM(COALESCE(total_amount, 0.0)), 2)::DOUBLE AS total_revenue
        FROM {clean_relation}
        GROUP BY payment_type
        ORDER BY total_revenue DESC, 1
    """

    bins_sql = f"""
        SELECT
            bin_label,
            CAST(COUNT(*) AS BIGINT) AS trips
        FROM (
            SELECT
                CASE
                    WHEN trip_distance < 1.0 THEN '0-1 mi'
                    WHEN trip_distance < 3.0 THEN '1-3 mi'
                    WHEN trip_distance < 5.0 THEN '3-5 mi'
                    WHEN trip_distance < 10.0 THEN '5-10 mi'
                    ELSE '10+ mi'
                END AS bin_label,
                CASE
                    WHEN trip_distance < 1.0 THEN 1
                    WHEN trip_distance < 3.0 THEN 2
                    WHEN trip_distance < 5.0 THEN 3
                    WHEN trip_distance < 10.0 THEN 4
                    ELSE 5
                END AS sort_order
            FROM {clean_relation}
        ) t
        GROUP BY bin_label, sort_order
        ORDER BY sort_order
    """

    return {
        "hourly_trips": con.sql(hourly_sql).to_arrow_table(),
        "revenue_by_payment_type": con.sql(payment_sql).to_arrow_table(),
        "trip_distance_bins": con.sql(bins_sql).to_arrow_table(),
    }
