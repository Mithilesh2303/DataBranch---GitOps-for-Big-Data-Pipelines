"""Unit tests for ETL CLI runner."""

from __future__ import annotations

import json
import logging
import sys
from unittest.mock import MagicMock

from common import lakefs_utils, storage
from common.logging_setup import get_logger
from etl.src.run_etl import main as etl_main


def test_etl_runner_no_raw_data(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """ETL runner emits etl_started and returns 0 cleanly when main/raw/ is empty."""
    logger = get_logger("etl")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)

    monkeypatch.setattr(lakefs_utils, "ensure_repo", lambda **_kw: "databranch")
    monkeypatch.setattr(lakefs_utils, "commit", lambda *_a, **_kw: "abc123")
    monkeypatch.setattr(storage, "get_lakefs_s3_client", lambda *_a, **_kw: MagicMock())
    monkeypatch.setattr(storage, "list_keys", lambda **_kw: [])
    monkeypatch.setattr(sys, "argv", ["run_etl", "--branch", "test-branch"])

    rc = etl_main()
    assert rc == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert lines[0]["event"] == "etl_started"
    assert lines[0]["branch"] == "test-branch"
