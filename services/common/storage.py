"""S3-compatible object storage helpers for MinIO and the lakeFS S3 gateway."""

from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from botocore.config import Config
from botocore.exceptions import ClientError

from common.config import Settings, get_settings

if TYPE_CHECKING:
    from botocore.client import BaseClient

_S3_CONFIG = Config(
    s3={"addressing_style": "path"},
    signature_version="s3v4",
    retries={"max_attempts": 3, "mode": "standard"},
)


def _make_s3_client(endpoint: str, access_key: str | None, secret_key: str | None) -> BaseClient:
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",
        config=_S3_CONFIG,
    )


def get_minio_client(settings: Settings | None = None) -> BaseClient:
    """Create a path-style boto3 S3 client pointed at MinIO."""
    cfg = settings or get_settings()
    return _make_s3_client(cfg.s3_endpoint, cfg.minio_access_key, cfg.minio_secret_key)


def get_lakefs_s3_client(settings: Settings | None = None) -> BaseClient:
    """Create a path-style boto3 S3 client pointed at the lakeFS S3 gateway."""
    cfg = settings or get_settings()
    return _make_s3_client(cfg.lakefs_endpoint, cfg.lakefs_access_key, cfg.lakefs_secret_key)


def put_parquet(
    table: pa.Table,
    bucket: str,
    key: str,
    client: BaseClient | None = None,
) -> None:
    """Serialize a PyArrow Table to Parquet and upload it to S3/lakeFS."""
    s3 = client or get_lakefs_s3_client()
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=buf.getvalue(),
        ContentType="application/octet-stream",
    )


def put_bytes(
    data: bytes,
    bucket: str,
    key: str,
    content_type: str = "application/octet-stream",
    client: BaseClient | None = None,
) -> None:
    """Upload raw bytes to S3/lakeFS."""
    s3 = client or get_lakefs_s3_client()
    s3.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)


def get_bytes(bucket: str, key: str, client: BaseClient | None = None) -> bytes:
    """Download an object from S3/lakeFS as bytes."""
    s3 = client or get_lakefs_s3_client()
    resp = s3.get_object(Bucket=bucket, Key=key)
    return resp["Body"].read()


def list_keys(
    prefix: str = "",
    bucket: str | None = None,
    client: BaseClient | None = None,
) -> list[str]:
    """List object keys under prefix (defaults to MinIO dataset bucket)."""
    cfg = get_settings()
    target_bucket = bucket or cfg.dataset_bucket
    if client is not None:
        s3 = client
    elif target_bucket == cfg.lakefs_repo:
        s3 = get_lakefs_s3_client(cfg)
    else:
        s3 = get_minio_client(cfg)

    paginator = s3.get_paginator("list_objects_v2")
    keys: list[str] = []
    for page in paginator.paginate(Bucket=target_bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            keys.append(item["Key"])
    return sorted(keys)


def object_exists(bucket: str, key: str, client: BaseClient | None = None) -> bool:
    """Return True if an object exists in S3/lakeFS."""
    s3 = client or get_lakefs_s3_client()
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in {"404", "NoSuchKey", "NotFound"}:
            return False
        raise


def _sql_quote(val: str) -> str:
    return val.replace("'", "''")


def configure_duckdb_lakefs(con: Any, settings: Settings | None = None) -> None:
    """Load pre-installed httpfs and point DuckDB S3 settings at lakeFS."""
    cfg = settings or get_settings()
    parsed = urlparse(cfg.lakefs_endpoint)
    host = parsed.netloc or parsed.path
    use_ssl = "true" if parsed.scheme == "https" else "false"
    tmp_dir = Path(tempfile.gettempdir()) / "duckdb_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    mem_limit = os.getenv("DUCKDB_MEMORY_LIMIT", "256MB")
    threads = int(os.getenv("DUCKDB_THREADS", "1"))
    con.execute("LOAD httpfs;")
    con.execute(f"SET temp_directory='{_sql_quote(str(tmp_dir))}';")
    con.execute(f"SET memory_limit='{_sql_quote(mem_limit)}';")
    con.execute(f"SET threads={threads};")
    con.execute("SET http_retries=5;")
    con.execute(f"SET s3_endpoint='{_sql_quote(host)}';")
    con.execute("SET s3_url_style='path';")
    con.execute(f"SET s3_use_ssl={use_ssl};")
    con.execute("SET s3_region='us-east-1';")
    if cfg.lakefs_access_key:
        con.execute(f"SET s3_access_key_id='{_sql_quote(cfg.lakefs_access_key)}';")
    if cfg.lakefs_secret_key:
        con.execute(f"SET s3_secret_access_key='{_sql_quote(cfg.lakefs_secret_key)}';")
