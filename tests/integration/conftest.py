"""Shared integration test fixtures against docker-compose.test.yml."""

from __future__ import annotations

import os
import time

import duckdb
import pytest
from confluent_kafka.admin import AdminClient, NewTopic

from common import lakefs_utils
from common.config import Settings, get_settings


def _build_test_settings() -> Settings:
    os.environ.setdefault("KAFKA_BOOTSTRAP", "127.0.0.1:19092")
    os.environ.setdefault("KAFKA_TOPIC", "trips")
    os.environ.setdefault("KAFKA_GROUP", "ingest-it")
    os.environ.setdefault("S3_ENDPOINT", "http://127.0.0.1:19000")
    os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
    os.environ.setdefault("MINIO_SECRET_KEY", "minioadmin")
    os.environ.setdefault("DATASET_BUCKET", "dataset")
    os.environ.setdefault("LAKEFS_ENDPOINT", "http://127.0.0.1:18000")
    os.environ.setdefault("LAKEFS_ACCESS_KEY", "AKIAIOSFOLKFSSAMPLES")
    os.environ.setdefault("LAKEFS_SECRET_KEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    os.environ.setdefault("LAKEFS_REPO", "databranch")
    os.environ.setdefault("RATE_PER_SEC", "5000")
    os.environ.setdefault("FLUSH_SECONDS", "5")
    os.environ.setdefault("FLUSH_ROWS", "1000")
    return get_settings()


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Configure environment, wait for services, and bootstrap Kafka + lakeFS."""
    cfg = _build_test_settings()

    con = duckdb.connect()
    try:
        try:
            con.execute("LOAD httpfs;")
        except duckdb.IOException:
            con.execute("INSTALL httpfs; LOAD httpfs;")
    finally:
        con.close()

    admin = AdminClient({"bootstrap.servers": cfg.kafka_bootstrap})
    deadline = time.monotonic() + 45.0
    while True:
        try:
            md = admin.list_topics(timeout=5.0)
            if cfg.kafka_topic not in md.topics:
                futures = admin.create_topics(
                    [NewTopic(cfg.kafka_topic, num_partitions=6, replication_factor=1)]
                )
                for fut in futures.values():
                    fut.result(timeout=10.0)
            break
        except Exception:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1.5)

    for attempt in range(20):
        try:
            lakefs_utils.ensure_repo(repo_name=cfg.lakefs_repo)
            break
        except Exception:
            if attempt == 19:
                raise
            time.sleep(1.5)

    return cfg
