"""Unit tests for ingest_worker M1 stub."""

from __future__ import annotations

import json
import logging
import sys

from common.logging_setup import get_logger
from ingest_worker.src.worker import main as worker_main


def test_worker_stub_logs(capsys) -> None:  # type: ignore[no-untyped-def]
    """Worker stub emits worker_started JSON log."""
    logger = get_logger("ingest_worker")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)
    worker_main()
    out = capsys.readouterr().out.strip()
    record = json.loads(out)
    assert record["event"] == "worker_started"
    assert record["service"] == "ingest_worker"
