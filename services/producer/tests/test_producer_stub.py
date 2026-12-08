"""Unit tests for common logging, config, schema, and service stubs."""

from __future__ import annotations

import json
import logging

from common.config import get_settings
from common.logging_setup import get_logger, log_event
from common.schema import REQUIRED_COLUMNS, normalize_columns
from producer.src.producer import main as producer_main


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
    # Ensure StreamHandler writes to current stdout captured by capsys
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            import sys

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


def test_schema_normalize_columns() -> None:
    """Column normalization lowercases and strips names."""
    assert normalize_columns([" Airport_fee ", "FARE_AMOUNT"]) == [
        "airport_fee",
        "fare_amount",
    ]
    assert "fare_amount" in REQUIRED_COLUMNS


def test_producer_stub_logs(capsys) -> None:  # type: ignore[no-untyped-def]
    """Producer stub emits app_started JSON log."""
    logger = get_logger("producer")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            import sys

            handler.setStream(sys.stdout)
    producer_main()
    out = capsys.readouterr().out.strip()
    record = json.loads(out)
    assert record["event"] == "app_started"
    assert record["service"] == "producer"
