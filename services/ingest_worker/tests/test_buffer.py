"""Unit tests for the ingest worker RowBuffer."""

from __future__ import annotations

import pytest

from ingest_worker.src.buffer import RowBuffer


def test_buffer_invalid_thresholds() -> None:
    """Non-positive buffer thresholds raise ValueError."""
    with pytest.raises(ValueError):
        RowBuffer(flush_rows=0, flush_seconds=10.0)
    with pytest.raises(ValueError):
        RowBuffer(flush_rows=10, flush_seconds=0.0)


def test_buffer_does_not_flush_when_empty() -> None:
    """Empty buffer never triggers flush even after flush_seconds elapse."""
    now = [0.0]
    buf = RowBuffer(flush_rows=5, flush_seconds=10.0, clock=lambda: now[0])
    now[0] = 100.0
    assert not buf.should_flush()
    assert len(buf) == 0


def test_buffer_flushes_on_row_threshold() -> None:
    """Buffer triggers flush once flush_rows rows are added and resets after drain."""
    buf = RowBuffer(flush_rows=3, flush_seconds=60.0)
    buf.add({"id": 1})
    buf.add({"id": 2})
    assert not buf.should_flush()

    buf.add({"id": 3})
    assert buf.should_flush()

    drained = buf.drain()
    assert len(drained) == 3
    assert len(buf) == 0
    assert not buf.should_flush()


def test_buffer_flushes_on_time_threshold() -> None:
    """Buffer triggers flush when flush_seconds elapses after first buffered row."""
    now = [100.0]
    buf = RowBuffer(flush_rows=50, flush_seconds=30.0, clock=lambda: now[0])
    buf.add({"id": 1})
    now[0] = 129.9
    assert not buf.should_flush()

    now[0] = 130.0
    assert buf.should_flush()

    drained = buf.drain()
    assert drained == [{"id": 1}]
    now[0] = 200.0
    assert not buf.should_flush()
