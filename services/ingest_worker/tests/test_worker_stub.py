"""Unit tests for ingest_worker startup and flush logic."""

from __future__ import annotations

import json
import logging
import sys
import threading
from unittest.mock import MagicMock

from common.logging_setup import get_logger
from ingest_worker.src import worker as worker_mod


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
