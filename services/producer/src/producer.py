"""Kafka producer replaying NYC TLC yellow taxi Parquet files from MinIO."""

from __future__ import annotations

import json
import logging
import os
import signal
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from confluent_kafka import Producer

from common.config import Settings, get_settings
from common.logging_setup import get_logger, log_event
from common.schema import normalize_columns, row_to_json_dict
from common.storage import get_minio_client, list_keys

DEFAULT_RATE_FILE = Path("/config/rate")
RATE_POLL_INTERVAL_S = 5.0
PROGRESS_INTERVAL_S = 10.0


class TokenBucket:
    """Rate limiter supporting dynamic rate updates."""

    def __init__(
        self,
        rate_per_sec: float,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleeper = sleeper
        self._rate = max(0.0, float(rate_per_sec))
        self._capacity = max(1.0, self._rate)
        self._tokens = self._capacity
        self._last_ts = self._clock()

    @property
    def rate(self) -> float:
        """Current token refill rate per second."""
        return self._rate

    def set_rate(self, rate_per_sec: float) -> None:
        """Update rate limit dynamically while preserving elapsed tokens."""
        self._refill()
        self._rate = max(0.0, float(rate_per_sec))
        self._capacity = max(1.0, self._rate)
        self._tokens = min(self._tokens, self._capacity)

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last_ts)
        self._last_ts = now
        self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)

    def acquire(self, count: float = 1.0) -> None:
        """Wait until `count` tokens are available and consume them."""
        while True:
            self._refill()
            if self._rate <= 0:
                self._sleeper(0.5)
                return
            if self._tokens >= count:
                self._tokens -= count
                return
            needed = (count - self._tokens) / self._rate
            self._sleeper(min(needed, 1.0))


def read_rate_override(path: Path) -> int | None:
    """Read an integer rate override from a mounted ConfigMap file if present."""
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return max(0, value)


def _produce_with_backpressure(
    kafka_producer: Any,
    topic: str,
    payload: bytes,
) -> None:
    while True:
        try:
            kafka_producer.produce(topic, value=payload)
            return
        except BufferError:
            kafka_producer.poll(0.1)


def _apply_loop_offset(row: dict[str, Any], loop_index: int) -> dict[str, Any]:
    """Shift timestamps by loop_index microseconds on replay so looped rows stay distinct."""
    if loop_index <= 0:
        return row
    offset = timedelta(microseconds=loop_index)
    updated = dict(row)
    for col in ("tpep_pickup_datetime", "tpep_dropoff_datetime"):
        val = updated.get(col)
        if isinstance(val, datetime):
            updated[col] = val + offset
    return updated


def stream_parquet_path(
    parquet_path: Path,
    kafka_producer: Any,
    topic: str,
    limiter: TokenBucket,
    logger: logging.Logger,
    rate_file: Path = DEFAULT_RATE_FILE,
    max_rows: int | None = None,
    rows_so_far: int = 0,
    stop_event: threading.Event | None = None,
    loop_index: int = 0,
) -> int:
    """Stream all row groups of a local Parquet file to Kafka with rate limiting."""
    pf = pq.ParquetFile(parquet_path)
    last_rate_check = time.monotonic()
    last_progress = time.monotonic()
    sent = rows_so_far

    for rg_idx in range(pf.num_row_groups):
        if stop_event and stop_event.is_set():
            break
        if max_rows is not None and sent >= max_rows:
            break

        table = pf.read_row_group(rg_idx)
        table = table.rename_columns(normalize_columns(table.column_names))

        for batch in table.to_batches(max_chunksize=1024):
            for row in batch.to_pylist():
                if stop_event and stop_event.is_set():
                    return sent
                if max_rows is not None and sent >= max_rows:
                    return sent

                now = time.monotonic()
                if now - last_rate_check >= RATE_POLL_INTERVAL_S:
                    override = read_rate_override(rate_file)
                    if override is not None and float(override) != limiter.rate:
                        limiter.set_rate(float(override))
                    last_rate_check = now

                limiter.acquire(1.0)
                payload = json.dumps(
                    row_to_json_dict(_apply_loop_offset(row, loop_index)),
                    allow_nan=False,
                ).encode("utf-8")
                _produce_with_backpressure(kafka_producer, topic, payload)
                kafka_producer.poll(0)
                sent += 1

                if now - last_progress >= PROGRESS_INTERVAL_S:
                    log_event(
                        logger,
                        "producer_progress",
                        rows_sent=sent,
                        rate_per_sec=int(limiter.rate),
                        file=parquet_path.name,
                    )
                    last_progress = now

    return sent


