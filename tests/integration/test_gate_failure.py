"""Integration tests verifying quality gate failures leave lakeFS main unchanged."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pyarrow as pa

from common import lakefs_utils, storage
from common.config import Settings
from common.schema import TRIP_SCHEMA
from etl.src import run_etl as run_etl_mod
from etl.src.run_etl import run_etl
from etl.src.transforms.clean import CleanResult


def _seed_valid_rows(count: int, base_date: datetime) -> pa.Table:
    pickups = [base_date + timedelta(minutes=i) for i in range(count)]
    dropoffs = [p + timedelta(minutes=15) for p in pickups]
    return pa.table(
        {
            "tpep_pickup_datetime": pa.array(pickups, type=pa.timestamp("us", tz="UTC")),
            "tpep_dropoff_datetime": pa.array(dropoffs, type=pa.timestamp("us", tz="UTC")),
            "passenger_count": pa.array([1] * count, type=pa.int64()),
            "trip_distance": pa.array([2.5] * count, type=pa.float64()),
            "pulocationid": pa.array([100 + (i % 20) for i in range(count)], type=pa.int64()),
            "dolocationid": pa.array([200 + (i % 20) for i in range(count)], type=pa.int64()),
            "payment_type": pa.array([1] * count, type=pa.int64()),
            "fare_amount": pa.array([12.0] * count, type=pa.float64()),
            "total_amount": pa.array([15.0] * count, type=pa.float64()),
        },
        schema=TRIP_SCHEMA,
    )


def _ensure_main_has_valid_commit(test_settings: Settings) -> str:
    s3 = storage.get_lakefs_s3_client(test_settings)
    raw_keys = [
        k
        for k in storage.list_keys(
            prefix="main/raw/",
            bucket=test_settings.lakefs_repo,
            client=s3,
        )
        if k.endswith(".parquet")
    ]
    if not raw_keys:
        valid = _seed_valid_rows(500, datetime(2024, 2, 10, 0, 0, tzinfo=UTC))
        storage.put_parquet(
            valid,
            bucket=test_settings.lakefs_repo,
            key="main/raw/dt=2024-02-10/part-seed.parquet",
            client=s3,
        )
        lakefs_utils.commit("main", "seed valid data", repo_name=test_settings.lakefs_repo)
        rc = run_etl(
            branch=f"it-seed-{uuid.uuid4().hex[:8]}",
            merge_if_pass=True,
            settings=test_settings,
        )
        assert rc == 0
    return lakefs_utils.head_commit_id("main", repo_name=test_settings.lakefs_repo)


def test_bad_data_fails_gate_and_leaves_main_unchanged(
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    """Excessive dirty rows fail max_rejected_ratio, exit 2, and do not modify main."""
    main_commit_before = _ensure_main_has_valid_commit(test_settings)
    s3 = storage.get_lakefs_s3_client(test_settings)

    bad_branch = f"it-bad-data-{uuid.uuid4().hex[:8]}"
    lakefs_utils.create_branch(bad_branch, source="main", repo_name=test_settings.lakefs_repo)

    bad_count = 5000
    t0 = datetime(2024, 2, 11, 10, 0, tzinfo=UTC)
    t1 = datetime(2024, 2, 11, 10, 15, tzinfo=UTC)
    bad_table = pa.table(
        {
            "tpep_pickup_datetime": pa.array([t0] * bad_count, type=pa.timestamp("us", tz="UTC")),
            "tpep_dropoff_datetime": pa.array([t1] * bad_count, type=pa.timestamp("us", tz="UTC")),
            "passenger_count": pa.array([1] * bad_count, type=pa.int64()),
            "trip_distance": pa.array([-1.0] * bad_count, type=pa.float64()),
            "pulocationid": pa.array([100] * bad_count, type=pa.int64()),
            "dolocationid": pa.array([110] * bad_count, type=pa.int64()),
            "payment_type": pa.array([1] * bad_count, type=pa.int64()),
            "fare_amount": pa.array([-25.0] * bad_count, type=pa.float64()),
            "total_amount": pa.array([-25.0] * bad_count, type=pa.float64()),
        },
        schema=TRIP_SCHEMA,
    )
    storage.put_parquet(
        bad_table,
        bucket=test_settings.lakefs_repo,
        key=f"{bad_branch}/raw/dt=2024-02-11/part-bad.parquet",
        client=s3,
    )
    lakefs_utils.commit(bad_branch, "inject dirty rows", repo_name=test_settings.lakefs_repo)

    report_path = tmp_path / "gate-bad-data.json"
    rc = run_etl(
        branch=bad_branch,
        merge_if_pass=True,
        report_path=str(report_path),
        settings=test_settings,
    )
    assert rc == 2

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert "max_rejected_ratio" in report["failed_rules"]
    assert lakefs_utils.head_commit_id("main", repo_name=test_settings.lakefs_repo) == (
        main_commit_before
    )

    lakefs_utils.delete_branch(bad_branch, repo_name=test_settings.lakefs_repo)


def test_removed_fare_filter_exits_2_and_leaves_main_unchanged(
    test_settings: Settings,
    tmp_path: Path,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    """Removing the fare_amount >= 0 filter causes min_fare_amount to fail and exit 2."""
    main_commit_before = _ensure_main_has_valid_commit(test_settings)
    s3 = storage.get_lakefs_s3_client(test_settings)

    bad_branch = f"it-bad-code-{uuid.uuid4().hex[:8]}"
    lakefs_utils.create_branch(bad_branch, source="main", repo_name=test_settings.lakefs_repo)

    t0 = datetime(2024, 2, 12, 9, 0, tzinfo=UTC)
    t1 = datetime(2024, 2, 12, 9, 10, tzinfo=UTC)
    neg_fare_row = pa.table(
        {
            "tpep_pickup_datetime": pa.array([t0], type=pa.timestamp("us", tz="UTC")),
            "tpep_dropoff_datetime": pa.array([t1], type=pa.timestamp("us", tz="UTC")),
            "passenger_count": pa.array([1], type=pa.int64()),
            "trip_distance": pa.array([2.0], type=pa.float64()),
            "pulocationid": pa.array([101], type=pa.int64()),
            "dolocationid": pa.array([102], type=pa.int64()),
            "payment_type": pa.array([1], type=pa.int64()),
            "fare_amount": pa.array([-10.0], type=pa.float64()),
            "total_amount": pa.array([-10.0], type=pa.float64()),
        },
        schema=TRIP_SCHEMA,
    )
    storage.put_parquet(
        neg_fare_row,
        bucket=test_settings.lakefs_repo,
        key=f"{bad_branch}/raw/dt=2024-02-12/part-neg-fare.parquet",
        client=s3,
    )
    lakefs_utils.commit(bad_branch, "add negative fare row", repo_name=test_settings.lakefs_repo)

    def _clean_without_fare_filter(
        con: duckdb.DuckDBPyConnection,
        source_relation: str = "raw_trips",
        target_table: str = "clean_trips",
        max_year: int | None = None,
    ) -> CleanResult:
        _ = max_year
        rows_raw = int(con.execute(f"SELECT COUNT(*) FROM {source_relation}").fetchall()[0][0])
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE {target_table} AS
            SELECT * FROM {source_relation}
            WHERE tpep_pickup_datetime < tpep_dropoff_datetime
              AND trip_distance > 0 AND trip_distance <= 200
              AND passenger_count IS NOT NULL
            """
        )
        rows_clean = int(con.execute(f"SELECT COUNT(*) FROM {target_table}").fetchall()[0][0])
        return CleanResult(
            rows_raw=rows_raw,
            rows_clean=rows_clean,
            rejected_by_reason={"negative_fare": 0},
        )

    monkeypatch.setattr(run_etl_mod, "clean_trips", _clean_without_fare_filter)
    report_path = tmp_path / "gate-bad-code.json"
    rc = run_etl(
        branch=bad_branch,
        merge_if_pass=True,
        report_path=str(report_path),
        settings=test_settings,
    )
    assert rc == 2

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert "min_fare_amount" in report["failed_rules"]
    assert lakefs_utils.head_commit_id("main", repo_name=test_settings.lakefs_repo) == (
        main_commit_before
    )

    lakefs_utils.delete_branch(bad_branch, repo_name=test_settings.lakefs_repo)
