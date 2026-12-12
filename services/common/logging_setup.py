"""Structured JSON logging utilities for DataBranch services."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON objects for stdout ingestion."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service
        self.pod = os.getenv("HOSTNAME", "local")

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a log record into a single-line JSON string."""
        ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        payload: dict[str, Any] = {
            "timestamp": ts,
            "service": self.service,
            "level": record.levelname,
            "event": getattr(record, "event", record.getMessage()),
            "pod": self.pod,
        }
        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def get_logger(service: str, level: int = logging.INFO) -> logging.Logger:
    """Create or return a stdout JSON logger for the given service name."""
    logger = logging.getLogger(f"databranch.{service}")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter(service=service))
        logger.addHandler(handler)
    return logger


def log_event(
    logger: logging.Logger,
    event: str,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit a structured JSON log event with top-level event-specific fields."""
    logger.log(level, event, extra={"event": event, "fields": fields})
