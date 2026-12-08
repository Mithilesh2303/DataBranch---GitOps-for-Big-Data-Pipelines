"""Unit tests for ETL M1 stub."""

from __future__ import annotations

import json
import logging
import sys

from common.logging_setup import get_logger
from etl.src.run_etl import main as etl_main


def test_etl_stub_logs(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """ETL stub emits etl_started JSON log and returns 0."""
    logger = get_logger("etl")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)
    monkeypatch.setattr(sys, "argv", ["run_etl", "--branch", "test-branch"])
    rc = etl_main()
    assert rc == 0
    out = capsys.readouterr().out.strip()
    record = json.loads(out)
    assert record["event"] == "etl_started"
    assert record["branch"] == "test-branch"
