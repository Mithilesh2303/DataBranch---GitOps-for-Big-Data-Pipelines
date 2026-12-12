"""Environment configuration loader for DataBranch services."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings populated from environment variables."""

    kafka_bootstrap: str
    kafka_topic: str
    kafka_group: str
    s3_endpoint: str
    minio_access_key: str | None
    minio_secret_key: str | None
    dataset_bucket: str
    lakefs_endpoint: str
    lakefs_access_key: str | None
    lakefs_secret_key: str | None
    lakefs_repo: str
    rate_per_sec: int
    flush_seconds: int
    flush_rows: int
    git_sha: str
    image_tag: str
    built_at: str
    gate_rules_path: str


def get_settings() -> Settings:
    """Read DataBranch configuration from environment variables with spec defaults."""
    return Settings(
        kafka_bootstrap=os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"),
        kafka_topic=os.getenv("KAFKA_TOPIC", "trips"),
        kafka_group=os.getenv("KAFKA_GROUP", "ingest"),
        s3_endpoint=os.getenv("S3_ENDPOINT", "http://minio:9000"),
        minio_access_key=os.getenv("MINIO_ACCESS_KEY"),
        minio_secret_key=os.getenv("MINIO_SECRET_KEY"),
        dataset_bucket=os.getenv("DATASET_BUCKET", "dataset"),
        lakefs_endpoint=os.getenv("LAKEFS_ENDPOINT", "http://lakefs:8000"),
        lakefs_access_key=os.getenv("LAKEFS_ACCESS_KEY"),
        lakefs_secret_key=os.getenv("LAKEFS_SECRET_KEY"),
        lakefs_repo=os.getenv("LAKEFS_REPO", "databranch"),
        rate_per_sec=int(os.getenv("RATE_PER_SEC", "200")),
        flush_seconds=int(os.getenv("FLUSH_SECONDS", "30")),
        flush_rows=int(os.getenv("FLUSH_ROWS", "50000")),
        git_sha=os.getenv("GIT_SHA", "dev"),
        image_tag=os.getenv("IMAGE_TAG", "dev"),
        built_at=os.getenv("BUILT_AT", "dev"),
        gate_rules_path=os.getenv("GATE_RULES_PATH", "/app/etl/src/gate/rules.yaml"),
    )
