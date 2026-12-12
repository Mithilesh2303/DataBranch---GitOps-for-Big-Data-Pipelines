"""Canonical NYC TLC yellow taxi trip schema and normalization helpers."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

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

_INT_FIELDS = frozenset({"passenger_count", "pulocationid", "dolocationid", "payment_type"})
_FLOAT_FIELDS = frozenset({"trip_distance", "fare_amount", "total_amount"})
_TS_FIELDS = frozenset({"tpep_pickup_datetime", "tpep_dropoff_datetime"})


def normalize_columns(names: list[str]) -> list[str]:
    """Lowercase and strip whitespace from Parquet column names."""
    return [name.strip().lower() for name in names]


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return True
    return False


def _parse_timestamp(value: Any) -> datetime | None:
    if _is_missing(value):
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        dt = datetime.fromisoformat(text)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return None


def _to_int(value: Any) -> int | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(num) or math.isinf(num)) else num


def row_to_json_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw Parquet row dict to JSON-serializable lowercase fields."""
    out: dict[str, Any] = {}
    for key, val in raw.items():
        norm_key = key.strip().lower()
        if _is_missing(val):
            out[norm_key] = None
        elif isinstance(val, datetime):
            dt = val.replace(tzinfo=UTC) if val.tzinfo is None else val.astimezone(UTC)
            out[norm_key] = dt.isoformat().replace("+00:00", "Z")
        elif isinstance(val, date):
            out[norm_key] = datetime(val.year, val.month, val.day, tzinfo=UTC).isoformat().replace(
                "+00:00", "Z"
            )
        elif isinstance(val, Decimal):
            out[norm_key] = float(val)
        elif isinstance(val, bytes):
            out[norm_key] = val.decode("utf-8", errors="replace")
        else:
            out[norm_key] = val
    return out


def normalize_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Coerce an arbitrary trip row dict into the canonical TRIP_SCHEMA fields."""
    lowered = {k.strip().lower(): v for k, v in raw.items()}
    result: dict[str, Any] = {}
    for col in REQUIRED_COLUMNS:
        val = lowered.get(col)
        if col in _TS_FIELDS:
            result[col] = _parse_timestamp(val)
        elif col in _INT_FIELDS:
            result[col] = _to_int(val)
        elif col in _FLOAT_FIELDS:
            result[col] = _to_float(val)
    return result


def records_to_table(records: list[dict[str, Any]]) -> pa.Table:
    """Convert normalized or raw trip dicts into a PyArrow Table matching TRIP_SCHEMA."""
    if not records:
        return pa.Table.from_pylist([], schema=TRIP_SCHEMA)
    normalized = [normalize_row(row) for row in records]
    return pa.Table.from_pylist(normalized, schema=TRIP_SCHEMA)
