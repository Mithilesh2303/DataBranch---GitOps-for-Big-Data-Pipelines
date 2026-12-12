"""Unit tests for ETL cleaning, curation, and quality metrics."""

from __future__ import annotations

from datetime import UTC, datetime

import duckdb

from common.schema import records_to_table
from etl.src.transforms.clean import clean_trips
from etl.src.transforms.curate import build_curated_tables
from etl.src.transforms.quality import compute_quality_metrics


def test_clean_curate_and_quality() -> None:
    """Cleaning filters invalid rows and curate + quality produce expected outputs."""
    valid_row = {
        "tpep_pickup_datetime": datetime(2024, 1, 15, 8, 0, tzinfo=UTC),
        "tpep_dropoff_datetime": datetime(2024, 1, 15, 8, 20, tzinfo=UTC),
        "passenger_count": 1,
        "trip_distance": 2.5,
        "pulocationid": 100,
        "dolocationid": 110,
        "payment_type": 1,
        "fare_amount": 12.0,
        "total_amount": 15.0,
    }
    valid_row_2 = {
        "tpep_pickup_datetime": datetime(2024, 1, 15, 14, 0, tzinfo=UTC),
        "tpep_dropoff_datetime": datetime(2024, 1, 15, 14, 30, tzinfo=UTC),
        "passenger_count": 2,
        "trip_distance": 6.0,
        "pulocationid": 120,
        "dolocationid": 130,
        "payment_type": 2,
        "fare_amount": 22.0,
        "total_amount": 25.0,
    }
    bad_time = {
        **valid_row,
        "tpep_pickup_datetime": datetime(2024, 1, 15, 9, 0, tzinfo=UTC),
        "tpep_dropoff_datetime": datetime(2024, 1, 15, 8, 55, tzinfo=UTC),
    }
    neg_fare = {**valid_row, "fare_amount": -5.0}
    bad_dist = {**valid_row, "trip_distance": 250.0}
    null_pax = {**valid_row, "passenger_count": None}
    bad_year = {
        **valid_row,
        "tpep_pickup_datetime": datetime(1999, 1, 1, 8, 0, tzinfo=UTC),
    }

    arrow_tbl = records_to_table(
        [valid_row, valid_row_2, valid_row, bad_time, neg_fare, bad_dist, null_pax, bad_year]
    )
    con = duckdb.connect()
    try:
        con.register("raw_arrow", arrow_tbl)
        con.execute("CREATE TEMP TABLE raw_trips AS SELECT * FROM raw_arrow")

        clean_result = clean_trips(con)
        assert clean_result.rows_raw == 8
        assert clean_result.rows_clean == 3
        assert clean_result.rejected_by_reason["bad_time_order"] == 1
        assert clean_result.rejected_by_reason["negative_fare"] == 1
        assert clean_result.rejected_by_reason["bad_distance"] == 1
        assert clean_result.rejected_by_reason["null_passenger_count"] == 1
        assert clean_result.rejected_by_reason["bad_timestamp_range"] == 1

        curated = build_curated_tables(con)
        assert set(curated.keys()) == {
            "hourly_trips",
            "revenue_by_payment_type",
            "trip_distance_bins",
        }
        assert curated["hourly_trips"].num_rows == 2
        assert curated["revenue_by_payment_type"].num_rows == 2
        assert curated["trip_distance_bins"].num_rows == 2

        metrics = compute_quality_metrics(con, clean_result)
        assert metrics["rows_raw"] == 8
        assert metrics["rows_clean"] == 3
        assert metrics["min_fare"] == 12.0
        assert metrics["max_distance"] == 6.0
        assert metrics["bad_time_order_count"] == 0
        assert metrics["duplicate_count"] == 1
    finally:
        con.close()