def run_producer(
    settings: Settings | None = None,
    loop: bool | None = None,
    max_rows: int | None = None,
    rate_file: Path | None = None,
    stop_event: threading.Event | None = None,
) -> int:
    """Replay Parquet trip objects from MinIO yellow/ into Kafka."""
    cfg = settings or get_settings()
    logger = get_logger("producer")
    should_loop = loop if loop is not None else os.getenv("LOOP", "false").lower() == "true"
    row_limit = max_rows
    if row_limit is None and os.getenv("MAX_ROWS"):
        row_limit = int(os.environ["MAX_ROWS"])
    cfg_rate_file = rate_file or Path(os.getenv("RATE_FILE", str(DEFAULT_RATE_FILE)))
    halt = stop_event or threading.Event()

    initial_rate = read_rate_override(cfg_rate_file)
    effective_rate = initial_rate if initial_rate is not None else cfg.rate_per_sec

    log_event(
        logger,
        "app_started",
        git_sha=cfg.git_sha,
        image_tag=cfg.image_tag,
        topic=cfg.kafka_topic,
        rate_per_sec=effective_rate,
    )

    minio_client = get_minio_client(cfg)
    kafka_producer = Producer(
        {
            "bootstrap.servers": cfg.kafka_bootstrap,
            "linger.ms": 20,
            "batch.size": 65536,
        }
    )
    limiter = TokenBucket(rate_per_sec=float(effective_rate))
    total_sent = 0
    # Continuous LOOP=true pods add a unique microsecond offset per pod restart/loop so
    # rolling updates do not replay identical timestamps into the lake.
    loop_index = ((int(time.time() * 1000) % 900_000) + 1) if should_loop else 0

    try:
        while not halt.is_set():
            keys = [
                k
                for k in list_keys(prefix="yellow/", bucket=cfg.dataset_bucket, client=minio_client)
                if k.endswith(".parquet")
            ]
            if not keys:
                log_event(
                    logger,
                    "producer_waiting_for_dataset",
                    bucket=cfg.dataset_bucket,
                    prefix="yellow/",
                )
                if not should_loop:
                    break
                halt.wait(10.0)
                continue

            for key in keys:
                if halt.is_set():
                    break
                if row_limit is not None and total_sent >= row_limit:
                    break
                with tempfile.NamedTemporaryFile(suffix=".parquet") as tmp:
                    minio_client.download_file(cfg.dataset_bucket, key, tmp.name)
                    total_sent = stream_parquet_path(
                        Path(tmp.name),
                        kafka_producer=kafka_producer,
                        topic=cfg.kafka_topic,
                        limiter=limiter,
                        logger=logger,
                        rate_file=cfg_rate_file,
                        max_rows=row_limit,
                        rows_so_far=total_sent,
                        stop_event=halt,
                        loop_index=loop_index,
                    )

            loop_index += 1

            log_event(
                logger,
                "producer_progress",
                rows_sent=total_sent,
                rate_per_sec=int(limiter.rate),
            )
            if not should_loop or (row_limit is not None and total_sent >= row_limit):
                break
    finally:
        kafka_producer.flush(10.0)

    return total_sent


def main() -> int:
    """Entrypoint installing signal handlers and running the producer."""
    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    run_producer(stop_event=stop_event)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
