"""Unit tests for ETL CLI runner and exit codes."""

from __future__ import annotations

import json
import logging
import sys
from unittest.mock import MagicMock

from common import lakefs_utils, storage
from common.logging_setup import get_logger
from etl.src import run_etl as run_etl_mod
from etl.src.run_etl import main as etl_main


def test_etl_runner_no_raw_data(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    """ETL runner emits etl_started and returns 0 cleanly when main/raw/ is empty."""
    logger = get_logger("etl")
    for handler in logger.handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stdout)

    monkeypatch.setattr(lakefs_utils, "ensure_repo", lambda **_kw: "databranch")
    monkeypatch.setattr(lakefs_utils, "commit", lambda *_a, **_kw: "abc123")
    monkeypatch.setattr(lakefs_utils, "list_branches", lambda **_kw: ["main"])
    monkeypatch.setattr(storage, "get_lakefs_s3_client", lambda *_a, **_kw: MagicMock())
    monkeypatch.setattr(storage, "list_keys", lambda **_kw: [])
    monkeypatch.setattr(sys, "argv", ["run_etl", "--branch", "test-branch"])

    rc = etl_main()
    assert rc == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert lines[0]["event"] == "etl_started"
    assert lines[0]["branch"] == "test-branch"


def test_etl_runner_returns_2_on_gate_failure(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """ETL runner exits with code 2 and leaves branch unmerged when gate fails."""
    monkeypatch.setattr(lakefs_utils, "ensure_repo", lambda **_kw: "databranch")
    monkeypatch.setattr(lakefs_utils, "commit", lambda *_a, **_kw: "abc123")
    monkeypatch.setattr(lakefs_utils, "list_branches", lambda **_kw: ["main"])
    merge_mock = MagicMock()
    monkeypatch.setattr(lakefs_utils, "merge", merge_mock)
    monkeypatch.setattr(storage, "get_lakefs_s3_client", lambda *_a, **_kw: MagicMock())
    monkeypatch.setattr(storage, "list_keys", lambda **_kw: ["main/raw/part-1.parquet"])
    monkeypatch.setattr(run_etl_mod, "_fetch_main_baseline", lambda *_a, **_kw: None)

    failed_report = {
        "passed": False,
        "failed_rules": ["min_fare_amount"],
        "checks": [{"name": "min_fare_amount", "passed": False, "value": -5.0, "threshold": 0}],
        "branch": "bad-branch",
        "metrics": {"rows_raw": 10, "rows_clean": 10},
    }
    monkeypatch.setattr(
        run_etl_mod,
        "_run_etl_attempt",
        lambda *_a, **_kw: (failed_report, failed_report["metrics"]),
    )

    report_file = tmp_path / "gate-report.json"
    rc = run_etl_mod.run_etl(
        branch="bad-branch",
        merge_if_pass=True,
        report_path=str(report_file),
    )
    assert rc == 2
    assert merge_mock.call_count == 0
    saved = json.loads(report_file.read_text(encoding="utf-8"))
    assert saved["passed"] is False
    assert saved["failed_rules"] == ["min_fare_amount"]
