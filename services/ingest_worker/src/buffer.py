"""In-memory row buffer with row-count and time-window flush thresholds."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any


class RowBuffer:
    """Buffer Kafka trip records until row-count or age threshold triggers flush."""

    def __init__(
        self,
        flush_rows: int = 50000,
        flush_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if flush_rows <= 0:
            raise ValueError("flush_rows must be positive")
        if flush_seconds <= 0:
            raise ValueError("flush_seconds must be positive")
        self.flush_rows = flush_rows
        self.flush_seconds = flush_seconds
        self._clock = clock
        self._rows: list[dict[str, Any]] = []
        self._first_added_at: float | None = None

    def __len__(self) -> int:
        return len(self._rows)

    def add(self, row: dict[str, Any]) -> None:
        """Append a decoded row and start the flush timer if buffer was empty."""
        if not self._rows:
            self._first_added_at = self._clock()
        self._rows.append(row)

    def should_flush(self) -> bool:
        """Return True when buffered rows hit count or elapsed-time threshold."""
        if not self._rows:
            return False
        if len(self._rows) >= self.flush_rows:
            return True
        if self._first_added_at is not None:
            return (self._clock() - self._first_added_at) >= self.flush_seconds
        return False

    def drain(self) -> list[dict[str, Any]]:
        """Return all buffered rows and reset buffer state."""
        rows = self._rows
        self._rows = []
        self._first_added_at = None
        return rows
