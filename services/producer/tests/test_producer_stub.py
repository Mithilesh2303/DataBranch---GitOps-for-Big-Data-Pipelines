"""Unit tests for common logging, config, schema, and producer service."""

from __future__ import annotations

import json
import logging
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow as pa
import pyarrow.parquet as pq

from common.config import get_settings
from common.logging_setup import get_logger, log_event
from common.schema import REQUIRED_COLUMNS, normalize_columns, records_to_table, row_to_json_dict
from producer.src import producer as producer_mod
from producer.src.producer import TokenBucket, read_rate_override, stream_parquet_path


def test_settings_defaults() -> None:
    """Settings load expected spec defaults."""
    settings = get_settings()
    assert settings.kafka_topic == "trips"
    assert settings.kafka_group == "ingest"
    assert settings.lakefs_repo == "databranch"
    assert settings.rate_per_sec == 200


def test_structured_json_logging(capsys) -> None:  # type: ignore[no-untyped-def]
    """log_event emits valid single-line JSON with required fields."""
    logger = get_logger("test_svc")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)

    log_event(logger, "test_event", rows=42)
    out = capsys.readouterr().out.strip()
    record = json.loads(out)
    assert record["service"] == "test_svc"
    assert record["level"] == "INFO"
    assert record["event"] == "test_event"
    assert record["rows"] == 42
    assert "timestamp" in record
    assert "pod" in record


def test_schema_normalize_and_records_to_table() -> None:
    """Schema normalization handles mixed casing, floats, NaN, and timestamps."""
    assert normalize_columns([" Airport_fee ", "FARE_AMOUNT"]) == [
        "airport_fee",
        "fare_amount",
    ]
    assert "fare_amount" in REQUIRED_COLUMNS

    dt1 = datetime(2024, 1, 15, 8, 30, 0, tzinfo=UTC)
    dt2 = datetime(2024, 1, 15, 8, 45, 0, tzinfo=UTC)
    json_row = row_to_json_dict(
        {
            "tpep_pickup_datetime": dt1,
            "tpep_dropoff_datetime": dt2,
            "passenger_count": 2.0,
            "trip_distance": 3.5,
            "PULocationID": 100,
            "DOLocationID": 200,
            "payment_type": 1,
            "fare_amount": 14.0,
            "total_amount": 18.5,
            "Airport_fee": float("nan"),
        }
    )
    assert json_row["pulocationid"] == 100
    assert json_row["airport_fee"] is None
    assert json_row["tpep_pickup_datetime"].endswith("Z")
    assert not math.isnan(json_row["fare_amount"])

    table = records_to_table([json_row])
    assert table.num_rows == 1
    assert table.column("passenger_count").to_pylist() == [2]
    assert table.column("pulocationid").to_pylist() == [100]


def test_token_bucket_rate_update() -> None:
    """TokenBucket tracks rate updates and sleeps only when depleted."""
    now = [0.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    bucket = TokenBucket(rate_per_sec=10.0, clock=fake_clock, sleeper=fake_sleep)
    for _ in range(10):
        bucket.acquire(1.0)
    assert sleeps == []

    bucket.acquire(1.0)
    assert len(sleeps) == 1
    bucket.set_rate(50.0)
    assert bucket.rate == 50.0


def test_read_rate_override(tmp_path: Path) -> None:
    """Rate override reader handles missing, invalid, and valid integer files."""
    rate_file = tmp_path / "rate"
    assert read_rate_override(rate_file) is None

    rate_file.write_text("not-a-number", encoding="utf-8")
    assert read_rate_override(rate_file) is None

    rate_file.write_text("1500\n", encoding="utf-8")
    assert read_rate_override(rate_file) == 1500


def test_stream_parquet_path(tmp_path: Path) -> None:
    """stream_parquet_path converts Parquet rows to JSON and respects max_rows."""
    pq_file = tmp_path / "sample.parquet"
    table = pa.table(
        {
            "tpep_pickup_datetime": [
                datetime(2024, 1, 1, 10, 0, tzinfo=UTC),
                datetime(2024, 1, 1, 11, 0, tzinfo=UTC),
                datetime(2024, 1, 1, 12, 0, tzinfo=UTC),
            ],
            "tpep_dropoff_datetime": [
                datetime(2024, 1, 1, 10, 15, tzinfo=UTC),
                datetime(2024, 1, 1, 11, 15, tzinfo=UTC),
                datetime(2024, 1, 1, 12, 15, tzinfo=UTC),
            ],
            "passenger_count": [1.0, 2.0, 1.0],
            "trip_distance": [1.2, 2.4, 3.6],
            "PULocationID": [10, 20, 30],
            "DOLocationID": [11, 21, 31],
            "payment_type": [1, 2, 1],
            "fare_amount": [10.0, 15.0, 20.0],
            "total_amount": [12.0, 17.5, 23.0],
        }
    )
    pq.write_table(table, pq_file)

    fake_producer = MagicMock()
    bucket = TokenBucket(rate_per_sec=100000.0)
    logger = get_logger("producer_test")
    sent = stream_parquet_path(
        pq_file,
        kafka_producer=fake_producer,
        topic="trips",
        limiter=bucket,
        logger=logger,
        max_rows=2,
    )
    assert sent == 2
    assert fake_producer.produce.call_count == 2


def test_producer_startup_log(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """Producer emits app_started JSON log when run with no dataset objects."""
    logger = get_logger("producer")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)

    monkeypatch.setattr(producer_mod, "get_minio_client", lambda _cfg: MagicMock())
    monkeypatch.setattr(producer_mod, "list_keys", lambda **_kwargs: [])
    monkeypatch.setattr(producer_mod, "Producer", lambda _conf: MagicMock())
    monkeypatch.setenv("LOOP", "false")

    producer_mod.run_producer(loop=False)
    out = capsys.readouterr().out.strip().splitlines()[0]
    record = json.loads(out)
    assert record["event"] == "app_started"
    assert record["service"] == "producer"
