"""Canonical NYC TLC yellow taxi trip schema stub (expanded in M3)."""

from __future__ import annotations

import pyarrow as pa

REQUIRED_COLUMNS: tuple[str, ...] = (
    "tpep_pickup_datetime",
    "tpep_dropoff_datetime",
    "passenger_count",
    "trip_distance",
    "pulocationid",
    "dolocationid",
    "payment_type",
    "fare_amount",
    "total_amount",
)

TRIP_SCHEMA = pa.schema(
    [
        pa.field("tpep_pickup_datetime", pa.timestamp("us", tz="UTC")),
        pa.field("tpep_dropoff_datetime", pa.timestamp("us", tz="UTC")),
        pa.field("passenger_count", pa.int64()),
        pa.field("trip_distance", pa.float64()),
        pa.field("pulocationid", pa.int64()),
        pa.field("dolocationid", pa.int64()),
        pa.field("payment_type", pa.int64()),
        pa.field("fare_amount", pa.float64()),
        pa.field("total_amount", pa.float64()),
    ]
)


def normalize_columns(names: list[str]) -> list[str]:
    """Lowercase and strip whitespace from Parquet column names."""
    return [name.strip().lower() for name in names]
