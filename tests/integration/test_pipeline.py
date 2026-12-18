"""End-to-end M3 integration test: MinIO -> Producer -> Kafka -> Worker -> lakeFS -> ETL."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pyarrow as pa

from common import lakefs_utils, storage
from common.config import Settings
from dashboard.src import data as dashboard_data
from etl.src.run_etl import run_etl
from ingest_worker.src.worker import run_worker
from producer.src.producer import run_producer


def _make_sample_trips(count: int) -> pa.Table:
    base = datetime(2024, 1, 15, 0, 0, tzinfo=UTC)
    pickups = [base + timedelta(minutes=(i * 7) % 1440, seconds=i % 60) for i in range(count)]
    dropoffs = [p + timedelta(minutes=12 + (i % 15)) for i, p in enumerate(pickups)]
    distances = [0.5, 1.8, 3.6, 6.2, 12.4]
    payments = [1, 2, 1, 3, 4]
    return pa.table(
        {
            "tpep_pickup_datetime": pickups,
            "tpep_dropoff_datetime": dropoffs,
            "passenger_count": [(i % 4) + 1 for i in range(count)],
            "trip_distance": [distances[i % len(distances)] for i in range(count)],
            "PULocationID": [100 + (i % 50) for i in range(count)],
            "DOLocationID": [200 + (i % 50) for i in range(count)],
            "payment_type": [payments[i % len(payments)] for i in range(count)],
            "fare_amount": [10.0 + (i % 25) for i in range(count)],
            "total_amount": [13.5 + (i % 25) for i in range(count)],
        }
    )


def test_streaming_pipeline_end_to_end(test_settings: Settings) -> None:
    """Produce 1000 rows, ingest to lakeFS raw/, run ETL to main, and query via dashboard."""
    dashboard_data.clear_cache()
    minio_client = storage.get_minio_client(test_settings)
    lakefs_s3 = storage.get_lakefs_s3_client(test_settings)

    sample_table = _make_sample_trips(1000)
    storage.put_parquet(
        sample_table,
        bucket=test_settings.dataset_bucket,
        key="yellow/integration_test_trips.parquet",
        client=minio_client,
    )

    sent = run_producer(settings=test_settings, loop=False, max_rows=1000)
    assert sent == 1000

    consumed = run_worker(settings=test_settings, max_messages=1000, idle_timeout=20.0)
    assert consumed == 1000

    raw_keys = [
        k
        for k in storage.list_keys(
            prefix="main/raw/",
            bucket=test_settings.lakefs_repo,
            client=lakefs_s3,
        )
        if k.endswith(".parquet")
    ]
    assert len(raw_keys) >= 1

    branch_name = f"it-etl-{uuid.uuid4().hex[:8]}"
    rc = run_etl(branch=branch_name, merge_if_pass=True, settings=test_settings)
    assert rc == 0

    for table_name in ("hourly_trips", "revenue_by_payment_type", "trip_distance_bins"):
        assert storage.object_exists(
            test_settings.lakefs_repo,
            f"main/curated/{table_name}/data.parquet",
            client=lakefs_s3,
        )

    metrics = json.loads(
        storage.get_bytes(
            test_settings.lakefs_repo,
            "main/curated/_quality/metrics.json",
            client=lakefs_s3,
        ).decode("utf-8")
    )
    assert metrics["rows_raw"] >= 1000
    assert metrics["rows_clean"] >= 1000

    commit_id = lakefs_utils.head_commit_id("main", repo_name=test_settings.lakefs_repo)
    assert commit_id
    assert commit_id != "n/a"

    assert dashboard_data.get_data_commit_id(settings=test_settings) == commit_id
    hourly = dashboard_data.get_hourly_trips(settings=test_settings)
    revenue = dashboard_data.get_revenue_by_payment_type(settings=test_settings)
    bins = dashboard_data.get_trip_distance_bins(settings=test_settings)
    assert len(hourly) > 0
    assert len(revenue) > 0
    assert len(bins) == 5
