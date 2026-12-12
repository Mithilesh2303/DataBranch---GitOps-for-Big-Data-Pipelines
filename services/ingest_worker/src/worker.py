"""Kafka consumer worker batching trip events to lakeFS raw Parquet objects."""

from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from confluent_kafka import Consumer, KafkaError

from common.config import Settings, get_settings
from common.logging_setup import get_logger, log_event
from common.schema import records_to_table
from common.storage import get_lakefs_s3_client, put_parquet
from ingest_worker.src.buffer import RowBuffer


def compute_partition_lag(consumer: Any) -> dict[str, int]:
    """Compute per-partition lag (high watermark minus current position)."""
    assignment = consumer.assignment()
    if not assignment:
        return {}
    positions = consumer.position(assignment)
    lag: dict[str, int] = {}
    for tp in positions:
        try:
            _low, high = consumer.get_watermark_offsets(tp, timeout=2.0, cached=False)
        except Exception:
            continue
        pos = max(0, tp.offset)
        lag[str(tp.partition)] = max(0, high - pos)
    return lag


def flush_buffer(
    buffer: RowBuffer,
    consumer: Any,
    s3_client: Any,
    bucket: str,
    logger: logging.Logger,
    branch: str = "main",
) -> str | None:
    """Write buffered rows as Parquet to lakeFS S3 gateway, then commit Kafka offsets."""
    rows = buffer.drain()
    if not rows:
        return None

    table = records_to_table(rows)
    dt_str = datetime.now(UTC).strftime("%Y-%m-%d")
    rel_key = f"raw/dt={dt_str}/part-{uuid.uuid4().hex}.parquet"
    put_parquet(table, bucket=bucket, key=f"{branch}/{rel_key}", client=s3_client)
    if consumer.assignment():
        consumer.commit(asynchronous=False)

    lag = compute_partition_lag(consumer)
    log_event(logger, "batch_flushed", rows=len(rows), lag=lag, key=rel_key)
    return rel_key


def run_worker(
    settings: Settings | None = None,
    stop_event: threading.Event | None = None,
    max_messages: int | None = None,
    idle_timeout: float | None = None,
) -> int:
    """Consume Kafka trip events and flush Parquet files to lakeFS main."""
    cfg = settings or get_settings()
    logger = get_logger("ingest_worker")
    halt = stop_event or threading.Event()

    msg_limit = max_messages
    if msg_limit is None and os.getenv("MAX_MESSAGES"):
        msg_limit = int(os.environ["MAX_MESSAGES"])

    log_event(
        logger,
        "worker_started",
        git_sha=cfg.git_sha,
        image_tag=cfg.image_tag,
        topic=cfg.kafka_topic,
        group=cfg.kafka_group,
    )

    s3_client = get_lakefs_s3_client(cfg)
    buffer = RowBuffer(flush_rows=cfg.flush_rows, flush_seconds=float(cfg.flush_seconds))

    def _on_revoke(_consumer: Any, _partitions: Any) -> None:
        if len(buffer) > 0:
            flush_buffer(buffer, consumer, s3_client, cfg.lakefs_repo, logger)

    consumer = Consumer(
        {
            "bootstrap.servers": cfg.kafka_bootstrap,
            "group.id": cfg.kafka_group,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe([cfg.kafka_topic], on_revoke=_on_revoke)

    consumed = 0
    last_msg_at = time.monotonic()

    try:
        while not halt.is_set():
            if msg_limit is not None and consumed >= msg_limit:
                break

            msg = consumer.poll(timeout=1.0)
            if msg is None:
                if buffer.should_flush():
                    flush_buffer(buffer, consumer, s3_client, cfg.lakefs_repo, logger)
                if idle_timeout is not None and (time.monotonic() - last_msg_at) >= idle_timeout:
                    break
                continue

            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    if buffer.should_flush():
                        flush_buffer(buffer, consumer, s3_client, cfg.lakefs_repo, logger)
                    continue
                log_event(logger, "kafka_error", level=logging.ERROR, error=str(msg.error()))
                continue

            try:
                row = json.loads(msg.value().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                log_event(logger, "decode_error", level=logging.WARNING, error=str(exc))
                continue

            buffer.add(row)
            consumed += 1
            last_msg_at = time.monotonic()

            if buffer.should_flush():
                flush_buffer(buffer, consumer, s3_client, cfg.lakefs_repo, logger)
    finally:
        if len(buffer) > 0:
            flush_buffer(buffer, consumer, s3_client, cfg.lakefs_repo, logger)
        consumer.close()

    return consumed


def main() -> int:
    """Entrypoint installing SIGTERM/SIGINT handlers and running the worker."""
    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    run_worker(stop_event=stop_event)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
