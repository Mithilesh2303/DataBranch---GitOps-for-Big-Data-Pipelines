"""Unit tests for ingest_worker startup, rebalance flush, and flush logic."""

from __future__ import annotations

import json
import logging
import sys
import threading
from datetime import UTC, datetime
from unittest.mock import MagicMock

from common.logging_setup import get_logger
from ingest_worker.src import worker as worker_mod
from ingest_worker.src.buffer import RowBuffer


def test_worker_startup_log(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """Worker emits worker_started JSON log."""
    logger = get_logger("ingest_worker")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)

    stop_event = threading.Event()
    stop_event.set()
    monkeypatch.setattr(worker_mod, "Consumer", lambda _conf: MagicMock())
    monkeypatch.setattr(worker_mod, "get_lakefs_s3_client", lambda _cfg: MagicMock())

    worker_mod.run_worker(stop_event=stop_event)
    out = capsys.readouterr().out.strip().splitlines()[0]
    record = json.loads(out)
    assert record["event"] == "worker_started"
    assert record["service"] == "ingest_worker"


def test_worker_on_revoke_flushes_before_rebalance(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Partition revocation triggers flush_buffer and offset commit to avoid duplicates."""
    fake_consumer = MagicMock()
    fake_consumer.assignment.return_value = [MagicMock(partition=0, offset=10)]
    fake_consumer.position.return_value = []
    captured: dict[str, object] = {}

    def _subscribe(_topics, on_revoke=None):  # type: ignore[no-untyped-def]
        captured["on_revoke"] = on_revoke

    fake_consumer.subscribe.side_effect = _subscribe
    fake_msg = MagicMock()
    fake_msg.error.return_value = None
    fake_msg.value.return_value = json.dumps(
        {
            "tpep_pickup_datetime": datetime(2024, 1, 1, 10, 0, tzinfo=UTC).isoformat(),
            "tpep_dropoff_datetime": datetime(2024, 1, 1, 10, 10, tzinfo=UTC).isoformat(),
            "passenger_count": 1,
            "trip_distance": 1.5,
            "pulocationid": 100,
            "dolocationid": 101,
            "payment_type": 1,
            "fare_amount": 10.0,
            "total_amount": 12.0,
        }
    ).encode("utf-8")

    stop_event = threading.Event()
    polls = [0]

    def _poll(timeout=1.0):  # type: ignore[no-untyped-def]
        _ = timeout
        polls[0] += 1
        if polls[0] == 1:
            return fake_msg
        # Simulate Kafka rebalance revoking partitions before stopping
        on_revoke = captured["on_revoke"]
        assert callable(on_revoke)
        on_revoke(fake_consumer, [])
        stop_event.set()
        return None

    fake_consumer.poll.side_effect = _poll
    put_mock = MagicMock()
    monkeypatch.setattr(worker_mod, "Consumer", lambda _conf: fake_consumer)
    monkeypatch.setattr(worker_mod, "get_lakefs_s3_client", lambda _cfg: MagicMock())
    monkeypatch.setattr(worker_mod, "put_parquet", put_mock)
    monkeypatch.setattr(worker_mod, "RowBuffer", lambda **_kw: RowBuffer(flush_rows=50000))

    worker_mod.run_worker(stop_event=stop_event)
    assert put_mock.call_count == 1
    assert fake_consumer.commit.call_count == 1
